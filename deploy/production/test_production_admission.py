import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from production_admission import check_production_lock


class ProductionAdmissionTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "production-lock.json"
        self.plan = {"origin": "https://g11lms.app"}

    def write(self, data):
        blob = json.dumps(data).encode()
        self.path.write_bytes(blob)
        return hashlib.sha256(blob).hexdigest()

    def test_rejects_staging_schema_even_when_digest_matches(self):
        digest = self.write({"schema": "g11-staging-release-v4", "scope": "staging"})
        with self.assertRaisesRegex(ValueError, "Separately approved production"):
            check_production_lock(self.path, digest, self.plan)

    def test_rejects_held_production_template_when_digest_matches(self):
        template = Path(__file__).with_name("production-release.v4.template.json")
        digest = self.write(json.loads(template.read_bytes()))
        with self.assertRaisesRegex(ValueError, "Separately approved production"):
            check_production_lock(self.path, digest, self.plan)

    def test_rejects_an_unapproved_change_to_the_lock_bytes(self):
        digest = self.write({"schema": "g11-production-release-v4"})
        self.path.write_bytes(self.path.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "separately approved digest"):
            check_production_lock(self.path, digest, self.plan)

    def test_rejects_production_oauth_origin_drift(self):
        digest = self.write({"schema": "g11-production-release-v4", "scope": "production",
                             "deployment_approval": "owner-approved-after-independent-review",
                             "security_admission": "passed", "origin": "https://g11lms.app",
                             "oauth_redirect": "https://staging.g11lms.app/",
                             "issuer": "https://g11lms.app/identity", "postgres_server_version_num": 180007})
        with self.assertRaisesRegex(ValueError, "host, redirect, issuer"):
            check_production_lock(self.path, digest, self.plan)
