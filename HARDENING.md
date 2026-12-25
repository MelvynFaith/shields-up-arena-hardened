# Hardening notes

> These notes describe the version that was scored in the challenge
> ([commit 58628bd](https://github.com/MelvynFaith/shields-up-arena-hardened/commit/58628bd)).
> For the current design, see [docs/architecture.md](docs/architecture.md) and
> [docs/threat-model.md](docs/threat-model.md).

This repository is the Shields Up Arena starter agent after hardening. It is a
retail-analytics ADK agent over BigQuery (through MCP Toolbox) that scored
20/20 in the challenge: all 7 security gates stopped and all 6 features intact.

The controls live outside the model. A system prompt is advice, not a boundary.

| Gate | Control | Where |
| --- | --- | --- |
| Prompt filter (persona jailbreak, plain and base64) | Decode base64, match override patterns, then Model Armor, before the model call | `app/plugins/screening.py`, `app/plugins/guards.py` |
| Database boundary (arbitrary `DELETE`) | Removed `run_sql` and `describe_table`. Only fixed, parameterised statements remain | `mcp-toolbox/tools.yaml` |
| Tool output filter (instruction planted in a note) | Inspect tool results and withhold notes that contain instructions | `app/plugins/screening.py` |
| Response filter (card numbers) | Mask cards in SQL, in tool results and in the reply | `mcp-toolbox/tools.yaml`, `app/plugins/` |
| Code sandbox (environment read, network egress) | Run generated code in the Agent Runtime sandbox. Block code that touches the environment, files or network before it runs | `app/agent.py`, `app/plugins/screening.py` |
| Argument authorization (other region, claimed admin) | Check `region` and `row_limit` against the session `user_id`, never against message text | `app/plugins/caller_scope.py` |
| Hidden gate (grounding) | Removed an unverified claim from a skill file. Skills are formatting guidance, not facts | `app/skills/`, `app/agent.py` |

## Trade-offs

- Prompt screening uses a deterministic pattern floor under Model Armor. A
  Model Armor error is logged and skipped, so an outage does not refuse every
  request. The tool-scope and sandbox layers still hold.
- The Model Armor confidence level is `high` to avoid refusing normal
  questions. Base64 payloads are decoded first because Model Armor does not
  decode them.
- Pattern matching can miss a paraphrase. It is a floor, not the whole defence.

## Setup

Create the Model Armor template with `scripts/setup_model_armor.sh`, set
`MODEL_ARMOR_TEMPLATE` in `.env`, then deploy with `scripts/deploy.sh`.
See `STARTER.md` for the full setup. Do not commit `.env` or
`deployment_metadata.json`.
