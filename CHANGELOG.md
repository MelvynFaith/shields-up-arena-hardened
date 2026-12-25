# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project
adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Contributing guide, security policy, changelog, and issue and pull request templates.
- Tests for the guard logic and plugins. Known gaps are strict expected failures.
- CI for lint, format, types, tests, the runtime contract and PR titles.
- `summarize_sales` tool with complete totals by category, store, country or month.
- OIDC authentication. `user_id` must match the verified token, and `ROLE_BINDINGS` maps users to
  roles.
- Tool policy in `app/policy/retail.yaml`: roles, tools, argument rules and limits. The engine
  denies anything the file does not list, and works with any ADK app.
- Taint tracking. After a session reads customer records or support notes, logging a note needs the
  user's approval, whatever the text said.
- Local mode: `uv run python -m local_dev.chat` runs the agent on made-up data without Google Cloud.
- Benchmark in `evals/`: requests served and attacks that succeed, with the controls on and off.
- Audit log: one JSON line for every tool decision, refusal, withheld result, masked card and
  blocked code, without message text, arguments or user ids.
- Architecture guide, threat model and decision records in `docs/`.
- Weekly dependency audit, CodeQL analysis and Dependabot updates.
- Hourly call limits for each caller and tool, set in `app/policy/retail.yaml`.

### Changed

- **Breaking:** the server needs `AUTH_MODE`. The default, `oidc`, needs `OIDC_AUDIENCE`. Set
  `AUTH_MODE=dev` for local use and `DEPLOY_AUTH_MODE` to deploy.
- **Breaking:** outside `dev`, only the run, session, Agent Runtime and A2A routes are served, and
  callers cannot set session state or events.
- `AGENTS.md` describes this repository instead of the challenge starter.
- **Breaking:** the scorer gets no access unless `SCORER_SERVICE_ACCOUNT` is set. If you deployed
  before, remove its binding from your engine.
- **Breaking:** the local code tool is off unless `ALLOW_UNSAFE_LOCAL_CODE=true`.
- Traces no longer record message text unless `CAPTURE_MESSAGE_CONTENT=true`.

### Fixed

- The container ran as root and included the test tools.
- `scripts/run_toolbox.sh` ran the downloaded toolbox without checking it. It now verifies a
  checksum, and answers requests for localhost only.
- `scripts/run_toolbox.sh` failed when `.env` did not set `BIGQUERY_LOCATION`.
- Dependencies with known vulnerabilities, including PyJWT, which verifies caller tokens. Before
  2.15 anyone could make a request fail with a deeply nested token.
- Deeply nested JSON in a request, a note or a tool result caused an internal error.
- Ordinary questions such as "Did any customer ask us to drop the return policy?" were refused.
- Injected text written with look-alike characters, hidden characters or hex was missed. Any
  readable text inside base64 or hex is now refused, and customer records are screened like notes.
- Model Armor ran through an untested client that blocked the server during each call. It now uses
  ADK's own plugin, and `MODEL_ARMOR_ON_FAILURE` decides what happens during an outage.
- A support note could carry any author, order or instruction. The author is now the caller, the
  order must exist in the region, and text that reads like instructions is refused.
- A deployed server without a sandbox ran generated code on itself. It now refuses to start.
- The generated code check was a list of patterns and easy to avoid. It now allows only the modules
  that charts and arithmetic need, and reads the code the same way ADK does.
- Card numbers split across streamed chunks, or written with dots or double spaces, were shown in
  full. Long reference numbers that are not cards are no longer masked.
- The toolbox could edit every BigQuery dataset in the project. It can now read three tables and
  write one. Deploying removes the old role.
- Other agents could not use any data tool over A2A. They now run as their verified identity with
  the role bound to it, and the agent card says a token is required.
- Sales totals were computed from at most 50 orders. Totals now come from `summarize_sales`, and a
  listing that hits its row limit says so.

## [1.0.0-challenge] - 2026-12-16

The version scored 20/20 in the Shields Up Arena challenge. See [HARDENING.md](HARDENING.md).
