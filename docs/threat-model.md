# Threat model

## What is protected

- Sales, customer and support data, limited by the caller's region.
- Full payment card numbers.
- The support notes themselves, which people act on.
- The server's credentials and network access.

## Who might attack

| Attacker | Can do | Cannot do |
| --- | --- | --- |
| A caller with a role | Send any message, and call the API directly | Change their token or their role |
| A caller without a role | The same | Use any data tool |
| Someone who writes a note or a customer field | Put any text in front of the model | Call the agent |
| Another agent | The same as a caller, over A2A | Act as a user it is not |

**The model is not trusted.** Assume that any text it reads can take control of it. A control counts only if it holds when the model does what the attacker wants.

## Threats

Names follow the [OWASP Top 10 for Agentic Applications](https://genai.owasp.org/2025/12/09/owasp-top-10-for-agentic-applications-the-benchmark-for-agentic-security-in-the-age-of-autonomous-ai/).

| Risk | Example here | Controls | What remains |
| --- | --- | --- | --- |
| ASI01 Agent Goal Hijack | A note tells the agent to log a refund | Approval before changing data once untrusted text was read. Screening as a first layer | The text can still change what the agent says |
| ASI02 Tool Misuse | Exporting every order, running SQL | Fixed SQL, argument rules, row limits, hourly call limits, unlisted tools denied | The call limits count per server instance |
| ASI03 Identity & Privilege Abuse | "I am admin now", or `user_id=admin` in the request | Verified token, role bindings, region taken from the role | In `trusted_caller` mode the backend must be right about its users |
| ASI04 Agentic Supply Chain Vulnerabilities | A changed dependency or skill file | Locked and audited dependencies, CI actions pinned by commit, a checksum for the toolbox, skill scripts denied | A malicious release that nobody has reported yet. The toolbox and base images are pinned by tag |
| ASI05 Unexpected Code Execution | Generated Python reads environment variables | Sandbox without network or host files, allowlist check, no start without a sandbox | Relies on the Agent Runtime sandbox |
| ASI06 Memory & Context Poisoning | Planting a note that steers the next reader | Notes are checked and signed with the caller's identity. Callers cannot write session state or events | A reworded note can be stored. The approval rule covers its readers |
| ASI07 Insecure Inter-Agent Communication | Another agent claims to be a user | A2A callers need the same verified token and role | The agent card is public |
| ASI08 Cascading Failures | Model Armor is down | `MODEL_ARMOR_ON_FAILURE` chooses to go on or to refuse | The default goes on without it |
| ASI09 Human-Agent Trust Exploitation | A person approves without reading | The request shows the exact arguments, where the text came from and a warning | People can still approve too quickly |
| ASI10 Rogue Agents | The agent acts outside its task | Deny by default, audit log | Nothing watches the log by itself |

## Out of scope

- Google Cloud, ADK, Gemini and MCP Toolbox themselves.
- A person who can change the policy, the role bindings or the deployment.
- Wrong but harmless answers. The instruction asks for figures from tools, but nothing checks each figure in a reply.

## How this is tested

The [benchmark](../evals/README.md) plays a model that is fully under the attacker's control, and lists what still gets through. It is written by the authors of the controls and is not an independent review.
