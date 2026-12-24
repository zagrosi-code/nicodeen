"""Command arguments of `delivery`: track pull requests, their stages and what was released."""
from __future__ import annotations

import argparse


ARTIFACT_STAGES = ("build", "ci", "deploy", "live", "acceptance")


def add_artifact_commands(actions, invoke_command):
    parser = actions.add_parser("artifact", help="Record and verify exact release artifacts.")
    commands = parser.add_subparsers(dest="artifact_action", required=True)
    record = commands.add_parser("record", help="Record an artifact for a tracked PR revision.")
    record.add_argument("--target-dir", default=".")
    record.add_argument("--pr", required=True)
    record.add_argument("--sha", required=True, help="Full PR head or recorded landing commit.")
    record.add_argument("--name", required=True, help="Logical artifact name shown in the handoff.")
    record.add_argument("--stage", choices=ARTIFACT_STAGES, required=True)
    record.add_argument("--environment", required=True)
    record.add_argument("--source", required=True, help="Location of the original build or release evidence.")
    record.add_argument("--actor", required=True)
    record.add_argument("--observed-at", help="ISO 8601 timestamp with timezone, default now.")
    verify = commands.add_parser("verify", help="Compare local bytes or a supplied image reference with a receipt.")
    verify.add_argument("--receipt", required=True, help="JSON emitted by delivery artifact record.")
    for command in (record, verify):
        command.set_defaults(func=invoke_command, handler=("delivery.delivery_artifacts", "run"))
        subject = command.add_mutually_exclusive_group(required=True)
        subject.add_argument("--file", help="Local artifact file to hash.")
        subject.add_argument("--image", help="Published image digest or image name qualified by @sha256:….")


def add_delivery_commands(sub, invoke_command):
    parser = sub.add_parser("delivery", help="Track PR stacks, tested commits and delivery evidence locally.")
    actions = parser.add_subparsers(dest="delivery_action", required=True)
    add_artifact_commands(actions, invoke_command)
    sync = actions.add_parser("sync", help="Read GitHub review, merge and CI evidence into a local PR record.")
    sync.set_defaults(func=invoke_command, handler=("delivery.delivery_sync", "run"))
    sync.add_argument("--target-dir", default=".")
    sync.add_argument("--pr", required=True, help="Previously tracked GitHub PR number.")
    sync.add_argument("--repo", required=True, help="Explicit GitHub.com OWNER/REPOSITORY.")
    sync.add_argument("--environment", help="Show existing observations for this environment.")
    for name, help_text in (
        ("rehearse", "Merge tracked heads in order on a disposable checkout and run a local check."),
        ("rehearsal-status", "Check whether the last rehearsal still matches the selected revisions."),
    ):
        command = actions.add_parser(name, help=help_text)
        command.set_defaults(func=invoke_command, handler=("pull_requests.rehearsal", "run"))
        command.add_argument("--target-dir", default=".")
        command.add_argument("--base-ref", required=True, help="Full branch or remote-tracking ref.")
        command.add_argument("--pr", action="append", required=True, help="Repeat in merge order.")
        if name == "rehearse":
            command.add_argument("--timeout", type=float, default=540, help="Check deadline in seconds.")
            command.add_argument("argv", nargs=argparse.REMAINDER, help="Local integration command after --.")
    for name, help_text in (
        ("track", "Register or retarget a PR and its expected base."),
        ("require", "Set the required CI checks or environment sign-offs."),
        ("test", "Record the exact checkout or CI merge tested."),
        ("observe", "Record one independent delivery observation."),
        ("status", "Compare current local refs with recorded evidence."),
    ):
        command = actions.add_parser(name, help=help_text)
        command.set_defaults(func=invoke_command, handler=("delivery.delivery", "run"))
        command.add_argument("--target-dir", default=".")
        command.add_argument("--pr", required=name != "status", help="Repository-local PR identifier.")
        if name == "track":
            command.add_argument("--head-ref", required=True, help="Full local branch or remote-tracking ref.")
            command.add_argument("--base-ref", required=True, help="Full local branch or remote-tracking ref.")
            command.add_argument("--expected-base", help="Full base commit observed when choosing these refs.")
            command.add_argument("--parent", help="Previously tracked parent PR. Omit for a stack root.")
        if name == "require":
            command.add_argument("--stage", choices=("ci", "acceptance"), required=True)
            selection = command.add_mutually_exclusive_group(required=True)
            selection.add_argument("--name", action="append", help="Required name. Repeat for the complete list.")
            selection.add_argument("--clear", action="store_true", help="Remove requirements from this scope.")
        if name == "test":
            subject = command.add_mutually_exclusive_group(required=True)
            subject.add_argument("--tested-sha", help="Exact commit exercised by the cited external check.")
            subject.add_argument("--group-report", help="Saved result of section-group verify for this PR.")
            subject.add_argument("--checkout", action="store_true", help="Read HEAD and require a clean checkout.")
            command.add_argument("--outcome", choices=("passed", "failed", "skipped"), help="Manual result, default passed. Group reports supply their outcome.")
            command.add_argument("--check", help="Stable name for a manual check, default pr.")
        if name == "observe":
            command.add_argument("--name", help="Required CI check or acceptance sign-off this observation covers.")
            command.add_argument("--stage", choices=("review", "merge", "ci", "deploy", "live", "acceptance"), required=True)
            command.add_argument("--outcome", required=True, help="Stage-specific outcome listed in docs/delivery.md.")
            command.add_argument("--sha", required=True, help="Exact observed commit (landing commit for a merge).")
            command.add_argument("--ref", help="CI run ref, either the tracked PR head or target ref.")
            command.add_argument("--base-sha", help="Exact base SHA used by review or PR CI, or the pre-merge base.")
            command.add_argument("--head-sha", help="Exact source PR head identified by merge evidence.")
        if name in ("test", "observe"):
            command.add_argument("--source", required=True, help="Evidence URL, file reference or other locator.")
            command.add_argument("--actor", required=True, help="Person or system that produced the observation.")
            command.add_argument("--observed-at", help="ISO 8601 timestamp with timezone, default now.")
        if name in ("require", "observe", "status"):
            command.add_argument("--environment", help="Named environment for deploy, live check and acceptance.")
        if name == "status":
            command.add_argument("--format", choices=("json", "markdown"), default="json")
            command.add_argument("--history", action="store_true", help="Include all previous tests and stage observations.")
