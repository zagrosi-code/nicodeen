# Upgrades and ports

**Upgrade a dependency, framework or runtime.** Take the installed version from the lockfile, then read the
official notes for every major version in between. List each breaking change with the lines here that it touches,
or "not used here". One major version or package family at a time, manifest and lockfile in the same change,
written by the package manager. Name new transitive packages and install scripts. Say so when only `--force`,
`--legacy-peer-deps` or an override makes it install.

**Port to another language or framework.** Keep the old version runnable, record what it answers to real inputs,
errors, rounding, order and encoding included, and move one slice at a time. Remove old code once nothing calls it.

Verify the suite on the old version first, then the same commands on the new one, with new deprecation warnings
listed, never silenced. [Differential probes](../../cleanup/references/differential.md) run a command in any
language on both versions, but give both today's installed packages. So for an upgrade, check the base commit out
apart, install its own lockfile there, and run the same inputs through both.
