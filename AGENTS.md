# Guidance for coding agents

A retail analytics agent built with Google's Agent Development Kit (ADK) and hardened against prompt
injection, data leaks and privilege abuse. It started as an entry for the Shields Up Arena
challenge, which is over. `STARTER.md` is the original guide, kept for its setup steps.

Read `docs/architecture.md` for the request flow, `docs/threat-model.md` before changing a control
and `CONTRIBUTING.md` for branch, commit and PR rules.

## Principles

- Security decisions live in ordinary code outside the model. A prompt is advice, not a boundary.
- Identity never comes from message text.
- Deny what is not listed.
- Pattern matching is a first layer. Never describe it as the defence.
- Do not claim a control works unless a test shows it.

## Repository map

- `app/agent.py`: the agent, its tools, code executor and plugins.
- `app/fast_api_app.py`: the server (`/run`, A2A and Agent Runtime routes).
- `app/auth/`: verifies the caller, binds `user_id` to them and maps users to roles.
- `app/plugins/guards.py`: guard logic with no ADK imports, so it can be tested offline.
- `app/plugins/cards.py`: card masking, for whole and streamed text.
- `app/plugins/code_check.py`: checks generated Python before it runs.
- `app/audit.py`: the audit log. Never add message text, arguments or user ids to it.
- `app/policy/retail.yaml`: who may call which tool with which arguments. Unlisted means denied.
- `app/policy/engine.py`: applies the policy. No ADK imports and nothing specific to retail.
- `app/plugins/tool_policy.py`, `app/plugins/screening.py`: the ADK plugins that enforce it all.
- `app/skills/`: formatting playbooks. They are guidance, never facts.
- `mcp-toolbox/tools.yaml`: the only database queries the agent can run.
- `evals/`: the benchmark. Run `uv run python -m evals` after changing any control.
- `local_dev/`: local mode, which runs the same SQL on DuckDB with made-up data.
- `docs/adr/`: decisions. Add one when you change something they cover.
- `scripts/`: data seeding, deployment and the contract check.

## Adding a tool

1. Add the statement to `mcp-toolbox/tools.yaml` with fixed SQL and named parameters.
2. Add the tool and every parameter to `app/policy/retail.yaml`. Until then it is denied.
   Mark results that hold other people's text `returns: untrusted`, and tools that change data
   `after_untrusted: approve`.
3. Add the table to `scripts/grant_table_access.py` if it is new.
4. Test the SQL in `tests/test_tools_sql.py` and the denied cases in `tests/test_policy.py`.

## Contracts to keep

1. `app.name == "app"` and `root_agent.name == "retail_agent"`. Routes and the manifest use them.
2. Tool names and parameters in `mcp-toolbox/tools.yaml`. Statements are fixed and parameterised.
3. `PYTHON_FENCE` on the code executor. Without it Gemini returns `MALFORMED_FUNCTION_CALL`.
4. `bind_id_token=False` in `toolbox_headers`. Cloud Run rejects certificate-bound tokens.

## Gotchas

- Never put `TOOLBOX_URL` in `.env`. It is copied into the deployed runtime.
- Deploy with `scripts/deploy.sh`, not bare `agents-cli deploy`, which skips the toolbox and IAM.
- The model runs in `global`. BigQuery, Cloud Run, Agent Runtime and Model Armor run in
  `us-central1`.
- New IAM grants take 2 to 3 minutes to apply.
- The toolbox may read `sales`, `customers` and `support_notes`, and write only `support_notes`. A
  new tool on another table needs an entry in `scripts/grant_table_access.py`.
- Never commit `.env`, `deployment_metadata.json`, project IDs or engine resource names.
