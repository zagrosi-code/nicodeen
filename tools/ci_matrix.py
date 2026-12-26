"""Schedule the named pytest steps in validate.yml. Each string is one runner."""

import json
import os


def jobs(system: str, python: str, *partitions: str):
    for partition in partitions:
        yield {"os": f"{system}-latest", "python": python, "suites": partition.split()}


def matrix(event: str):
    """Only pull requests take the shorter route. Manual and main runs cover every runtime."""
    if event == "pull_request":
        yield from jobs("ubuntu", "3.12", "shared-1 team", "shared-2 runtime finish", "shared-3 shared-7 platform search",
                        "shared-4 native posix parallel", "shared-5", "shared-6 project", "portable-4 parallel-run parallel-steering",
                        "portable-2 portable-3 junctions compare compare-page compare-screens", "portable-1 aliases undo questions",
                        "branches checkouts overnight")
        yield from jobs("windows", "3.12", "platform finish", "shared-6", "junctions questions", "undo", "overnight")
        yield from jobs("macos", "3.12", "platform native shared-6 overnight", "aliases undo finish questions")
        for python in ("3.11", "3.x"):
            yield from jobs("ubuntu", python, "runtime")
        return
    yield from jobs("windows", "3.12", "branches")
    yield from jobs("ubuntu", "3.12", "branches search")
    yield from jobs("ubuntu", "3.11", "branches search")


if __name__ == "__main__":
    print("matrix=" + json.dumps({"include": list(matrix(os.environ["GITHUB_EVENT_NAME"]))}))
