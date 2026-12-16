# Check the changed packages

A passing test can miss a boundary. Mutation testing changes a small piece of
production code in a copy, then checks whether the tests notice.

## Before implementation

Normal plan and implementation preflight return `mutation_plan`. It uses paths
from the brief, then the files each section owns. When those paths are missing,
`scope: inventory` means the packages are candidates. Check actual intended
paths, including files you have yet to create, with the installed helper.

```bash
python3 "$plugin_root/scripts/zagrosi_skills.py" mutation-plan \
  --target-dir "$project" --file web/src/fee.ts --file api/price.py
```

This reads local paths and manifests. It runs no test, package manager or
project code. `ready` describes the prerequisites found. A successful inspection
can still show missing tools.

- Python uses the built-in mutator. Supply a test command that exercises the
  changed Python modules.
- TypeScript uses the nearest package and looks up its Vitest installation,
  including workspace dependencies installed at the root. Install the project's
  dependencies first if Vitest is missing. The gate checks the installed Stryker
  core and Vitest runner against each other, Vitest and the running Node version.
- When the pair is missing or incompatible, explain the temporary download
  before starting work. Ask for approval to use npm. Without approval, stop
  there or agree on a project mutation command. Never add tools to the project
  to satisfy this check.

## At Finish

After the [sealed run](../skills/implement/references/sealed-tests.md), supply
a passing baseline command. In this mixed example, the gate uses the Python
command for its built-in mutations and starts Vitest through Stryker separately.

```bash
python3 "$plugin_root/scripts/zagrosi_skills.py" mutation-gate \
  --target-dir "$project" --planning-dir "$plan" -- python3 -m pytest
```

For a TypeScript-only project, supply its test command such as `npm test`.
To preview the TypeScript packages without running tests, add `--estimate`
before `--`. After approval, add `--allow-download` before `--` for a real run.
That permits npm to query versions and install the latest stable compatible
`@stryker-mutator/core` and `@stryker-mutator/vitest-runner` alongside the
installed Vitest version in a disposable directory. npm can retain cached
downloads. The install disables lifecycle scripts and leaves project manifests
and lockfiles unchanged.

Use only trusted code. The copy links installed dependencies and runs tests,
Vitest configuration and plugins with the current user's permissions. Stryker
gets a fresh configuration scoped to the changed ranges in each package.
Projects needing custom Stryker options or a different runner can supply their
own command and `--report` instead. That replaces automatic mutation testing
for the whole run, so check its scope carefully.

## Read the results

Each package and the combined run must meet the sealed threshold at five or
more scored mutants. Smaller samples are marked `unscored`. Check survivors
even when the score passes. A TypeScript file without any scored mutations
appears under `unmutated` and leaves the gate `untested`. This can include
type-only changes. A file where every scored mutant has `NoCoverage` appears
under `uncovered` and blocks the gate even when other files pass. Tool failures and timeouts produce no fresh passing receipt.
Finish rechecks the package scores, Python sample, changed lines and snapshot.

For example, consider a charge above ten units.

```ts
export const fee = (rate: number) => rate > 10 ? rate * 2 : 0
```

A Vitest test expecting `fee(9)` to return 0 and `fee(11)` to return 22
misses the change from `>` to `>=`. Add `expect(fee(10)).toBe(0)` to the
ordinary test. Rerun the gate and check that this mutant now dies. Leave the
sealed tests alone.
