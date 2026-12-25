# Contributing

This guide covers branches, commits, pull requests and the checks each change must pass.

## Setup

```bash
uv sync --extra lint
uv run python scripts/check_contract.py
```

No Google Cloud account is needed for the checks below.

## Branches

Branch from an up-to-date `main` and keep each branch to one change.

| Branch | Purpose |
| --- | --- |
| `feat/<short-description>` | New behaviour |
| `fix/<short-description>` | Bug or security fix |
| `docs/<short-description>` | Documentation only |
| `refactor/`, `test/`, `ci/`, `chore/` | As the commit type |

## Commits and PR titles

Use [Conventional Commits](https://www.conventionalcommits.org/) for commits **and** PR titles:

```
<type>(<optional scope>): <imperative summary, lowercase, no trailing period>
```

| Type | Use for |
| --- | --- |
| `feat` | New behaviour |
| `fix` | Bug or security fix |
| `docs` | Documentation only |
| `test` | Adding or fixing tests |
| `refactor` | Code change that keeps behaviour |
| `ci` | Workflows and automation |
| `perf`, `build`, `revert` | Performance, build system, reverted commit |
| `chore` | Tooling, dependencies, maintenance |

Scopes: `tools`, `auth`, `a2a`, `deploy`, `guards`, `sandbox`, `notes`, `screening`, `policy`,
`evals`, `audit`, `dev`.

Mark a breaking change with `!` and explain it under `BREAKING CHANGE:` in the body.

```
feat(auth)!: derive caller identity from verified credentials
fix(guards): mask cards across streamed chunks
```

## Pull requests

- Fill in the template. Name the negative cases you tested for any security change.
- Update `CHANGELOG.md` under `Unreleased` when behaviour changes.
- Merge a single PR with **Squash and merge**. Its title becomes the commit on `main`.
- Merge a stack of dependent PRs in order with **Create a merge commit**. Squashing one PR of a
  stack makes the next one conflict.

## Checks

CI runs these on every pull request (the benchmark as part of the tests), and checks the PR title.

| Check | Command |
| --- | --- |
| Lint | `uv run ruff check .` |
| Format | `uv run ruff format --check .` |
| Types | `uv run ty check` |
| Tests | `uv run pytest` |
| Benchmark | `uv run python -m evals` |
| Runtime contract | `uv run python scripts/check_contract.py` |

A known gap is written as a strict `xfail` test, so fixing it fails the suite until the marker is
removed.

## Releases

Versions follow [SemVer](https://semver.org/). To release, move the `Unreleased` entries in
`CHANGELOG.md` under the new version and tag the commit `vX.Y.Z`.
