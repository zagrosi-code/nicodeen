# Choosing models for delegated work

Ask “Use a fast model to locate callers, our strongest reviewer for risky
changes and one writer for the section. Show me what actually ran.”
The writer stays in the current session. nicodeen chooses a tier for each
delegation and checks the models the host and user allow.

To try this without making a model request, set `plugin_root` to your
nicodeen checkout or installation and copy this example into
`choices.json`. The names are examples. Replace them with IDs available to
your host. Pass the policy explicitly. nicodeen never discovers one in the
working tree or treats a policy as permission to send data.

```json
{
  "preference": "balanced",
  "tiers": {
    "fast": {"model": "quick"},
    "economy": {"model": "inexpensive"},
    "mid": {"model": "regular"},
    "capable": {"model": "strong"}
  },
  "roles": {
    "test-author": {"model": "independent"}
  }
}
```

```bash
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --policy choices.json --role lookup --preference speed --pretty
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --policy choices.json --role section-review --risk high --preference cost --pretty
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --policy choices.json --role section-review --model exact --available-model exact --pretty
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --policy choices.json --role lookup --model missing --available-model quick --pretty
```

These select `quick`, `strong`, then `exact`. The fourth stops with an
unavailable-model error. Repeat `--available-model` for every permitted ID
if the host exposes a list. Without a list the host still needs to confirm
availability. The command never probes credentials or starts a host agent.

## How the choice is made

Supply `--complexity` for the breadth of reasoning and `--risk` for the
consequence of a mistake. Both default to `low`. Use `medium` for several
interacting paths or a change with multiple callers. Use `high` for
system-wide reasoning or a mistake that could lose data, for example.

| Situation | Default choice |
|---|---|
| `writer` | Keep the session model and one writer per section |
| High risk or complexity, `whole-review`, `debug`, `test-author`, approved retry | Capable |
| `section-review` or medium risk | Mid or higher |
| Medium complexity with a balanced preference | Mid |
| Bounded `lookup` or `research` | Fast |
| `user-test` | Session model unless risk, complexity or preference changes it |

Use `whole-review` for the review of a one-section plan. A `quality`
preference picks the capable tier for delegations. For low-risk work eligible
for a faster model, `speed` selects fast and `cost` selects economy if configured,
otherwise fast. These are user mappings. No price or latency is assumed.

An explicit `--model` takes precedence, then a user-defined role, then the
chosen tier. The command-line preference overrides the configured preference.
A provider defaults to `host`. When no mapping is available, the
[host tier guidance](../skills/nicodeen/references/providers.md#model-tiers)
applies. A host default is labelled. Keep user choices even when unavailable
and ask before changing them.

## Record a result

Run the delegation in the host using its controls. Repeat the same arguments
with `--outcome succeeded` or `--outcome failed`. Supply only observations
the host actually gives you. This example records a synthetic failure
and previews an approved retry.

```bash
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --policy choices.json --role lookup --task callers --outcome failed --observed-model quick --seconds 8 --input-tokens 200 --output-tokens 10 --estimated-cost-usd 0.002 --output first.json
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --policy choices.json --role lookup --task callers --retry-of first.json --allow-escalation --pretty
```

The failed command exits nonzero and saves the trace. Use one distinct path
per attempt. A retry must reference the failed first attempt for the same
role and task. It requests the capable tier and preserves explicit choices.
An explicitly approved replacement needs a new `--model`. Stop after one
retry. Never retry by assuming an unavailable model has become available.

Previews are repeatable. Before sending a retry packet or recording its host
outcome, the helper exclusively creates a `.nicodeen-retry-<attempt ID>`
marker beside the first trace. Keep the marker and trace together. Competing
commands in that directory share one retry even with different outputs.
An unwritable directory blocks the retry. A failed or interrupted request
still consumes it because the provider may already have received the packet.

The trace separates the selected ID from reported IDs. An empty list means
the host supplied none. A discrepancy, including a possible alias, stops the
task until resolved. Use `--cost-usd` for reported charges or
`--estimated-cost-usd` for estimates. Missing counts and cost stay unknown.
These observations describe effort. They do not establish a passing check.

## Send a read-only packet across providers

Use the [packet guidance](../skills/nicodeen/references/providers.md#packet-and-execution)
to prepare only material authorised for the named provider. Set `REVIEW_MODEL`
to its exact model ID. With user and host permission, run a single request.

```bash
python3 "$plugin_root/scripts/zagrosi_skills.py" route-model --role whole-review --provider gemini --model "$REVIEW_MODEL" --allow-provider gemini --input packet.md --output change-review.json
```

Omitting `--input` previews the route. A policy may pair a tier or role with
a `provider` and `model`. Sending requires a matching `--allow-provider` on
the command itself. The [provider setup](../skills/nicodeen/references/providers.md)
covers built-in transports and explicit adapters. Review packets retain the
usual report format and include the route. For `lookup` or `research`, put
the question and evidence in the packet. The result has an `answer` and can
contribute to [build measurements](build-measurements.md) via `--usage` only.
No packet recipient receives permission to edit the project.
