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
                        "portable-2 portable-3 junctions compare", "portable-1 aliases undo questions", "branches checkouts overnight")
        yield from jobs("windows", "3.12", "platform finish", "shared-6", "junctions questions", "undo", "overnight")
        yield from jobs("macos", "3.12", "platform native shared-6 overnight", "aliases undo finish questions")
        for python in ("3.11", "3.x"):
            yield from jobs("ubuntu", python, "runtime")
        return

    # Keep the browser jobs separate on Windows. On macOS each of the two that open the most pages nearly fills a runner.
    yield from jobs("windows", "3.12", "shared-1 shared-3", "shared-2 portable-4", "shared-4 undo", "shared-5",
                    "shared-6 parallel-run", "shared-7 aliases", "portable-1 portable-3 junctions", "team platform", "branches",
                    "checkouts runtime", "parallel", "portable-2", "parallel-steering finish", "questions project", "overnight search",
                    "compare")
    yield from jobs("macos", "3.12", "shared-1 shared-6 team checkouts questions", "shared-2 shared-4 aliases branches search",
                    "shared-3 shared-7 portable-1 portable-4 finish overnight", "shared-5 project undo", "compare parallel runtime",
                    "portable-2 portable-3 native posix platform junctions parallel-run parallel-steering")
    for python in ("3.x", "3.11", "3.12"):
        yield from jobs("ubuntu", python, "shared-1 shared-2 shared-6 shared-7 team runtime platform undo finish questions",
                        "shared-3 shared-4 aliases portable-2 portable-3 junctions native posix parallel parallel-run parallel-steering overnight",
                        "shared-5 portable-1 portable-4 project branches checkouts search compare")


if __name__ == "__main__":
    print("matrix=" + json.dumps({"include": list(matrix(os.environ["GITHUB_EVENT_NAME"]))}))
