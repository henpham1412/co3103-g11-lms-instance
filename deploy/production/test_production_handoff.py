"""Offline controls for the local production handoff proposal."""
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import tempfile
import unittest

import production_handoff as handoff

NOW=datetime(2026,12,7,12,tzinfo=timezone.utc)
ORIGIN="https://production.example.test"

def production_fixture():
    items={name:f"ghcr.io/{handoff.OWNER}/{package}@sha256:"+format(n+3,"x")*64
           for n,(name,(_,package)) in enumerate(handoff.BINDINGS.items())}
    items["lms-db"]=items["central-identity-db"]
    return {
        "schema":"g11-production-handoff-v1","scope":"production","version":"1.0.0","origin":ORIGIN,
        "frontend_build_origin":ORIGIN,"oauth_redirect":ORIGIN+"/","deployment":{"commit":"a"*40,"tree":"b"*40},
        "native":{"verdict":"release_gate_pass","evidence_sha256":"c"*64,"production_impact_review":"test-reviewed-delta"},
        "production_security":{"verdict":"passed","scope":"production","independent_review_id":"test-security-id",
             "exceptions":[],"evidence_sha256":"e"*64,"reviewed_utc":(NOW-timedelta(hours=1)).isoformat(),
             "earliest_evidence_expiry_utc":(NOW+timedelta(days=1)).isoformat(),
             "gosu":{"status":"fixed","image_reference":items["lms-db"],"binary_sha256":"d"*64}},
        "images":items,
    }

def render(plan, mutator=None):
    content=json.dumps(plan).encode()
    record_sha=handoff.sha256(content)
    receipt={"schema":"g11-production-approval-receipt-v1","environment":"production",
             "repository":handoff.REPOSITORY,"actor":handoff.OWNER,"record_sha256":record_sha,
             "version":"1.0.0","origin":ORIGIN,"deployment_sha":"a"*40,"native_evidence_sha256":"c"*64}
    if mutator:
        mutator(receipt)
    approved=json.dumps(receipt).encode()
    with tempfile.TemporaryDirectory() as scratch:
        manifest=Path(scratch)/"fixture.json"
        auth=Path(scratch)/"receipt.json"
        manifest.write_bytes(content)
        auth.write_bytes(approved)
        return handoff.render(manifest,auth,record_sha,handoff.sha256(approved),NOW)

class ProductionHandoffTest(unittest.TestCase):
    def test_renders_six_pinned_bindings(self):
        result=render(production_fixture())
        self.assertEqual(len(result.splitlines()),6)
        self.assertEqual(result.count("@sha256:"),6)

    def test_rejects_staging_record(self):
        fixture=production_fixture()
        fixture["schema"]="g11-staging-release-v4"
        with self.assertRaisesRegex(ValueError,"production record"):
            render(fixture)

    def test_requires_native_pass(self):
        fixture=production_fixture()
        fixture["native"]["verdict"]="release_gate_blocked"
        with self.assertRaisesRegex(ValueError,"native evidence"):
            render(fixture)

    def test_rejects_staging_exception(self):
        fixture=production_fixture()
        fixture["production_security"]["exceptions"]=["CVE-2025-68121::stdlib"]
        with self.assertRaisesRegex(ValueError,"without exceptions"):
            render(fixture)

    def test_rejects_stale_security_evidence(self):
        fixture=production_fixture()
        fixture["production_security"]["earliest_evidence_expiry_utc"]=NOW.isoformat()
        with self.assertRaisesRegex(ValueError,"stale"):
            render(fixture)

    def test_rejects_a_gosu_decision_for_another_artifact(self):
        fixture=production_fixture()
        fixture["production_security"]["gosu"]["image_reference"]=fixture["images"]["edge"]
        with self.assertRaisesRegex(ValueError,"gosu remediation"):
            render(fixture)

    def test_rejects_a_receipt_for_a_different_release(self):
        with self.assertRaisesRegex(ValueError,"different release"):
            render(production_fixture(),lambda r:r.update(deployment_sha="f"*40))

if __name__=="__main__":
    unittest.main()
