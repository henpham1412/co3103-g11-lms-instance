"""Focused staging-admission regressions for exact-digest security evidence."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from release_security import validate_security


ADMISSION = datetime(2026, 12, 6, 12, tzinfo=timezone.utc)
CUTOFF = ADMISSION - timedelta(days=7)
STALE = CUTOFF - timedelta(microseconds=1)


def timestamp(value):
    return value.isoformat().replace("+00:00", "Z")


class SecurityEvidenceAgeTests(unittest.TestCase):
    def validate(self, *, verified, scanned, reviewed, published=ADMISSION - timedelta(days=30)):
        identity = {
            "reference": "ghcr.io/test/frontend@sha256:" + "a" * 64,
            "index_digest": "sha256:" + "a" * 64,
            "platform_digest": "sha256:" + "b" * 64,
            "config_digest": "sha256:" + "c" * 64,
        }
        report = {
            **identity,
            "schema": "g11-registry-scan-v1",
            "source": "published-registry",
            "scanner_version": "synthetic",
            "scanner_db_sha256": "sha256:" + "d" * 64,
            "complete_vulnerability_scan": True,
            "complete_secret_scan": True,
            "secret_findings": [],
            "findings": [],
            "verified_registry_utc": timestamp(verified),
            "scanned_utc": timestamp(scanned),
        }
        raw = json.dumps(report).encode()
        decision = {
            "sanitized_scan_sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
            "findings": {},
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "frontend-scan.json").write_bytes(raw)
            with patch("release_security.datetime", wraps=datetime) as clock:
                clock.now.return_value = ADMISSION
                validate_security(root, "frontend", identity, {"reviewed_utc": timestamp(reviewed)},
                                  decision, published)

    def test_cutoff_is_inclusive_even_for_an_older_publication(self):
        self.validate(verified=CUTOFF, scanned=CUTOFF, reviewed=CUTOFF)

    def test_fresh_review_and_scan_cannot_extend_registry_verification(self):
        with self.assertRaisesRegex(ValueError, "Registry verification exceeds the 7-day evidence age limit"):
            self.validate(verified=STALE, scanned=CUTOFF, reviewed=ADMISSION)

    def test_fresh_review_cannot_extend_the_scan(self):
        with self.assertRaisesRegex(ValueError, "Registry scan exceeds the 7-day evidence age limit"):
            self.validate(verified=STALE, scanned=STALE, reviewed=ADMISSION)

    def test_stale_review_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Security review exceeds the 7-day evidence age limit"):
            self.validate(verified=STALE, scanned=STALE, reviewed=STALE)

    def test_fresh_evidence_must_still_be_in_chronological_order(self):
        previous = ADMISSION - timedelta(hours=1)
        future = ADMISSION + timedelta(microseconds=1)
        for published, verified, scanned, reviewed in (
            (ADMISSION, previous, ADMISSION, ADMISSION),
            (previous, ADMISSION, previous, ADMISSION),
            (previous, previous, ADMISSION, previous),
            (previous, previous, ADMISSION, future),
        ):
            with self.subTest(published=published, verified=verified, scanned=scanned, reviewed=reviewed):
                with self.assertRaisesRegex(ValueError, "does not match publication and independent review"):
                    self.validate(published=published, verified=verified, scanned=scanned, reviewed=reviewed)


if __name__ == "__main__":
    unittest.main()
