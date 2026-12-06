"""Regression checks for the derivative publishing environment guard."""

import unittest

from check_release_environment import validate_environment


class ReleaseEnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.owner_rule = {
            "type": "required_reviewers",
            "prevent_self_review": False,
            "reviewers": [{"type": "User", "reviewer": {"login": "henpham1412", "id": 197703084}}],
        }
        self.environment = {
            "can_admins_bypass": False,
            "protection_rules": [{"type": "branch_policy"}, self.owner_rule],
            "deployment_branch_policy": {"custom_branch_policies": True, "protected_branches": False},
        }
        self.branches = {"total_count": 1, "branch_policies": [{"type": "branch", "name": "main"}]}

    def validate(self):
        validate_environment(self.environment, self.branches)

    def test_owner_only_manual_approval_permits_solo_maintainer(self):
        self.validate()

    def test_absent_manual_approval_rule_is_rejected(self):
        self.environment["protection_rules"].remove(self.owner_rule)
        with self.assertRaisesRegex(ValueError, "manual approval rule"):
            self.validate()

    def test_different_identity_with_owner_login_is_rejected(self):
        self.owner_rule["reviewers"][0]["reviewer"]["id"] = 42
        with self.assertRaisesRegex(ValueError, "sole reviewer"):
            self.validate()

    def test_additional_reviewer_is_rejected(self):
        self.owner_rule["reviewers"].append({"type": "Team", "reviewer": {"slug": "other"}})
        with self.assertRaisesRegex(ValueError, "sole reviewer"):
            self.validate()

    def test_enabled_or_unknown_administrator_bypass_is_rejected(self):
        for bypass in (True, None):
            with self.subTest(bypass=bypass):
                self.environment["can_admins_bypass"] = bypass
                with self.assertRaisesRegex(ValueError, "administrator bypass"):
                    self.validate()
        del self.environment["can_admins_bypass"]
        with self.assertRaisesRegex(ValueError, "administrator bypass"):
            self.validate()

    def test_generic_protected_branches_policy_is_rejected(self):
        self.environment["deployment_branch_policy"] = {"protected_branches": True, "custom_branch_policies": False}
        with self.assertRaisesRegex(ValueError, "explicit main-only"):
            self.validate()

    def test_wildcard_branch_tag_and_additional_policy_are_rejected(self):
        for branch_rules in (
            [{"type": "branch", "name": "*"}],
            [{"type": "tag", "name": "main"}],
            [{"type": "branch", "name": "main"}, {"type": "tag", "name": "v*"}],
        ):
            with self.subTest(branch_rules=branch_rules):
                self.branches = {"total_count": len(branch_rules), "branch_policies": branch_rules}
                with self.assertRaisesRegex(ValueError, "only the main branch"):
                    self.validate()


if __name__ == "__main__":
    unittest.main()
