---
name: how
description: "Use for \"how does X work\", code walkthroughs before changing something, and placement / ownership / layering questions (\"where should this live\", \"which package owns this\", \"is this the right layer\"). Explains subsystem architecture, runtime flow, onboarding mental models. Use why for motivation."
disable-model-invocation: true
---

# How

In Orca, read [the Orca adapter](../../docs/harness/orca.md) once per session before you follow this skill. It maps the Cursor names in pstack skills to Orca.

Explore the codebase to answer "how does X work?" questions.

If the scope is ambiguous, state your interpretation and explore. The user can redirect.

## 1. Explain

Delegate read-only codebase evidence collection to the `explore` role (falling back to `generalPurpose` when `explore` is absent) with `--worktree current` and read-only instructions. When the question spans multiple services or cross-cutting boundaries, fan out parallel `explore` slices and synthesize in the calling thread per `docs/harness/enhancements.md`. Give each explorer the user's question and this brief (keeping final synthesis and judgment in the calling thread):

> You are writing an architectural explanation for a senior engineer. Explore the codebase and write an explanation that a senior engineer unfamiliar with this area could read and walk away with a solid mental model. They should understand the architecture well enough to start working in it confidently. You have read-only access to the codebase.

## 2. Present

Present the subagent's output. Light edits for clarity or context from the conversation are fine. Do not substantially rewrite it.
