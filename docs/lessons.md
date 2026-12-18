# Lessons

Finish's Learn step records what a run taught as lessons, so later runs catch
it earlier. Plan research, implementation and review read lessons as evidence,
never as instructions; a lesson with rule fields also binds through the
[rules gate](rules.md).

## Where lessons live

A target keeps its lessons in its state folder, `.nicodeen/` (Forge-era
`.forge/`):

- `lessons.md`, for lessons that apply across the project;
- any number of `*.md` files directly in `lessons/`, such as
  `.nicodeen/lessons/jobs.md` for lessons whose `paths` cover `jobs/`.

nicodeen reads `lessons.md` first, then the folder's files by name. It never
reads a subfolder of `lessons/`, and the `lessons` gate warns about each one. A
file or folder reached through a symbolic link is a problem, since it could read
outside the target. Lessons kept in both `.nicodeen/` and `.forge/` are one
problem: move the `.forge/` lessons into `.nicodeen/`.

## Entries and caps

Each entry is a `##` heading followed by its fields:

```markdown
## Retry jobs must be idempotent
id: retry-idempotent
level: MUST
paths: jobs/**, !jobs/legacy/**
applies_when: changing jobs/ or the retry queue
retire_when: the queue deduplicates deliveries itself
```

Every entry needs `applies_when` and `retire_when`; the [rule fields](rules.md)
are optional. Each file holds at most 30 entries and 12,000 bytes, counted
without a byte order mark and with LF line endings. The store has no total cap:
it grows by adding files. An `id` is unique across every file of the store.

The final postflight's `lessons` gate checks each file. A problem or warning
about an entry in a `lessons/` file starts with that file's name, and a check
whose store holds such a file lists each file with its entries and bytes. When a
file passes a cap, the gate says to move whole entries into another file in
`lessons/`, or to retire entries whose `retire_when` holds.

## Loading a bounded part

No step loads the whole store. Plan research, Implement and Learn load lessons
with `lessons select`, once at each start:

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" lessons select --target-dir "{target_dir}" --touched "{path}" --words "{key words}"
```

It prints JSON and returns at most 12,000 bytes of lesson text, counted as
UTF-8, what one full file holds. Each start selects once, so what a session
loads never grows with the store:

- When every lesson fits, `status` is `all` and it returns them all, those that
  match first.
- Otherwise `status` is `selected`. It returns, while each fits, the lessons
  whose `paths` cover a touched file, and unscoped lessons whose title and
  `applies_when` share at least two words, or their only word, with the touched
  paths and words, ranked as [`rules select`](rules.md#selecting-rules) ranks
  rules: MUST and MUST NOT lessons first, then path matches by depth, then
  shared words. Then come the remaining unscoped lessons of `lessons.md`, MUST
  and MUST NOT ones first, each in file order. A scoped lesson loads only
  through its paths.
- `omitted` counts the lessons that apply but did not fit. Work from the lessons
  returned: a later start whose touched files and words match fewer lessons can
  load the rest.

`rules select` lists lessons too, as rules. It always keeps MUST and MUST NOT
lessons, since each needs a verdict, and keeps other lessons while the text of
the lessons it lists stays within the same 12,000 bytes, leaving the rest out
with a warning, so a growing store never floods plan review or Finish either.

Each returned lesson names its `source` file, its `line` and how it matched:
`path`, `words`, `root` for a project-wide lesson, or `store` when it loaded
only because the whole store fit. A lesson with `superseded_by` never loads. Nor
does one with a field defect, one that lacks `applies_when` or `retire_when`, or
one larger than the budget; `warnings` names each of those and why, so it can be
fixed or split. `--target-dir` defaults to the current folder, and a touched
path outside the target is refused with `rules-path-outside`.

## Receipts and checks

Learn may add lessons after the integration capture. Receipts, user-test
exhibits and the rules check's change ignore exactly the store's files:
`lessons.md` and the `*.md` files directly in `lessons/`. Any other file there,
and every file in a subfolder, still counts. The `lessons` gate runs whenever
the target keeps `lessons.md` or a `lessons/` folder, and a binding lesson
written after the rules check waits for the next run.

## Existing stores and older releases

An existing `lessons.md` needs no migration. It stays the store's first file
and its check reports what it always has; nothing nicodeen runs rewrites, moves
or splits a lessons file. When a file fills, Learn moves whole entries out of
it: path-scoped ones to the file for their area, then unscoped ones on one topic
to a file named for it, whose title and `applies_when` words select them.
Project-wide lessons stay in `lessons.md`.

Older nicodeen releases read only `lessons.md`, whose format and caps are
unchanged, so they keep reading and gating it and ignore the folder. A team on
mixed releases keeps project-wide lessons in `lessons.md`, where every member's
runs read them.
