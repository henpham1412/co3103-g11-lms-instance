"""Verify the LMS solo-maintainer policy before a derivative can reach GHCR."""

import json
import os
from urllib.request import Request, urlopen


def validate_environment(environment, branch_policies):
    if environment.get("can_admins_bypass") is not False:
        raise ValueError("ghcr-release must disallow administrator bypass")

    reviewer_rules = [rule for rule in environment["protection_rules"] if rule["type"] == "required_reviewers"]
    if len(reviewer_rules) != 1:
        raise ValueError("ghcr-release requires one manual approval rule")
    reviewers = reviewer_rules[0]["reviewers"]
    if len(reviewers) != 1 or reviewers[0]["type"] != "User" or (
        reviewers[0]["reviewer"]["login"], reviewers[0]["reviewer"]["id"]
    ) != ("henpham1412", 197703084):
        raise ValueError("ghcr-release requires owner henpham1412 as its sole reviewer")

    policy = environment.get("deployment_branch_policy")
    if not policy or policy.get("custom_branch_policies") is not True or policy.get("protected_branches") is not False:
        raise ValueError("ghcr-release requires an explicit main-only branch policy")
    branches = branch_policies["branch_policies"]
    if branch_policies["total_count"] != 1 or [
        (branch["type"], branch["name"]) for branch in branches
    ] != [("branch", "main")]:
        raise ValueError("ghcr-release must admit only the main branch")


def read_json(url):
    request = Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "G11-LMS-release-environment",
        "X-GitHub-Api-Version": "2022-11-28",
    })
    with urlopen(request, timeout=20) as response:
        return json.load(response)


def main():
    url = f"{os.environ['GITHUB_API_URL']}/repos/{os.environ['GITHUB_REPOSITORY']}/environments/ghcr-release"
    validate_environment(read_json(url), read_json(f"{url}/deployment-branch-policies?per_page=100"))


if __name__ == "__main__":
    main()
