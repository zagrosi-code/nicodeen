"""Schedule the named pytest steps in validate.yml. Each string is one runner."""

import json
import os


def jobs(system: str, python: str, *partitions: str):
    for partition in partitions:
        yield {"os": f"{system}-latest", "python": python, "suites": partition.split()}


def matrix(event: str):
    """Only pull requests take the shorter route. Manual and main runs cover every runtime."""
    if event == "pull_request":
        yield from jobs("ubuntu", "3.12", "shared-1 team", "shared-2 runtime", "shared-3 platform",
                        "shared-4 native posix parallel parallel-run parallel-steering", "shared-5", "shared-6 project", "portable-1 portable-4",
                        "portable-2 portable-3 junctions", "aliases undo shared-7", "finish branches checkouts")
        yield from jobs("windows", "3.12", "platform finish", "shared-6", "junctions", "undo")
        yield from jobs("macos", "3.12", "platform native shared-6", "aliases undo finish")
        for python in ("3.11", "3.x"):
            yield from jobs("ubuntu", python, "runtime")
        return

    # Keep the browser jobs separate on Windows. On macOS the page checks fill a runner alone.
    yield from jobs("windows", "3.12", "shared-1", "shared-2", "shared-3", "shared-4 undo", "shared-5",
                    "shared-6 junctions", "shared-7", "portable-1", "portable-2", "portable-3 runtime", "portable-4", "team",
                    "branches platform", "project", "checkouts", "aliases finish",
                    "parallel", "parallel-run", "parallel-steering")
    yield from jobs("macos", "3.12", "shared-1 shared-6 team checkouts", "shared-2 shared-4 aliases branches",
                    "shared-3 shared-7 portable-1 portable-4 project parallel", "shared-5",
                    "portable-2 portable-3 native posix runtime platform junctions undo finish parallel-run parallel-steering")
    for python in ("3.x", "3.11", "3.12"):
        yield from jobs("ubuntu", python, "shared-1 shared-2 shared-6 shared-7 team runtime platform undo finish",
                        "shared-3 shared-4 aliases portable-2 portable-3 junctions native posix",
                        "shared-5 portable-1 portable-4 project branches checkouts", "parallel parallel-run parallel-steering")


if __name__ == "__main__":
    print("matrix=" + json.dumps({"include": list(matrix(os.environ["GITHUB_EVENT_NAME"]))}))
