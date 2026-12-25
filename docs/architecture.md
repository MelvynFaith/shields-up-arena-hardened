# Architecture

One request, from the caller to the data and back. Every control is ordinary code outside the model.

```mermaid
flowchart TD
    caller[User or another agent] -->|ID token| auth
    subgraph server [Agent server]
        auth[1. Verify caller<br>app/auth] --> screen[2. Screen prompt<br>app/plugins/screening.py]
        screen --> model[Gemini]
        model -->|tool call| policy[3. Check policy<br>app/policy]
        policy -->|risky after untrusted text| approve[4. Ask the caller to approve]
        approve --> policy
        result[5. Screen result<br>cards, injected text] --> model
        model -->|Python| code[6. Check code]
        model -->|reply| mask[7. Mask cards]
    end
    policy -->|cleaned arguments| toolbox[MCP Toolbox<br>fixed SQL]
    toolbox --> bq[(BigQuery)]
    toolbox --> result
    code --> sandbox[Agent Runtime sandbox]
    sandbox --> model
    mask --> caller
```

| Step | What it decides | Depends on recognising an attack? |
| --- | --- | --- |
| 1. Verify caller | Who is asking. `user_id` must match the token. | No |
| 2. Screen prompt | Whether the text looks like an override attempt. | Yes |
| 3. Check policy | Whether this role may make this call with these arguments. | No |
| 4. Approval | Whether the caller wants an action, once the session holds other people's text. | No |
| 5. Screen result | What to withhold or mask before the model reads it. | Partly |
| 6. Check code | Whether the code stays within charts and arithmetic. The sandbox is the boundary. | Partly |
| 7. Mask reply | Whether a card number is leaving. | No |

The steps marked "No" are the ones to rely on. The others lower the number of attacks that reach them.

Every decision in steps 2 to 7 writes one line to the [audit log](#audit-log).

## Main parts

| Path | Purpose |
| --- | --- |
| `app/auth/` | Verifies tokens, limits the routes that are served, and maps users to roles |
| `app/policy/` | Policy engine and `retail.yaml`. No ADK imports, nothing specific to retail |
| `app/plugins/` | ADK plugins that apply the policy, the screening and the masking |
| `app/audit.py` | Audit log |
| `mcp-toolbox/tools.yaml` | The only SQL that can run |
| `local_dev/` | The same SQL on DuckDB, for trying the agent without Google Cloud |
| `evals/` | Benchmark |

## Use the policy in another ADK app

`ToolPolicyPlugin` needs a policy file and a function that returns a caller's role:

```python
from app.plugins.tool_policy import ToolPolicyPlugin
from app.policy import Policy

policy = Policy.load("my_policy.yaml")
app = App(name="app", root_agent=agent, plugins=[ToolPolicyPlugin(policy, role_for)])
```

```yaml
version: 1
roles:
  support: { countries: [ID, SG] }
tools:
  find_order:
    roles: [support]
    returns: untrusted        # results hold text written by other people
    after_untrusted: allow    # still available after reading such text
    max_calls_per_hour: 100   # for each caller
    args:
      country: { normalize: upper, one_of_role: countries }
      limit: { type: integer, default: 10, max: 50 }
  refund_order:
    roles: [support]
    returns: trusted
    after_untrusted: approve  # the default
    args:
      order_id: { pattern: "ORD-[0-9]{6}" }
```

Tools, roles and arguments that the file does not list are denied. The caller's identity must already be verified: the plugin trusts the session's `user_id`.

## Audit log

Each event is one JSON line on standard output:

```json
{"time": "2026-12-25T06:36:14.999+00:00", "severity": "WARNING", "event": "tool_call", "outcome": "approval_requested", "rule": "untrusted.approve", "tool": "log_support_note", "role": "analyst_emea", "caller": "235bc3720924d50b", "session_id": "s1", "invocation_id": "e-ed3c"}
```

| `event` | `outcome` |
| --- | --- |
| `tool_call` | `allowed`, `denied`, `approval_requested`, `approved`, `declined` |
| `prompt` | `refused` |
| `tool_result` | `masked`, `withheld` |
| `code` | `blocked` |
| `reply` | `masked` |

`caller` is a keyed pseudonym, not the user id. Message text, arguments and results are never logged. Worth an alert: many `denied` events from one `caller`, or any `tool.unlisted` or `limit.per_hour` rule.
