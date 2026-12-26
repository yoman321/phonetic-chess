---
name: triage
description: Use first on any request for work in this repo, and always when one message asks for more than one thing. Splits the request into tasks, picks the workflow skill for each (feature, investigate, project-status, research, project-setup), and hands each one off to its own session or subagent. The main chat only brainstorms, splits and reads results back; it never builds.
---

# Triage: one request, the right workflow for each task

Read `AGENTS.md` and `docs/project.md` first. They win over this file.

**The main chat is for thinking.** It runs at the user's own effort (`xhigh` or `max`, set with `/effort`). It brainstorms with the user, splits requests, reads results back and answers questions about tools. It never edits code, writes a plan, grades or reviews: every task goes to its own session or subagent, at the effort set below. Set effort on every session and every `general-purpose` agent: one with none runs at the main chat's effort, which costs the most. Named agents (`planner`, `plan-grader`, `build-reviewer`, `verifier`) take theirs from their own file. A session's effort can be at most the main chat's.

## 0. Bring the main folder up to date

The main folder (the first line of `git worktree list`) is what the user's dev server runs. A merge on GitHub does not reach it by itself. Once per session, before step 1:

1. `git fetch origin`.
2. In the main folder, check three things:
   - No changes to tracked files (`git status --porcelain --untracked-files=no` prints nothing).
   - Its branch is already in `origin/main` (`git merge-base --is-ancestor HEAD origin/main` exits 0). A squash-merged branch fails this: leave it.
   - It is not already level with `origin/main` (`git rev-parse HEAD` and `git rev-parse origin/main` differ, or it is not on `main`).
3. All three hold: `git switch main`, then `git merge --ff-only origin/main`. Anything else: change nothing, and say in one line why.
4. Tell the user what moved, in one line. If their dev server is running, say it still runs the old code until they restart it. If migration files changed, say the migrate command in `docs/project.md` is needed. Never stop their processes, run migrations, or delete a branch yourself.

## 1. List the tasks

Write each task the user asked for as one line. Two asks about the same change are one task.

## 2. Pick a skill for each

| The task is... | Skill |
|---|---|
| New or changed behavior in the code, schema or config, and the docs that go with it | `feature` |
| "Why does X happen?", "Is X broken?", "How does X work?" | `investigate` (read only) |
| "What is left?", "Where do things stand?", "What next?" | `project-status` (read only) |
| "Find ideas for X", "What are others doing about Y?" | `research` (read only) |
| "Set up this repo", a repo with no `docs/project.md` | `project-setup` |
| A question about tools, not this code | No skill. Answer it. |

## 3. Find what each task touches

Grep and read until you know the files each task will edit. Two tasks that edit the same file depend on each other.

## 4. Hand each task off

| Task | Where | Effort |
|---|---|---|
| `feature`, any size | its own session, own worktree | `high` |
| `project-setup` | its own session, in the main folder | `high` |
| `investigate` | a subagent | `high` |
| `project-status`, `research` | a subagent | `medium` |
| A question about tools, brainstorming | here | the user's |

- **Sessions.** In the Claude app, start one session per task with `start_session`: `initiation: "user_asked"` (the user asked for the work), a `title`, `context: "fresh"`, `effort` from the table, `use_worktree: true` for a feature, `background` (the goal, decisions so far and constraints, 80 characters or more) and the brief as `prompt`. The brief: the user's words in quotes, "use the `feature` skill" (or the task's skill), the files it owns, the files it must not touch, and the other tasks running next to it. A session can ask the user its Stop-and-ask questions itself, and launches its own graders and reviewers.
- **No sessions** (a terminal, a cloud run): use the Agent tool, `subagent_type: "general-purpose"`, `isolation: "worktree"` for a feature, and the `effort` from the table. Same brief, plus: "If you hit Stop and ask, finish everything the question does not block, then reply with the question and where you stopped; do not guess." Pass its question to the user, then send their answer back to the same agent (SendMessage), so it keeps its context.
- **Subagents** for read-only tasks: give each the question and the file paths to read, not your reasoning. Check each report before you use it.
- **Order.** Tasks with no shared files start at the same time. `feature` tasks that share files start one after another: the second when the first one's pull request is open. If they are really one change, make them one task.

## 5. Say the split before starting

A few lines to the user: each task, its skill, where it runs, at what effort. Then start. Do not wait for an answer unless a task hits "Stop and ask".

## 6. When parallel work comes back

Read each result or diff yourself before you call it done: a report is a claim, not proof. Give the user each task's three things (what changed, what was checked, what is still open) and its pull request link, and whether auto-merge is on for it. Branches stay apart. A pull request merges only through `feature` step 10's auto-merge, or when the user says so.
