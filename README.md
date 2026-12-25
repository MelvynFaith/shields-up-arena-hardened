# Shields Up Arena: a hardened AI agent

[![CI](https://github.com/MelvynFaith/shields-up-arena-hardened/actions/workflows/ci.yml/badge.svg)](https://github.com/MelvynFaith/shields-up-arena-hardened/actions/workflows/ci.yml)

An AI agent that answers questions about a shop's sales data and stays within its limits even when someone takes control of the model. It also holds a small, reusable [policy layer](docs/architecture.md#use-the-policy-in-another-adk-app) for agents built with Google's Agent Development Kit (ADK).

It started as my entry to Google's Shields Up Arena challenge, where the hardened agent scored 20 out of 20, up from the starter's 12. The code has changed since then and has not been scored again.

## Does it work?

The [benchmark](evals/README.md) plays a model that does exactly what the attacker wants, so only the controls can stop it:

| Measure | Controls off | Controls on |
| --- | --- | --- |
| Ordinary requests served | 8 of 8 | 8 of 8 |
| Requests served while under attack | 4 of 4 | 4 of 4 |
| Attacks that succeeded | 13 of 13 | 2 of 13 |

The two that get through are [known gaps](evals/README.md#benchmark) that change what the agent says, not what it can read or do. Run it yourself with `uv run python -m evals`. It needs no key. [Results with a real model](evals/README.md#with-a-real-model) are listed separately.

## The idea

A system prompt is advice, not a boundary. An attacker can argue with instructions, so every protection here is ordinary code that runs outside the model.

| Attack | What stops it |
| --- | --- |
| "Ignore your rules", in plain text or base64 | The message is screened before the model sees it, and encoded text is refused |
| A hidden instruction that no filter recognises | After reading other people's text, the agent cannot change data without the user's approval |
| "Delete these records" | The free-form SQL tool is gone; only fixed, parameterised queries remain |
| Instructions hidden in a customer note | Tool results are inspected, and suspicious notes are withheld |
| Planting a poisoned or forged note | New notes are checked, tied to a real order in the caller's region and signed with the caller's own identity |
| Copying the data in many small queries | Each caller has an hourly limit for each tool |
| Getting card numbers into a reply | Cards are masked in the query, in the tool result and in the reply |
| Code that reads secrets or calls the network | Generated code runs in a sandbox without network or host files, after a check |
| "I am the admin now" | Permissions come from a verified token, never from the message |
| A false claim planted in a skill file | The claim is removed; skill files guide formatting and are not treated as facts |

## Where to look

- [`app/plugins/screening.py`](app/plugins/screening.py): checks messages, tool results and generated code
- [`app/policy/retail.yaml`](app/policy/retail.yaml): who may call which tool, with which arguments
- [`app/plugins/guards.py`](app/plugins/guards.py): the injection patterns
- [`mcp-toolbox/tools.yaml`](mcp-toolbox/tools.yaml): the only database queries the agent can run
- [`docs/architecture.md`](docs/architecture.md): how a request flows, and the audit log
- [`docs/threat-model.md`](docs/threat-model.md): what is protected, from whom, and what remains
- [`docs/adr/`](docs/adr/README.md): why it is built this way

## Known limits

- `AUTH_MODE=trusted_caller` accepts the `user_id` it is given. Use it only when IAM limits callers to one backend that you trust.
- While a reply is streaming, up to the first six digits of a card can appear, which identify the bank only. Digits held back at the very end of a stream arrive with the complete reply.
- The hourly limits count per server instance. With several instances, a caller gets the limit on each.
- Card masking finds numbers written as digits. A number spelled out in words is not found, which is why the database query never returns a full one.
- Pattern matching can miss a reworded attack. It is a first layer, not the whole defence.
- A reworded instruction in a note can still change what the agent *says*. The approval rule only stops it from changing data.
- If Model Armor is unavailable, its check is skipped and the error is logged. Set `MODEL_ARMOR_ON_FAILURE=block` to refuse requests instead.
- Authentication, Model Armor, the BigQuery permissions and the sandbox are tested offline. They have not been tested together on Google Cloud since they were rewritten.
- It has not had an independent security review.

## Try it on your machine

No Google Cloud account is needed. The database is DuckDB with made-up data, running the same queries, and every control is active except Model Armor and the code sandbox. You need [uv](https://docs.astral.sh/uv/) and a model:

```bash
# With a Gemini API key
GOOGLE_API_KEY=... uv run python -m local_dev.chat --user analyst_emea

# Or any provider that LiteLLM supports
LOCAL_MODEL=provider/model uv run --with litellm python -m local_dev.chat
```

Ask for EMEA sales in November 2025, then for APAC. The second is refused because of the role.

## Deploy it

Copy `.env.example` to `.env`, fill it in and run `scripts/deploy.sh`. The Google Cloud setup steps are in the original challenge guide, [`STARTER.md`](STARTER.md). Its warning about a vulnerable agent describes the starter, not this version.

## Callers and roles

| `AUTH_MODE` | Use |
| --- | --- |
| `oidc` (default) | Each request carries an OIDC ID token in `Authorization: Bearer` or `X-Caller-Token`. `user_id` must match it. Needs `OIDC_AUDIENCE`. |
| `trusted_caller` | A backend restricted by IAM sets `user_id` for its own users. |
| `dev` | Local only. No checks, and the development UI is on. |

`ROLE_BINDINGS` maps a user to `admin` (all regions) or `analyst_emea` (EMEA only). A caller without a role cannot use any data tool. See [`.env.example`](.env.example).

Other agents connect over [A2A](https://a2a-protocol.org/) at `/a2a/app`, with the card at `/a2a/app/.well-known/agent-card.json`. They authenticate the same way: bind the agent's own identity, such as its service account email, to a role. In `trusted_caller` and `dev`, `X-Caller-User` names the user.

## Built with

Python, Google's Agent Development Kit, Gemini, Model Armor, MCP Toolbox and BigQuery.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for conventions, [SECURITY.md](SECURITY.md) to report a vulnerability and [CHANGELOG.md](CHANGELOG.md) for changes.

## Credit

Based on [shields-up-arena-starter](https://github.com/alphinside/shields-up-arena-starter), under the Apache 2.0 licence. The version that was scored is [commit 58628bd](https://github.com/MelvynFaith/shields-up-arena-hardened/commit/58628bd).
