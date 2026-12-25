# Security policy

This project is about agent security, so reports of bypasses are welcome.

## Supported versions

Only the current `main` is supported.

## Reporting a vulnerability

Do not open a public issue for a vulnerability. Go to the repository's **Security** tab and choose
**Report a vulnerability**. Include:

- The commit and the affected control.
- The exact input, the caller role and what happened.
- What an attacker gains.

If the button is missing, open an issue that only asks for a private contact. Leave out the details.

## Scope

In scope:

- Reading or writing data outside the caller's role.
- Acting as another user.
- Making the agent take an action because of text in a tool result.
- Running code outside the sandbox, or reaching secrets or the network from it.
- Getting a full payment card number out of the agent.

Out of scope:

- A reworded prompt that passes the text filter but gains nothing. The filter is a first layer and
  is known to be incomplete. A case that reaches data or an action is in scope.
- Vulnerabilities in Google Cloud, ADK or MCP Toolbox. Report those upstream.
- Denial of service by volume.

Test only against your own deployment. All data in this repository is synthetic.
