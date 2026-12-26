# Handoff

_Updated 2026-12-25 (per-app-llm-network, in progress)._

> **Shelved: `claude-haiku`.** The plan to move the AI to Claude Haiku 5.5 (branch `claude-haiku`, plan `plans/claude-haiku.md`) is shelved. Leave the branch alone.

## Where things stand

Feature `per-app-llm-network`, branch `claude/per-app-llm-network-8f4f26`, plan `plans/per-app-llm-network.md` (draft, risk high). The `apps` user goes away on homeserver; the deployed stack runs as root from `/srv/stacks/phonetic-chess`; the backend joins its own network `llm-phonetic-chess` and sends its own `LLM_API_KEY`. The server side is a separate session in the `homeserver-pipeline` repo.

Step: grading round 1, three graders (lenses invariants, gates, scope), each writing `plans/per-app-llm-network.review-<lens>.md`. Agent ids: invariants `a0065f9c79197d29a`, gates `a7ae7975aba0dc12d`, scope `aeb41f1de330857ea`.

Asked the user: the three rule changes and two security points in the plan's `## Open questions` (Q1-Q3). No answer yet. Gates and code wait for the freeze; the `docs/project.md` Invariants edit waits for the answer.

At 2026-12-25 the shared LLM did not check keys: a POST of `{}` with no key to `/v1/chat/completions` gave 400, not 401.

## Next step

Cross-check the three graders, merge into `## Review round 1`, then planner decides round 1.
