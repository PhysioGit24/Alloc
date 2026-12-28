# Plan: let AI assistants talk to Alloc

Status: draft, waiting for Eshed's OK.

## Goal

Activation and retention. The person connects Alloc to the assistant they already use,
and the assistant brings them back once a month: it puts a block on their calendar for
the monthly session and, when asked, tells them how much they can save this month and
how to split it. Privacy kept: off by default, read-only first, the person decides what
is shared, and no amounts in calendar events (same rule as push notifications).

## What the assistants accept today (checked 2026-12-28)

All four point the same way: a **remote MCP server** (the open standard for tools).

- Claude: custom connectors take a remote MCP URL. It must be HTTPS, on the public
  internet (calls come from Anthropic's cloud), no custom port; OAuth or a fixed header
  token. Claude Desktop and Claude Code can also run a *local* MCP server, nothing online.
- ChatGPT: developer mode / apps take a remote MCP server (streaming HTTP), but only on
  Business and Enterprise/Edu workspaces for now, and in beta.
- Meta Muse: custom connectors to a remote MCP server with a public URL and OAuth,
  reported by third parties; Meta's own docs not confirmed.
- Instinct: some vendors publish MCP steps, others say there is no documented way.
  Unconfirmed.

So one MCP server covers all of them. The catch: Alloc's computer app lives on the home
network and the phone version keeps data on the phone, and every assistant except a
local Claude needs a public HTTPS address.

## Approach (smallest first)

Phase 1, local and read-only (no internet exposure):
`python -m app.mcp` runs an MCP server over stdio against the Alloc database, with a
few read-only tools that reuse existing code: summary by bucket and goal, target vs.
actual (drift), the monthly buy suggestion from `calculator.py`, and `next_session`
(when the monthly session is due, from the person's settings). Plus one MCP *prompt*,
"Set up my monthly Alloc check-in", which tells the assistant to add a repeating block
to the person's calendar with its own calendar access (Alloc never touches the
calendar). Works with Claude Desktop and Claude Code. Tested on demo data.

Phase 2, remote (needs Eshed's yes, it opens a door to the internet):
the same tools over streaming HTTP at `/mcp`, behind OAuth sign-in, reached through a
tunnel (Cloudflare Tunnel or Claude's MCP tunnels), so ChatGPT and Muse can use it too.

Phase 3, later: write tools (record a balance, log a decision), each confirmed by the
person, and a way for the phone version (data only on the phone) to take part.

## Privacy rules for every phase

- Off until the person turns it on in Settings; one switch to turn it off.
- Tools only return what the question needs; no names or account numbers by default.
- Every assistant call goes in the audit log (without amounts).
- PRIVACY.md and README say plainly that answers go to the assistant's company.

## Files to touch (phase 1)

- `app/mcp.py` (new): the server and its tools, calling `portfolio`, `calculator`, `history`.
- `requirements.in` / `requirements.txt`: add the official `mcp` Python package, pinned.
- `app/db.py`: setting `ai_assistants_enabled` (default off).
- `app/templates/settings.html`: the on/off switch and how to connect.
- `tests/test_mcp.py` (new), `README.md`, `PRIVACY.md`, `STATUS.md`.

## Steps (phase 1)

- [ ] 1. Add the `mcp` package and `app/mcp.py` with `next_session` and the summary
      tool; test they match what the dashboard shows on a demo DB.
- [ ] 2. Add the drift and buy-suggestion tools and the check-in prompt; one test each.
- [ ] 3. Settings switch, off by default; server refuses to answer while off; test.
- [ ] 4. Audit each call without amounts; test.
- [ ] 5. Docs: how to add it to Claude Desktop / Claude Code, privacy note.
- [ ] 6. Try it for real: Claude Code with the server, on demo data, ask "set up my
      monthly check-in" and "how much can I save this month and where should it go"; Playwright check of the Settings switch on the preview.

## Sources

- https://claude.com/docs/connectors/custom/remote-mcp
- https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors
- https://help.openai.com/en/articles/12584461-developer-mode-apps-and-full-mcp-connectors-in-chatgpt
- https://anythingmcp.com/guides/clients/muse
- https://crosswalk.to/agents/instinct/personal-agent-protocol
