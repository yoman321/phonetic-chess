# Handoff

_Updated 2026-12-25 (llm-tailscale, in progress)._

> **Shelved: `claude-haiku`.** Leave the branch alone.

## Where things stand

Feature `llm-tailscale`, branch `llm-tailscale`, plan `plans/llm-tailscale.md`. The user's words: "now that homeserver can be accessed using a tailscale tunnel, change the groq llm to use the local homeserver llm". Only the LLM calls move from Groq to homeserver's Qwen over Tailscale; everything else stays on AWS.

User decisions (2026-12-25): the user joins the EC2 box to the tailnet; the admin runs `tailscale serve` on homeserver plus an ACL that lets only the EC2 node in; no API key (placeholder); drop Groq fully (AI falls back to `rank_moves` when the LLM is down).

Step: plan being written by the `planner` agent. Risk: high (invariants, keys, many files).

Verify on homeserver runs in Docker: see `git show cb1f634:docs/project.md`, Verify.

## Next step

Finish the plan, grade it (three lenses), decide, ask the user once about the invariant rewording, then gates and build.
