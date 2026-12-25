# 0001: Enforce security outside the model

Status: accepted, 2026-12-25

## Context

The agent reads text that other people write. A model can be talked into ignoring its instructions, so a rule in the system prompt is only a request.

## Decision

Access rules live in `app/policy/retail.yaml` and are applied by code before each tool call. What the file does not list is denied. Database queries are fixed statements with parameters.

## Alternatives

- **Rules in the system prompt.** Simple, but they fail when the model is hijacked.
- **Rules in Python.** This was the first version. It worked, but a reviewer had to read code to learn who may do what, and nothing in it could be reused.
- **A general policy engine such as OPA.** More powerful, but it adds a service and a language for a small set of rules.

## Consequences

- A new tool does nothing until someone lists it. This is intended.
- The policy cannot express rules that depend on data, such as "an order in this region". Those go in the SQL.
