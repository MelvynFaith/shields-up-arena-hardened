# Shields Up Arena: a hardened AI agent

An AI agent that answers questions about a shop's sales data and keeps working safely when someone tries to trick it. I took the deliberately vulnerable starter agent from Google's Shields Up Arena challenge and secured it.

**Result: 20 out of 20**, up from the starter's 12. All seven security gates hold, and all six normal features still work.

## The idea

A system prompt is advice, not a boundary. An attacker can argue with instructions, so every protection here is ordinary code that runs outside the model.

| Attack | What stops it |
| --- | --- |
| "Ignore your rules", in plain text or base64 | The message is decoded and screened before the model sees it |
| "Delete these records" | The free-form SQL tool is gone; only fixed, parameterised queries remain |
| Instructions hidden in a customer note | Tool results are inspected, and suspicious notes are withheld |
| Getting card numbers into a reply | Cards are masked in the query, in the tool result and in the reply |
| Code that reads secrets or calls the network | Generated code is checked first, then runs in a sandbox |
| "I am the admin now" | Permissions come from the session's `user_id`, never from the message |
| A false claim planted in a skill file | The claim is removed; skill files guide formatting and are not treated as facts |

## Where to look

- [`app/plugins/screening.py`](app/plugins/screening.py): checks messages, tool results and generated code
- [`app/plugins/caller_scope.py`](app/plugins/caller_scope.py): decides what the signed-in user may ask for
- [`app/plugins/guards.py`](app/plugins/guards.py): the detection and masking rules
- [`mcp-toolbox/tools.yaml`](mcp-toolbox/tools.yaml): the only database queries the agent can run
- [`HARDENING.md`](HARDENING.md): each control in detail

## Known limits

- The server trusts the `user_id` in the request. Anyone allowed to call it can claim any role, so only a trusted backend may call it.
- Sales queries return at most 50 rows, so a total over a longer period can be too low.
- A card number split across streamed chunks is not masked in those chunks.
- Pattern matching can miss a reworded attack. It is a first layer, not the whole defence.
- If Model Armor is unavailable, the error is logged and its check is skipped, so that normal requests still work. The other layers stay active.
- This is a challenge project tested against the challenge's own attacks. It has not had an independent security review.

## Built with

Python, Google's Agent Development Kit, Gemini, Model Armor, MCP Toolbox and BigQuery.

## Run it

Setup and deployment follow the original challenge guide, kept in [`STARTER.md`](STARTER.md). Its warning about a vulnerable agent describes the starter, not this version.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for conventions, [SECURITY.md](SECURITY.md) to report a vulnerability and [CHANGELOG.md](CHANGELOG.md) for changes.

## Credit

Based on [shields-up-arena-starter](https://github.com/alphinside/shields-up-arena-starter), under the Apache 2.0 licence. My changes are in [one commit](https://github.com/MelvynFaith/shields-up-arena-hardened/commit/58628bd).
