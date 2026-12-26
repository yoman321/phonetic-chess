# Handoff

_Updated 2026-12-25 (llm-tailscale, in progress)._

> **Shelved: `claude-haiku`.** Leave the branch alone.

## Where things stand

Feature `llm-tailscale`, branch `llm-tailscale`, plan `plans/llm-tailscale.md`. The user's words: "now that homeserver can be accessed using a tailscale tunnel, change the groq llm to use the local homeserver llm". Only the LLM calls move from Groq to homeserver's Qwen over Tailscale; everything else stays on AWS.

User decisions (2026-12-25): the user joins the EC2 box to the tailnet; the admin runs `tailscale serve` on homeserver plus an ACL that lets only the EC2 node in; no API key (placeholder); drop Groq fully (AI falls back to `rank_moves` when the LLM is down).

Step: plan drafted (`58cd4cb`). Grading round 1, three lenses: invariants `a10c0b7cbb216c522`, gates `a8a01677143c639e4`, scope `a6096e1a024a29dfb`. Risk: high.

Pre-build probe (2026-12-25): one real AI move from a dev container to `http://10.0.2.2:8080/v1` took 1.6 s, legal, with a chat line (today's `llm.py` with the client swapped and `reasoning_format` stripped).

Verify on homeserver runs in Docker: see `git show cb1f634:docs/project.md`, Verify.

## Next step

Finish the plan, grade it (three lenses), decide, ask the user once about the invariant rewording, then gates and build.
