# Native validation plan for independent review

The first candidate is `c7i-flex.large` with two vCPUs, 4 GiB physical RAM and 4 GiB host swap. Use the reviewed 4 GiB Compose limits with HTTPS ingress and a separate load client. The DEP-1 Windows data remains a container-limit comparison. The native run requires a separate, owner-approved temporary instance and an approved throwaway DNS name. Its deployment and cleanup are separate from the owner's existing EC2 resources.

## Time and cost boundary

- Approve one temporary instance for at most four instance-hours, with a 30 GiB encrypted gp3 root volume and up to four IPv4-hours if a public address is required. Use an existing off-host client and keep EC2 egress at or below 5 GiB. Use no paid add-ons, NAT gateway, load balancer or new subscription.
- Before launch, quote the approved region for all four hours and up to 24 hours of EBS retention. Include public IPv4, 5 GiB of transfer, DNS or related charges if applicable, and any applicable tax. Proceed only when the gross estimate fits a US$3 limit before credits. Reserve up to US$2 for compute and US$1 for the other items. If any line exceeds its allowance, reduce the run scope or return to the owner for a new budget. This is a planning cap, with execution and billing review still subject to owner approval. [AWS Pricing Calculator](https://docs.aws.amazon.com/pricing-calculator/latest/userguide/getting-started.html)
- Reserve 45 minutes for host/image setup, 45 minutes for two cold starts and fixtures, 85 minutes for the controlled traffic and 65 minutes for diagnosis, packaging and teardown. Stop new trials when fewer than 25 minutes remain. Verify termination and approved removal of temporary storage, addresses and DNS when finished. A stopped instance can continue to incur storage or address charges. [EC2 billing by state](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-instance-lifecycle.html)

## Target and client

On the disposable server, follow the image deployment runbook with a unique `dep2-bench-*` project, fresh private volumes, unshared key files, dedicated subnet and the approved hostname. Pre-pull immutable linux/amd64 digests. Use the exact frontend variant for that hostname. Confirm Ubuntu CPU, RAM, swap, kernel, disk layout and cgroup v2. Record intended image refs and actual architecture. Document any dependency on notification email or file traffic absent from this fixture. Keep the load process on a separate machine and record client CPU and connection headroom. Synchronize client and server clocks. Allow HTTPS only from approved source addresses.

Start the monitor on the Linux target before creating the Compose stack. Use an account with Docker access and access to the container PID and cgroup telemetry. For HotSpot counters, a local privileged read can be required. Keep the monitor within the Linux budget. Stop it only after recording recovery and an exact finish timestamp, before intentional teardown. PostgreSQL is sampled every 15 seconds, cgroups and host counters every five seconds. Events stream continuously, with one capture ID binding the host and lifecycle streams. Across the complete window and each declared stage, host, cgroup and JVM series must cover at least 80% of the expected five-second slots, with gaps no longer than 12 seconds. PostgreSQL has the same coverage floor on its 15-second cadence, with gaps no longer than 32 seconds. These limits include edge gaps at the measurement boundaries. All six expected container IDs must be present, running and healthy throughout each load and recovery stage. Record the elapsed Compose startup separately from the monitor's first healthy sample.

```bash
# Target, before Compose startup
python3 benchmark/monitor.py "$PROJECT" "$EVIDENCE/trial-1/host" --seconds 14400
# From a second target shell use the runbook's dc command. Record these epochs
# in the private test notes, and keep the monitor running through recovery.
date +%s.%N
dc up -d --no-build --pull never --wait --wait-timeout 150
```

Run fixture preparation on the target and store its output in a private directory. The command requires matching JWKS, a disposable project with private named volumes, and empty user and class tables. The native default creates 7 independent students, 2 tutors, 1 administrator, 14 classes, 49 enrollments, 30 quizzes and 30 assignments. It includes one byte-verified approximately 2 MiB PDF per primary class and approximately 256 KiB synthetic uploads. Keep both shapes and public metadata fixed between key repeats. Choose a larger authorized fixture before measurement if the launch data requires it. The default represents a small release dataset and excludes multimedia. Transfer the private fixture file to the off-host driver over the approved secure path. It contains synthetic credentials and is excluded from evidence.

```bash
# Target. The identical arguments are reused with account-check after contention.
fixture_args=(
  --lms "$LMS" --project "$PROJECT" --origin "$ORIGIN" --fixture "$PRIVATE_FIXTURE"
  --env-file "$RUNTIME/deployment.env" --env-file "$RUNTIME/images.env"
  --env-file "$DEPLOY/budget-4.env" --compose-file "$LMS/docker-compose.yml"
  --compose-file "$DEPLOY/compose.prebuilt.yml" --compose-file "$DEPLOY/compose.low-memory.yml"
  --compose-file "$DEPLOY/compose.https.yml"
)
python3 benchmark/fixtures.py prepare "${fixture_args[@]}" --provenance "$EVIDENCE/trial-1/provenance.json"
```

## Predeclared workload schedule

Use `criteria-native.json` and retain the exact DEP-1 reference in `criteria-dep1-reference.json`. The driver uses one account and pre-authenticated session per representative worker. The ten-user mix is seven learners, two tutors and one administrator. The session must be valid through the stage. The accepted application has no refresh endpoint for this driver. A short token lifetime is a setup failure. PDFs are opened at entry and every 30 student operations during usage.

On **each of two fresh starts**, use the same pre-pulled digests, fixture shape, pacing, clients and monitor settings. Warm for 30 seconds after seeding. Measure 1 and 5 workers for 60 seconds each, then the key 10-worker 240-second run. Acquire the login burst separately with 100 waves of ten distinct accounts, a 25 ms intra-wave arrival gap and one second between completed waves. Report actual dispatch lag and observed latency. Use disjoint output files and fresh data between key trials. In the second trial add a single 30-minute ten-worker soak after the shorter stages. Keep the same read and write mix with distinct slots. On one trial, run the same-account security scenario separately after the primary measurements. Finish with 60 seconds of recovery and review the stability and audit results. The bounded smoke runs and the native schedule have different purposes.

```bash
# Off-host, after copying the private fixture. OUTPUT is trial-1 or trial-2.
# Keep diagnostics in a separate directory outside the sealed evidence tree.
python3 benchmark/driver.py usage "$FIXTURE" "$ORIGIN" "$DIAGNOSTICS/usage-1.jsonl" --users 1 --seconds 60 --journeys 0
python3 benchmark/driver.py usage "$FIXTURE" "$ORIGIN" "$DIAGNOSTICS/usage-5.jsonl" --users 5 --seconds 60 --journeys 0
python3 benchmark/driver.py usage "$FIXTURE" "$ORIGIN" "$OUTPUT/usage-10.jsonl" --users 10 --seconds 240 --journeys 3
python3 benchmark/driver.py burst "$FIXTURE" "$ORIGIN" "$OUTPUT/burst.jsonl" --users 10 --waves 100
# Run the soak only on the second trial. Slots 0 through 2 were used by its previous stage.
python3 benchmark/driver.py usage "$FIXTURE" "$ORIGIN" "$OUTPUT/soak.jsonl" --users 10 --seconds 1800 --journeys 8 --slot-offset 3
python3 benchmark/driver.py contention "$FIXTURE" "$ORIGIN" "$OUTPUT/contention.jsonl" --users 10 --seconds 60
python3 benchmark/summarize.py "$OUTPUT"/*.jsonl --output "$DIAGNOSTICS/latency-summary.json"

# Target, after contention, before discarding the private fixture.
python3 benchmark/fixtures.py account-check "${fixture_args[@]}" > "$OUTPUT/account-state.json"
date +%s.%N
```

The primary release evidence is two complete 10-worker trials, their separate bursts and the soak. The 1-worker and 5-worker reads are diagnostics, with percentile sufficiency assessed independently. For the primary runs require zero unexpected errors, completed quiz and upload/grade/readback journeys, ready within 150 seconds, no unexpected restarts or OOM kills, no unhealthy transitions, and no concurrent swap-in and swap-out above the declared threshold across three samples. Require read p95 ≤ 750 ms and p99 ≤ 1,500 ms. Require burst login p95 ≤ 1,500 ms and p99 ≤ 3,000 ms. Require write p95 ≤ 1,500 ms over at least 100 writes and maximum observed write ≤ 3,000 ms. At least 100 samples qualify a reported p95 and 1,000 qualify p99. A write p99 remains unreported below its sample floor. Each short 10-worker trial schedules 105 writes and the soak schedules 280, subject to verified journey completion. Inspect per-operation counts and tails, and keep capacity claims bounded to those jobs, sizes, roles and arrival rates. Do not infer per-operation tail capacity from the aggregate write result.

The shared-account stress intentionally repeats the DEP-1 sign-in sequence and occasional unused extra logins. It checks invalid-password rejection, login-user binding, active LMS role and absence of persisted failed attempts or stale locks after successful requests. It reads LMS audit responses. Its latency distribution is diagnostic only. Record host CPU baseline and sustained pressure because the AWS Flex CPU guarantee is separate from memory sizing. [AWS C7i-flex specifications](https://aws.amazon.com/ec2/instance-types/c7i/)

## Required native HTTPS evidence

In each trial, after fixture creation and before the measured workload, use the separate load client to reach the owner-approved HTTPS endpoint with certificate validation enabled. Pick a quiet recovery window and a known client egress address. The probe validates the public issuer and exact OAuth redirect via a real synthetic login and checks rejection of an unregistered redirect. It then makes a bounded test against the disposable recovery endpoint, using unknown synthetic addresses and reserved test-address header canaries. The target checks aggregate admissions for the independently known client address, verifies that header canaries did not change that address and verifies throttling without an additional persisted admission. No observed IP, raw recovery record, JWT or credential enters the gate archive.

```bash
# Off-host. Transfer HANDOFF privately to the target. Keep it outside gate evidence.
python3 benchmark/probe_https.py client --fixture "$FIXTURE" --origin "$ORIGIN" --output "$HANDOFF"
# Target, promptly after the client step, with the same disposable Compose arguments.
python3 benchmark/probe_https.py server "${fixture_args[@]}" --handoff "$HANDOFF" \
  --client-egress-ip "$APPROVED_CLIENT_EGRESS_IP" --output "$OUTPUT/https.json"
```

## Seal and evaluate the complete gate

For a DEP-3A replacement release, use the independently reviewed, owner-approved
lock and its separately recorded SHA-256. Render and inspect the actual digest-only
images with `check_release.py --release-lock "$LOCK" --approval-sha256 "$APPROVAL"`.
Retain both PostgreSQL `180007` checks in each trial's fixture provenance. Supply the
same flags to both the seal and evaluation calls below. The no-lock commands are
for the historical DEP-2 workflow. The replacement lock must bind the published
application source, OCI index and platform config digests and the LMS checkout.
Transfer both sanitized trees off the instance and verify their sealed checksums
before the hard shutdown deadline.

Keep each trial's `provenance.json`, `window.json`, `host/resources.jsonl`, `host/events.jsonl`, `usage-10.jsonl`, `burst.jsonl` and `https.json` under its corresponding `trial-1/` or `trial-2/` directory. The second trial also requires `soak.jsonl`, `contention.jsonl` and `account-state.json`. Use the same approved image lock, origin and fixture shape, with independent fresh volumes, containers, keys and fixture data. Do not place private fixture JSON, probe handoffs, logs containing personal data, auth tokens or credentials alongside the required gate files.

Record actual epoch seconds in each `window.json`, with fields `start` (just before the cold Compose startup), `finish` (after recovery, before deliberate shutdown), and `recovery` (an object with actual `start` and `finish` timestamps for the quiet interval). Its finish equals the trial finish. Keep at least 60 seconds of recovery after all measured stages. The client records monotonic durations in the raw traffic files and bounded request coverage is checked separately. Seal the evidence after returning both client and host files and stopping the monitor gracefully.

```bash
python3 benchmark/evaluate_release.py "$EVIDENCE" --seal
python3 benchmark/evaluate_release.py "$EVIDENCE"
```

Only the complete evaluator can establish a native gate result. Short or read-only traces, a missing independent trial, an incomplete soak, missing telemetry, mismatched digests and fixture provenance, and missing security checks leave the gate blocked.
