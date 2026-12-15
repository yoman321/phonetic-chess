---
name: triage
description: Use first on any request for work in this repo, and always when one message asks for more than one thing. Splits the request into tasks, picks the workflow skill for each (feature, investigate, project-status), and decides what runs here, what runs in parallel, and what runs one after another.
---

# Triage: one request, the right workflow for each task

Read `AGENTS.md` and `docs/project.md` first. They win over this file.

## 1. List the tasks

Write each task the user asked for as one line. Two asks about the same change are one task.

## 2. Pick a skill for each

| The task is... | Skill |
|---|---|
| New or changed behavior in the code, schema or config, and the docs that go with it | `feature` |
| "Why does X happen?", "Is X broken?", "How does X work?" | `investigate` (read only) |
| "What is left?", "Where do things stand?", "What next?" | `project-status` (read only) |
| A question about tools or ideas, not this code | No skill. Answer it. |

## 3. Find what each task touches

Grep and read until you know the files each task will edit. Two tasks that edit the same file depend on each other.

## 4. Decide where each runs

- **One task:** run its skill here.
- **Several read-only tasks** (`investigate`, `project-status`): one subagent each, all at once. Give each the question and the file paths to read, not your reasoning. Check each report before you use it.
- **Several `feature` tasks, no shared files:** each one gets its own session in its own worktree, and ends in its own branch and pull request. In the Claude app, start a session per task. Elsewhere, use the Agent tool with `isolation: "worktree"`. Each brief says: the task, "follow `.claude/skills/feature/SKILL.md`", the files it owns, the files it must not touch.
  Why a session, not a plain subagent: a feature needs fresh graders (`AGENTS.md`). A full session can launch them.
- **`feature` tasks that share files:** one after another, here. If they are really one change, make them one plan.

## 5. Say the split before starting

A few lines to the user: each task, its skill, where it runs. Then start. Do not wait for an answer unless a task hits "Stop and ask".

## 6. When parallel work comes back

Read each result or diff yourself before you call it done. Branches stay apart. Merge only if the user says so.
