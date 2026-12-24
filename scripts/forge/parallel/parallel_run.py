"""Build a plan with several agents at once: hand sections out, start agents, bring in what holds, stop at what somebody decides."""

from __future__ import annotations

import argparse
from datetime import UTC, datetime
from pathlib import Path
import sys
import time
from typing import Any

from ..core import markdown as _markdown
from ..core import output as _output
from ..core.command_args import command
from ..team import team_workflow as _team_workflow
from . import parallel_choice as _choice
from . import parallel_claims as _claims
from . import parallel_hosts as _hosts
from . import parallel_ledger as _ledger
from . import parallel_marker as _marker
from . import parallel_merge as _merge
from . import parallel_packet as _packet
from . import parallel_rehearse as _rehearse
from . import parallel_view as _view
from . import parallel_worker as _worker
from . import parallel_worktree as _worktree

STOP = "stop"  # In a run's folder: ends the command that builds it.
STOP_SECONDS = 30  # For that command to end. A merge or a hand-out takes it longer.
POLL_SECONDS = 1.0
MINUTES = 90  # For one attempt at a section.
OPTIONS = ("target_dir", "workers", "share", "apart", "setup", "worktrees", "host", "model", "minutes", "tries", "timeout", "more")


def _literal(args: argparse.Namespace) -> list[str]:
    """The words after --, which go to the host as they are."""
    more = getattr(args, "more", None) or []
    if more and more[0] != "--":
        raise ValueError(f"{more[0]} is no option of this command. Options for the host itself come after --.")
    return more[1:]


def _models(names: list[str], hosts: list[str]) -> dict[str, str]:
    """The model for each host, from `sonnet` for the only one or `codex=gpt-6.2` for one of several."""
    found = {}
    for name in names:
        host, given, model = name.partition("=")
        if not given or host not in _hosts.HOSTS:
            if len(hosts) != 1:
                raise ValueError(f"Say whose model {name} is, as in --model {(hosts or _hosts.HOSTS)[0]}={name}.")
            host, model = hosts[0], name
        found[host] = model
    return found


def _keep(run: _ledger.Run, args: argparse.Namespace) -> None:
    """Save what a command was told, so that the next one needs only the plan's name."""
    given = {name: value for name in OPTIONS if (value := _literal(args) if name == "more" else getattr(args, name, None))}
    hosts = given.get("host") or run.options.get("host") or []
    if "model" in given:
        given["model"] = _models(given["model"], hosts)
    if given.get("more") and len(hosts) != 1:
        raise ValueError("What comes after -- is for one host: name it with --host, and no other.")
    for host in hosts:
        _hosts.installed(host)
    if given:
        with _ledger.edit(run) as saved:
            for name in {"share", "apart"} & set(given):  # Each command adds to these.
                given[name] = list(dict.fromkeys([*saved.options.get(name, []), *given[name]]))
            saved.options |= given
            saved.root, saved.target = run.root, run.target
            for worker in saved.open_workers if "share" in given else []:
                worker.checked = ""  # What was open about such a file may be settled now.


class Build(_view.Picture):
    """A build that a command changes."""

    def __init__(self, run: _ledger.Run, args: argparse.Namespace):
        super().__init__(run, args)
        _ledger.refuse_other_branch(run)
        (run.folder / STOP).unlink(missing_ok=True)  # It was for the command before this one.
        self.came_in: list[str] = []
        self.failed: dict[str, str] = {}
        self.notes: list[str] = []
        self.tidy()
        for worker in self.run.open_workers:
            if why := _merge.settle(self.run, worker):
                self.say(f"{worker.section}: {why}")

    def say(self, words: str) -> None:
        """Tell whoever watches, at the moment it happens."""
        print(f"{datetime.now():%H:%M} {words}", file=sys.stderr, flush=True)

    @property
    def stopped(self) -> bool:
        """Whether somebody ended the build while this command works on it. It starts nothing any more then."""
        return (self.run.folder / STOP).exists()

    def tidy(self) -> None:
        """Free the sections whose hand-out was cut short, or whose worktree somebody removed."""
        for worker in self.run.open_workers:
            if not worker.ready_at or not Path(worker.worktree).is_dir():
                if worker.ready_at:
                    _worker.stop(self.run, worker)
                    self.say(f"{worker.section}: its worktree is gone, so it is handed out again")
                _packet.drop(self.run, worker, _worker.spent(self.run, worker) if worker.attempts else None)

    # Handing out and starting

    def hand_out(self) -> list[_ledger.Worker]:
        """Give each section that can go on now a worktree with everything in it."""
        names, _ = self.next(self.stages())
        if not names:
            return []
        if left := _packet.uncommitted(Path(self.run.root), self.plans, untracked=False):
            self.failed = dict.fromkeys(names, f"no commit has your changes to {_markdown.some(left)}, so no worker would see them: commit them or set them aside")
            return []
        for name in names:
            task = self.work.tasks[name]
            if (team := _team_workflow.guard(task.plan.folder, task.plan.target, task.section)) and not team["success"]:
                raise _choice.ChoiceError(team)
        if not self.run.workers:
            for note in self._warnings():
                self.note(note)
        self.say(f"handing out {', '.join(names)}")
        self.failed = _packet.hand_out(self.run, [self.work.tasks[name] for name in names], self.work.guesses)
        handed = [self.run.workers[name] for name in names if name not in self.failed]
        for worker in handed:
            for name, new in worker.renamed.items():
                self.note(f"{worker.section} makes {new} and not {name}, whose number another file has.")
        return handed

    def note(self, words: str) -> None:
        """Tell it now, and with the answer again, which can take hours."""
        self.say(words)
        self.notes.append(words)

    def _warnings(self) -> list[str]:
        """What somebody may want to know before the first section goes out: what the worktrees lack, and how the work is shared out."""
        root, pay = Path(self.run.root), self.work.pays(None)
        new, (settings, environments) = _packet.uncommitted(root, self.plans, untracked=True), _packet.missed(self.run)
        return [*([] if _ledger.branch(root) else ["This checkout is on no branch, so what comes in is on none either: give it one with git switch -c NAME."]),
                *([f"No commit has {_markdown.some(new)}, so the workers do not see it."] if new else []),
                *([f"The worktrees do not get {_markdown.some(settings)}, which Git ignores. If the checks need it, list it in {_worktree.INCLUDE}."] if settings else []),
                *([f"The worktrees do not get {_markdown.some(environments)}, which Git ignores. If the checks need it, name the command that makes it with --setup. A copy "
                   "would lead back to this checkout."] if environments else []),
                *_choice.unused(self.work.nobody),
                *([f"One at a time: {pay.why}. To have more at once, add --workers with a number."]
                  if not self.run.options.get("workers") and not pay.worth and len(self.work.tasks) > 1 else [])]

    @property
    def hosts(self) -> list[str]:
        return self.run.options.get("host") or [_hosts.default()]

    def host(self, worker: _ledger.Worker) -> str:
        """The host for a new worker: the named ones take turns."""
        return self.hosts[list(self.run.workers).index(worker.section) % len(self.hosts)]

    def by_hand(self, worker: _ledger.Worker, why: str) -> dict[str, str]:
        """Note that somebody else starts an agent, and say with which words."""
        host = self.host(worker)
        _worker.by_hand(self.run, worker, host, why)
        return {"section": worker.section, "worktree": worker.worktree, **_hosts.by_hand(host, Path(worker.worktree), _packet.page(worker))}

    def launch(self, worker: _ledger.Worker, host: str, why: str, **words: str) -> bool:
        """Start an agent on a section, unless the build was stopped; whether it works."""
        if self.stopped:
            return False
        options, own = self.run.options, worker.own.get(host, {})
        chosen = {"model": options.get("model", {}).get(host, ""), "minutes": options.get("minutes", MINUTES)} | own
        chosen["more"] = [*(options.get("more", []) if self.hosts == [host] else []), *own.get("more", [])]
        try:
            _worker.launch(self.run, worker, host=host, why=why, **chosen, **words)
        except (OSError, ValueError) as exc:
            self.failed[worker.section] = str(exc)
            return False
        if self.stopped:  # Whoever did that did not see this agent yet.
            _worker.stop(self.run, worker)
        return not self.stopped

    def prepare(self, worker: _ledger.Worker, opens: list[str]) -> Path:
        """Write a worker's page again, with what is open on it, and close the books on what it did before."""
        if any(row["id"] == "plan-changed" for row in worker.found):
            _packet.renew(self.run, worker)
            opens.append(f"The runs you recorded count no more. Record that the check fails without your change with `--before {worker.base[:12]}`.")
        path = _packet.write(self.run, worker, opens)
        _ledger.change(self.run, worker.section, found=[], checked="", trouble={}, asked="")
        return path

    def send(self, worker: _ledger.Worker, why: str, opens: list[str], *, host: str = "", fresh: bool = False) -> None:
        """Let an agent go on with a section: the same one in its conversation, or a new one that finds what is there."""
        last, said = worker.attempts[-1], _worker.told(self.run, worker)
        path = self.prepare(worker, opens)
        host = host or last.host
        goes_on = not fresh and host == last.host and said.begun
        self.launch(worker, host, why, **({"again": said.session or last.session, "ask": _hosts.go_on(path, opens)} if goes_on else {}))

    # The loop

    def step(self) -> bool:
        """Do everything that can be done now, and return whether there was anything."""
        self.tidy()
        did = False
        for worker in self.run.open_workers:
            if self.stopped:
                return did
            found = _view.stage(self.run, worker, self.begun)
            if found.now == _view.ENDED:
                opens = _claims.look(self.run, worker)
                self.say(f"{worker.section} ended: " + ("; ".join(item.says for item in opens) or "nothing is open"))
                did = True
            elif found.now == _view.NEW:
                self.launch(worker, self.host(worker), _worker.FIRST)
                did = True
            elif found.now in {_view.BACK, _view.AGAIN} and worker.attempts[-1].folder:
                why = {_view.AGAIN: _worker.ASKED if found.kind in {_view.STOPPED, _view.LIMIT} else _worker.AGAIN}.get(
                    found.now, _worker.MERGED if found.kind in _worker.CAME_IN else _worker.BACK)
                self.say(f"{worker.section} {found.now}" + (f": {found.says}" if found.says else ""))  # Why it goes back was told already.
                self.send(worker, why, list(found.open))
                did = True
        ready = [name for name, found in self.stages().items() if found.now == _view.READY]
        if ready and not self.stopped:
            self.bring_in(self.run.workers[max(ready, key=lambda name: self.work.chains.get(name, 0.0))])
            did = True
        for worker in self.hand_out() if not (self.failed or self.stopped) else []:
            if self.launch(worker, self.host(worker), _worker.FIRST):
                self.say(f"{worker.section} is being built with {_hosts.NAMES[worker.attempts[-1].host]}")
            did = True
        return did

    def bring_in(self, worker: _ledger.Worker, review: list[str] = _merge.DEFERRED, waiver: list[str] | None = None) -> str:
        """Merge a section and clean up after it; why it is not in, or nothing."""
        if opens := _claims.look(self.run, worker):  # Its files may have changed since the last look.
            return "; ".join(item.says for item in opens)
        self.say(f"{worker.section}: merging and checking")
        try:
            worker = _merge.bring_in(self.run, worker, review, waiver)
        except _merge.NotIn as exc:
            self.say(f"{worker.section} is not in: {str(exc).splitlines()[0]}")  # The rest is for whoever settles it.
            return str(exc)
        self.say(f"{worker.section} came in as {worker.merge[:9]}")
        self.came_in.append(worker.section)
        if why := _merge.sweep(self.run, worker):
            self.notes.append(f"{worker.worktree} stays: {why}.")
        self.read()
        self.look_ahead()
        return ""

    def look_ahead(self) -> None:
        """Rehearse the merges to come, and tell of a clash once."""
        others = [worker for worker in self.run.open_workers if worker.attempts]
        try:
            clashes = [clash._asdict() for clash in _rehearse.ahead(self.run, others)] if others else []
        except (OSError, ValueError) as exc:
            self.say(f"the next merges could not be rehearsed: {exc}")
            return
        for clash in clashes:
            if clash not in self.run.ahead:
                self.say(_view.clash_text(clash))
        with _ledger.edit(self.run) as saved:
            saved.ahead = clashes

    def go(self, minutes: float | None) -> str:
        """Build until everything is in, somebody has to decide, or the time is over; which of them it was."""
        self.begun, until = datetime.now(UTC), time.monotonic() + 60 * minutes if minutes is not None else None
        while True:
            did = self.step()
            stages = self.stages()
            if self.stopped:
                return "stopped"
            if self.failed or self._new(stages):
                return "decide"
            if not did and not any(found.now in _view.TAKEN for found in stages.values()):
                return "decide" if self.work.tasks else "in"
            if until is not None and time.monotonic() > until:
                return "works"
            if not did:
                time.sleep(POLL_SECONDS)

    def _new(self, stages: dict[str, _view.Stage]) -> bool:
        """Whether there is a decision that nobody was told of, and note that they are now."""
        new = [(name, says) for name, found in stages.items() if found.now in {_view.DECIDE, _worker.QUIET}
               and self.run.workers[name].asked != (says := f"{found.kind}: {found.says if found.now == _view.DECIDE else ''}")]
        for name, says in new:
            _ledger.change(self.run, name, asked=says)
        return bool(new)

    def answer(self, state: str) -> int:
        stages = self.stages()
        done, going = state == "in", any(found.now in _view.TAKEN for found in stages.values())
        decide = [item for item in self.decisions(stages) if state != "stopped" or stages[item["section"]].kind != _view.STOPPED]
        for why in dict.fromkeys(self.failed.values()):
            names = [name for name, reason in self.failed.items() if reason == why and not any(item["section"] == name for item in decide)]
            decide += [{"section": ", ".join(names), "says": f"it could not start: {why}", "ways": {"try again": _say(self.run, "run")}}] if names else []
        return _output.print_json({
            "success": done or state in {"works", "stopped"} and not decide, "state": state, "headline": self.headline(stages), "came_in": self.came_in,
            **({"sections": self.rows(stages)} if done or going or not decide else {}), **({"decide": decide} if decide else {}),
            **({"ahead": self.run.ahead} if self.run.ahead and not done else {}), **({"notes": self.notes} if self.notes else {}), **self.after(stages)},
            0 if done or not decide else 1, text=_view.text)


def run(args: argparse.Namespace) -> int:
    """Build with headless agents until everything is in or somebody has to decide."""
    with _ledger.coordinate(args) as found:
        _keep(found, args)
        build = Build(found, args)
        _hosts.installed(build.hosts[0])
        try:
            state = build.go(args.wait)
        except KeyboardInterrupt:
            state = "works"
        return build.answer(state)


def start(args: argparse.Namespace) -> int:
    """Hand out what can go on now, and say how each worker starts, or start them."""
    with _ledger.coordinate(args) as found:
        _keep(found, args)
        build = Build(found, args)
        if args.launch:
            _hosts.installed(build.hosts[0])
        left = [worker for worker in found.open_workers if not worker.attempts]  # Handed out by a command that ended too early.
        rows = []
        for worker in [*left, *build.hand_out()]:
            if args.launch:
                rows += [{"section": worker.section, "worktree": worker.worktree}] if build.launch(worker, build.host(worker), _worker.FIRST) else []
            else:
                rows.append(build.by_hand(worker, _worker.FIRST))
        stages = build.stages()
        if rows and not args.launch:
            build.notes.append(f"An agent that starts others gives each one its sentence. Claude Code first needs: /add-dir {_packet.base(found)}")
        good = bool(rows) and not build.failed
        return _output.print_json({
            "success": good, "headline": build.headline(stages), "start": rows,
            "not_in": build.failed | {item.section: item.text for item in build.next(stages)[1]}, "notes": build.notes,
            **({"next_command": _view.go_on(found)} if args.launch else
               {"next_action": "Once they report, bring their work in, and start the next ones.", "next_command": _say(found, "merge")})},
            0 if good else 1, text=_view.text)


def _say(found: _ledger.Run, action: str, *words: str) -> str:
    return _output.shell_command(command("parallel", action, *found.flags, *words))


def resume(args: argparse.Namespace) -> int:
    """Go on with a section that stopped, went wrong or asked something."""
    with _ledger.coordinate(args) as found:
        build, worker = Build(found, args), found.worker(args.section)
        now = _view.stage(found, worker)
        if now.now == _view.IN:
            raise ValueError(f"{worker.section} is in already.")
        if now.now in _view.AT_WORK:
            raise ValueError(f"{worker.section} is being built. Stop it first: {_say(found, 'stop', '--section', worker.section)}")
        if now.now == _view.ENDED:
            _claims.look(found, worker)
            now = _view.stage(found, worker)
        opens = [*now.open, *([f"The coordinator says: {args.say}"] if args.say else [])] or ["Go on from what is in your folder."]
        host, headless = (args.host or [""])[0], bool(worker.attempts and worker.attempts[-1].folder)
        rows = []
        if headless or args.launch or host or args.fresh:
            _hosts.installed(host := host or (worker.attempts[-1].host if headless else build.host(worker)))
            own = worker.own.get(host, {})
            given = {"model": _models(args.model or [], [host]).get(host), "minutes": args.minutes, "more": [*own.get("more", []), *_literal(args)]}
            _ledger.change(found, worker.section, own={**worker.own, host: own | {name: value for name, value in given.items() if value}})
            build.send(worker, _worker.ASKED, opens, host=host, fresh=args.fresh or not headless)
        else:
            build.prepare(worker, opens)
            rows.append(build.by_hand(worker, _worker.ASKED))
        return _output.print_json({"success": not build.failed, "headline": build.headline(build.stages()), "start": rows, "not_in": build.failed,
                                   "next_command": _view.go_on(found)}, 1 if build.failed else 0, text=_view.text)


def merge(args: argparse.Namespace) -> int:
    """Check the sections whose agents ended, and bring in each one with nothing open."""
    with _ledger.coordinate(args) as found:
        if args.timeout:
            with _ledger.edit(found) as saved:
                saved.options["timeout"] = args.timeout
        build = Build(found, args)
        build.begun = datetime.now(UTC)
        chosen = [found.worker(args.section)] if args.section else sorted(found.open_workers, key=lambda worker: -build.work.chains.get(worker.section, 0.0))
        review = ["--review-status", args.review_status, *(word for name in args.review_artifact for word in ("--review-artifact", name)),
                  *(word for name in args.review_model for word in ("--review-model", name))] if args.review_status else _merge.DEFERRED
        for worker in chosen:
            if (now := _view.stage(found, worker, build.begun)).now == _view.ENDED:
                _claims.look(found, worker)
                now = _view.stage(found, worker, build.begun)
            if now.now == _view.READY or now.kind == _view.REVIEW and args.review_status:
                why = build.bring_in(worker, review, args.red_waiver)
            else:
                why = "" if now.now == _view.IN else now.says or "; ".join(now.open) or now.now
            if why:
                build.failed[worker.section] = why
        stages = build.stages()
        open_ = [name for name in build.failed if name in stages and (args.section or stages[name].now not in _view.TAKEN)]
        return _output.print_json({
            "success": not open_, "headline": build.headline(stages), "came_in": build.came_in, **({"not_in": build.failed} if build.failed else {}),
            **({"decide": decide} if (decide := build.decisions(stages)) else {}), "notes": build.notes,
            **(build.after(stages) if not build.work.tasks else {"next_command": _view.go_on(found) if found.headless else _say(found, "start")})},
            1 if open_ else 0, text=_view.text)


def stop(args: argparse.Namespace) -> int:
    """End agents and keep what they did, also when their sections are given up."""
    what, target = _ledger.named(args)
    _ledger.refuse_worker(target)
    if (found := _ledger.find(what, target)) is None:
        raise ValueError(f"No section of {what.name} is handed out.")
    ended, left, notes = [], {}, []
    until = time.monotonic() + STOP_SECONDS
    while True:
        if not args.section:
            (found.folder / STOP).touch()  # First: else the command that builds it would start them again.
        for worker in [found.worker(args.section)] if args.section else found.open_workers:
            if (now := _worker.pulse(found, worker)).at_work or now.now == _worker.NONE and worker.attempts:
                if why := _worker.stop(found, worker):
                    left[worker.section] = why
                elif worker.section not in ended:
                    ended.append(worker.section)
                    notes += [] if worker.attempts[-1].folder else [f"{worker.section}: somebody else started its agent. End it there too, if it still works."]
        busy = not args.section and _marker.busy(found.folder)
        if not busy or time.monotonic() > until:
            break
        time.sleep(POLL_SECONDS)
        found = _ledger.find(what, target) or found  # It may have begun to start one more agent.
    if args.section and not ended and not left:
        notes.append(f"No agent is at work on {found.worker(args.section).section}.")
    if busy:
        notes.append("The command that builds it ends once the merge or the hand-out that it is in is over. It starts no agent any more.")
    answer: dict[str, Any] = {"success": not left, "stopped": ended, "not_in": left, "notes": notes}
    if args.give_up and busy:
        answer |= {"success": False, "next_action": "Give the sections up once it has ended:", "next_command": _say(found, "stop", "--give-up")}
    elif args.give_up and not left:
        with _ledger.coordinate(args) as run:
            for worker in [run.worker(args.section)] if args.section else run.open_workers:
                _merge.settle(run, worker)
                if worker.open and (stays := _merge.give_up(run, worker)):
                    left[worker.section] = stays
        answer["next_action"] = "These sections are free again: build them here one after the other, or hand them out anew with parallel run."
    else:
        answer |= {"next_action": "Their files stay as they are. This goes on with them:", "next_command": _view.go_on(found)}
    return _output.print_json(answer, 0 if answer["success"] else 1, text=_view.text)
