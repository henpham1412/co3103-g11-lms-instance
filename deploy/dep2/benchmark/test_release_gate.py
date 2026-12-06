"""Regression fixtures are synthetic and never native release evidence."""
import json
from pathlib import Path
import tempfile
import unittest

from evaluate_host import CGROUP_FIELDS, DATABASES, HOST_FIELDS, JVM, SERVICES, evaluate
from evaluate_release import evaluate_release, measured_stage, verify_usage
from summarize import summarize

POLICY = json.loads(Path(__file__).with_name("criteria-native.json").read_text())


def jsonl(path, rows):
    path.write_text("".join(json.dumps(row)+"\n" for row in rows), encoding="utf-8")


def sample(timestamp, pg=True):
    host = dict.fromkeys(HOST_FIELDS, "0")
    host["/proc/meminfo"] = "MemTotal: 4000000 kB\nSwapTotal: 4194304 kB\nMemAvailable: 1000000 kB"
    host["/proc/vmstat"] = "pswpin 0\npswpout 0"
    services = {}
    for name in SERVICES:
        service = {"state": "running", "health": "healthy", "id": name, "cgroup": dict.fromkeys(CGROUP_FIELDS, "0")}
        if name in DATABASES and pg:
            service["postgres"] = {"client_backends": 1, "states_and_waits": [], "max_connections": 32, "temp_bytes": 0}
        if name in JVM:
            service["hotspot"] = {"sun.gc.collector.0.invocations": 1, "sun.gc.collector.0.time": 1,
                                  "sun.os.hrt.frequency": 1000000000}
        services[name] = service
    return {"type": "sample", "utc_epoch_s": timestamp, "host": host, "services": services, "events_live": True}


class HostTelemetryTests(unittest.TestCase):
    def check_host(self, samples, broken_stream=False, require_cold_events=False):
        with tempfile.TemporaryDirectory() as directory:
            directory = Path(directory)
            jsonl(directory/"resources.jsonl", [
                {"type":"monitor_start","utc_epoch_s":99,"capture_id":"capture","interval_s":5,"pg_interval_s":15,
                 "system":"Linux","kernel":"6.8.0","architecture":"x86_64","logical_cpus":2},
                {"type":"all_healthy","utc_epoch_s":105,"services":6},
                *samples, {"type":"monitor_end","utc_epoch_s":1901,"events_live":not broken_stream},
            ])
            jsonl(directory/"events.jsonl", [
                {"type":"event_capture_started","utc_epoch_s":98,"capture_id":"capture"},
                {"type":"event_capture_ended","utc_epoch_s":400 if broken_stream else 1901,"capture_id":"capture"},
            ])
            return evaluate(directory,100,1900,POLICY,[
                {"name":"usage","start":110,"finish":350},
                {"name":"burst","start":350,"finish":470},
                {"name":"soak","start":470,"finish":1840},
                {"name":"recovery","start":1840,"finish":1900},
            ], {service: service for service in SERVICES} if require_cold_events else None)

    def full_samples(self):
        return [sample(t, t%15 == 5) for t in range(100,1901,5)]

    def test_one_complete_sample_in_thirty_minutes_cannot_pass(self):
        result = self.check_host([sample(110)])
        self.assertNotEqual(result["verdict"], "host_pass")
        self.assertIn("measurement-window coverage", result["missing"])

    def test_dense_samples_with_internal_gap_cannot_pass(self):
        result = self.check_host([row for row in self.full_samples() if not 505<=row["utc_epoch_s"]<=525])
        self.assertIn("soak: resource coverage", result["missing"])

    def test_one_missing_or_unhealthy_service_fails_the_window(self):
        samples = self.full_samples()
        samples[30]["services"].pop("edge")
        samples[-5]["services"]["lms-instance"]["health"] = "unhealthy"
        verdict = self.check_host(samples)
        self.assertEqual(verdict["verdict"], "failed")
        self.assertIn("usage: required service absent, unhealthy or replaced", verdict["failures"])
        self.assertIn("recovery: required service absent, unhealthy or replaced", verdict["failures"])

    def test_broken_event_stream_and_sparse_postgres_and_gc_cannot_pass(self):
        samples = self.full_samples()
        for row in samples[5:200]:
            row["services"]["lms-db"].pop("postgres", None)
            row["services"]["lms-instance"].pop("hotspot", None)
        verdict = self.check_host(samples, broken_stream=True)
        self.assertIn("continuous Docker lifecycle capture", verdict["missing"])
        self.assertIn("usage: lms-db PostgreSQL coverage", verdict["missing"])
        self.assertIn("usage: lms-instance JVM coverage", verdict["missing"])

    def test_covered_capture_has_no_structural_gap(self):
        verdict = self.check_host(self.full_samples())
        self.assertEqual(verdict["missing"], [])
        self.assertEqual(verdict["failures"], [])

    def test_open_event_stream_without_expected_cold_starts_cannot_pass(self):
        verdict = self.check_host(self.full_samples(), require_cold_events=True)
        self.assertIn("cold start events for all six service containers", verdict["missing"])


class ReleaseGateTests(unittest.TestCase):
    def short_usage(self, path):
        settings = {"mode":"usage","users":10,"seconds":240,"journeys":0,"slot_offset":0,"pace":.35}
        info = {"fixture_sha256":"a"*64,"host_marker":"b"*64}
        rows = [{"record":"start","utc_epoch_s":99.9,"settings":settings,
                 "fixture_sha256":"a"*64,"client_marker":"c"*64}]
        rows.extend({"group":"read","operation":"student_dashboard","actor":i%10,
                     "utc_epoch_s":100+i/1000,"status":200,"ms":1,"error":None} for i in range(1000))
        rows.append({"record":"finish","utc_epoch_s":101.1,"issues":[],
                     "measured":{"start":100,"finish":101,"elapsed_s":1}})
        jsonl(path, rows)
        return info

    def test_one_second_read_only_fast_stage_is_never_native_release(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root/"usage-10.jsonl"
            info = self.short_usage(path)
            self.assertEqual(summarize(path,POLICY)["verdict"], "latency_pass")
            with self.assertRaisesRegex(ValueError, "measured duration"):
                measured_stage(path,POLICY,info,"usage",240)
            (root/"evidence-sha256.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "owner-approved v4 security lock"):
                evaluate_release(root,POLICY)
            # A loaded lock must not let the incomplete evidence reach trial evaluation.
            with self.assertRaisesRegex(ValueError, "evidence file set"):
                evaluate_release(root,POLICY,lock={})

    def test_long_read_only_stage_cannot_substitute_for_write_journeys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/"usage-10.jsonl"
            info = self.short_usage(path)
            data = [json.loads(line) for line in path.read_text().splitlines()]
            for i, row in enumerate(data[1:-1]):
                row["utc_epoch_s"] = 100 + i*240/1000
            data[-1]["measured"] = {"start":100,"finish":340,"elapsed_s":240}
            data[-1]["utc_epoch_s"] = 340.1
            jsonl(path,data)
            with self.assertRaisesRegex(ValueError, "write count"):
                verify_usage(path,POLICY,info,240,3,0)


if __name__ == "__main__":
    unittest.main()
