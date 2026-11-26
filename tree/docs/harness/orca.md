# pstack in Orca

pstack skills use Cursor names. In an agent running inside Orca (Claude Code, Codex, Antigravity, Cursor, Grok, or any other), read this file once per session, then map each Cursor name in a skill with the tables below. Also read [engineering enhancements](enhancements.md) once per session: it layers Observed-Red TDD, safety/authorization boundaries, evidence provenance, recipient review, CI handoff, and cross-platform evidence helpers on top without editing upstream skills. `<pstack>` means the folder that holds `skills/` and `docs/`, which is the folder two levels above this file. If a Cursor field has no row, drop it and say so. Never pass a flag or value that the tool or the `orca` CLI rejects.

## The one rule

Work that another agent hands back goes to an Orca worker. Evidence collection follows `explore` when configured; otherwise searching and reading stays with you.

- A subagent that writes code, judges, reviews, verifies, or produces any artifact is an Orca worker, whichever agent you are. Load the bundled **orchestration** skill (`orca skills get orchestration`) once and follow it.
- When `<pstack>/pstack-models.md` (or `<project>/.pstack-models.md`) defines `explore`, delegate read-only evidence collection (source code, logs, traces, commits, PR discussions, chat history) to an `explore` worker (`--worktree current`, spec: "Do not edit, create, or delete files. Return paths and lines, log events, commit or thread IDs, observations, and gaps without delegating recursively."). The calling thread explains the evidence and makes all final judgments. For mixed tasks, collect evidence first and pass it to implementation, review, or browser workers; route additional research back through the coordinator. If the configured `explore` target fails, report the failure explicitly instead of silently falling back.
- When `explore` is absent from the model config, a subagent that only searches or reads (`readonly: true` explorers, lookups, "find where X is defined") stays yours: use your own subagent tool if you have one, otherwise do the search yourself in this turn.
- Use the bundled **orca-cli** skill for worktrees, terminals, and a handoff where nothing comes back.

## Keeping poteto-mode on

`poteto-mode` stays on across turns in the current session. Re-read `<pstack>/skills/poteto-mode/SKILL.md` and `<pstack>/docs/harness/enhancements.md` if the session is compacted, if you are unsure which non-negotiables apply, or at the start of a new session.

## External documentation

Check `delegate-external-docs` in the active model file. When it is `true`, delegate every draft and revision of external human-facing prose (PR descriptions, issues and comments, QA findings, `README` edits, guides, release notes, and repository documentation) to the `prose` role (falling back to `judgment and prose` if `prose` is absent).

- The coordinator keeps operator chat replies, status updates, review of drafted wording, and authorized publication.
- Implementation workers hand off verified facts and evidence to the coordinator and do not write external prose.
- The `prose` worker writes and revises directly without delegating recursively.
- Generated machine output, scratch files, and worker handoffs need no `prose` worker.
- **Git delivery stays with the coordinator.** Even when `delegate-external-docs` is `true`, the coordinator writes the commit subject and body and runs authorized `git commit` and `git push` directly.
- All external prose drafts and revisions follow [Recipient review](enhancements.md#recipient-review). A draft grants no permission to commit, push, or publish.

## Tools

| Cursor | Orca |
| --- | --- |
| `Task` that produces an artifact | `orca orchestration worker-start --spec-file <file> --agent <agent> [--model <id> --effort <level>] --worktree <current or new-child>`. Write the brief to a file first, so quotes need no escaping. |
| `Task` that only searches or reads | `explore` worker when configured, otherwise your own subagent tool or do it yourself. See the one rule. |
| `AskQuestion` | Your agent's own question tool. With none, ask in plain text. |
| Open a todolist, or copy steps into the todolist tool | Your agent's own todo tool. With none, keep the list in your reply and update it at each phase. |
| Run another pstack skill (`/name` or "the **name** skill") | Read `<pstack>/skills/<name>/SKILL.md` and follow it. When you tell the user to type it, write the name in the form their agent uses, such as `/name`. |
| The **create-skill** skill, Cursor's built-in for authoring a `SKILL.md` | Read `<pstack>/skills/writing-for-agents/SKILL.md` and follow it. It ships with this install. |
| `/deslop` from the `cursor-team-kit` plugin | Read `<pstack>/skills/deslop/SKILL.md` and follow it. It ships with this install. |
| `control-ui` from `cursor-team-kit`, "the control skill" for a web, IDE or Electron surface | The project's own verification skill first: a skill named `verify-<app>` in the repository's skills folders. With none, Orca's built-in browser through the bundled **orca-cli** skill for a web page, and the bundled **orca-computer-use** skill for a native window. Say which one you used. |
| `control-cli` from `cursor-team-kit`, "the control skill" for a CLI or TUI | The project's own verification skill first. With none, an Orca terminal through the bundled **orca-cli** skill: create it with the command under test, send one input at a time, wait for it to go idle, and read the screen. Do not use `tmux`. |
| Cursor's `/loop` command | Your agent's own loop command if it has one, such as `/loop` in Claude Code. Otherwise say so, do as much as one turn allows, and tell the user what to send to continue. |

## Workers end your turn

A Cursor `Task` returns in the same turn. An Orca worker does not. Each phase that fans out becomes two turns:

1. When a phase starts more than one worker, create the Run first with `orca orchestration run-create --objective "<goal>"` and pass `--run <run_id>` to each start, so they share one Run. Start every worker of the phase from one shell command, at most four at once, then end your turn. Say which phase is waiting and on which workers.
2. Orca wakes you with each `worker_done`. When every worker of the phase has settled, go on to the next phase. Start the rest of a larger group as earlier workers return.

A `worker_done` message is a summary. When a step needs the exact command a worker ran and what it printed, read `orca orchestration worker-read --dispatch <dispatch_id> --source transcript`.

Never poll, sleep, or watch a worker's terminal. If a worker stops without `worker_done`, follow the orchestration skill's recovery reference. Proceed with N-1 only where the skill allows a dropout, and say so.

## Subagent fields

| Cursor | Orca |
| --- | --- |
| `subagent_type: generalPurpose` | A worker whose spec is the brief alone. When no model or specific role is named, use `generalPurpose` from the model file if defined. When the call only searches or reads, see the one rule. |
| `poteto-agent` | A worker whose spec starts with: "Read `<pstack>/docs/harness/orca.md`, `<pstack>/docs/harness/enhancements.md`, then `<pstack>/skills/poteto-mode/SKILL.md` in full, including its Principles index, before any work. You are a delegate. The chat that started you owns the playbook, the todo list, and every worker. For any implementation edit, follow Observed-Red TDD in `enhancements.md`: persist the regression test first, observe Red on the original code, implement Green, retain the test, and return the test path, commands, and Red/Green output." Write `<pstack>` as an absolute path. |
| `comment-sicko` | A read-only screening worker dispatched on `--worktree current` (so it sees uncommitted changes) using the fixed `comment-review` role when configured. Its spec starts with the body of `<pstack>/agents/comment-sicko.md` plus: "Screen scoped comments read-only into Remove (narration, banners, dead commented-out code), Keep (legal headers, public API contracts, formatting directives, evidenced external/dependency/platform/protocol constraints with links), and Parent review (uncertain claims, `eslint-disable`/`@ts-expect-error` suppressions, safety/concurrency constraints). Do not edit files, design refactors, invoke `/why`, or delegate." The parent verifies suppressions and constraints, makes all edits, and rejects the report if the worker edited files or escaped scope. |
| The `model:` line in an agent file | It holds a Cursor slug. Never pass it. Map the role with the Models table. |
| `readonly: true` on a searcher | See the one rule (`explore` worker when configured, otherwise yours). |
| `readonly: true` on a judge or reviewer | A worker. Orca has no read-only worker, so the spec says "Do not edit, create, or delete files", and you run `git status` in its worktree when it reports. Report any change it made. |
| `readonly: false` | A worker. |
| `environment: "cloud"`, or "its own worktree" | `--worktree new-child --name <short-name>`. Name the branch or commit the worker starts from with `--base-branch`. |
| `environment: "local"` | `--worktree current`. |
| `cloud_base_branch: <b>` | `--base-branch <b>` with `--worktree new-child`. |
| `run_in_background: true` | Omit. Every worker runs in the background. |
| `resume` | `orca orchestration send --to dispatch:<dispatch_id> --subject "<topic>" --body "<message>"`. It reaches a working worker when its turn ends and reopens a finished one. |
| `file_attachments` | List the absolute paths in the spec. |

### Interrogate working-tree copy

When copying uncommitted changes into each `/interrogate` reviewer worktree at the same base SHA, capture tracked changes from the repo root with `git diff --binary HEAD -- <scope>` and apply with `git apply --binary` when nonempty. Enumerate untracked files with `git ls-files --others --exclude-standard -z -- <scope>` and copy those exact paths (preserving relative paths, symlinks, and modes) into each worktree. Leave the caller's index untouched, including partially staged edits, and verify each reviewer worktree holds the expected state before starting it.

## Models

A role names an Orca agent, then optionally a model and an effort: `<agent> [<model> <effort>]`, such as `codex` or `claude claude-opus-5-5 xhigh`.

**Config lookup order:** if `<project>/.pstack-models.md` exists, it wins whole over `<pstack>/pstack-models.md` (never merge the two; say which file you read). Otherwise read `<pstack>/pstack-models.md`.

| Cursor | Orca |
| --- | --- |
| `~/.cursor/rules/pstack-models.mdc`, the `pstack-models.mdc` rule | `<project>/.pstack-models.md` if present, else `<pstack>/pstack-models.md`. No agent loads it for you, so read it the first time a step needs a role. First install seeds `<pstack>/pstack-models.md` from `adapter/pstack-models.md` when absent; updates keep it. A role with no line uses the default below. |
| `judgment and prose` when split into `judgment` and `prose` | If the model file defines `judgment` and `prose` instead of `judgment and prose`, use `judgment` for judgment, triage, and review decisions, and `prose` for external/human-facing prose, docs, PR descriptions, and technical writing. |
| `comment-review` (`comment-sicko` / `/no-comments`) | Fixed role: if the model file defines `comment-review`, use its exact binding with no per-job effort adjustment. If unavailable or dispatch fails, report the error and leave the review open instead of silently substituting another model. |
| `explore` (read-only evidence collection) | When defined, use for read-only source, log, trace, commit, PR, and transcript evidence collection (`--worktree current`, read-only spec). Report failure explicitly if unavailable. |
| `generalPurpose` (unassigned generic delegate) | When a skill spawns `generalPurpose` with no explicit model or more specific role, use `generalPurpose` if defined. Explicit models, panel seats, swarm, verification, and e2e bindings take precedence. |
| `verification` and `e2e` (independent verification / E2E acceptance) | For dedicated E2E writing/acceptance, use `e2e` first, then `verification`, then `swarm workers`. For general independent verification, use `verification` first, then `swarm workers`. Always use a fresh worker even when verifier and author share a model. When `e2e` is configured and E2E acceptance is required after implementation, hand off the finished revision, scenarios, and pass criteria to a fresh `e2e` worker before reporting E2E pass. |
| A role value `<agent> <model> <effort>` | `--agent <agent> --model <model> --effort <effort>`. |
| A role value `<agent> <model>` with no effort, such as `antigravity gemini-4-neon-xhigh` or `cursor composer-2.5[fast=false]` | `--agent <agent> --model <model>` with no `--effort`. Antigravity and Cursor model ids carry their effort/options. |
| A role value `<agent>` alone | `--agent <agent>` with no `--model`. The worker runs on the model that agent is configured with. |
| `auto` or `inherit-parent` | `--agent` is the agent you are running as, with no `--model`. |
| A `claude-<family>-<version>-<effort>[-fast]` slug with no line in the file | `--agent claude --model claude-<family>-<version> --effort <effort>`. Drop `-fast`. |
| A `gemini-*` slug with no line in the file | `--agent antigravity` with no `--model`. |
| A `gpt-*` slug with no line in the file | `--agent codex` with no `--model`. |
| A `grok-*` slug with no line in the file | `--agent grok` with no `--model`. |
| "Never from the parent's vendor", "another model family" | Another Orca agent than the one you are running as. Claude Code is Anthropic, Codex is OpenAI, Antigravity is Google, Grok is xAI. A Cursor worker's vendor is the vendor of its model. |
| A judge or reviewer of several candidates | Prefer an agent that produced none of the candidates, and that is not the agent you are running as. With Claude, Codex and Antigravity available and candidates from two of them, the third judges. When every available agent has a candidate in the race, say that the judge shares a vendor with one, and weigh its pick with that in mind. |
| "If the Task tool rejects a slug" | If `worker-start` fails with `agent_readiness`, that agent's CLI is missing or not signed in. Drop the seat, keep at least two runners where the skill asks for it, and say so. Do not rerun the same command. |

## setup-pstack

`setup-pstack` writes `<pstack>/pstack-models.md` (or `<project>/.pstack-models.md` when the user asks for a project-local config) in place of the Cursor rule. Follow its steps with these changes:

- Detect. Ask the user which Orca agents they use, and offer the ones named in `orca orchestration worker-start --help`. Find each agent's real model ids on this machine: for Codex, `codex debug models` (`models[].slug` and `supported_reasoning_levels[].effort`) or `~/.codex/models_cache.json`; for Cursor Agent, `agent --list-models` (IDs carry effort or bracket options such as `composer-2.5[fast=false]`); for Claude Code, the ids the user's Claude account offers, such as `claude-opus-5-5`; for Antigravity, `agy models` or its model picker, whose ids end in the effort, such as `gemini-4-neon-xhigh`. Confirm an id before you write it: start one worker with it and a one-line spec, and keep the id only when the start receipt says `ready` with that model. Never write a model id you have not confirmed this way. An agent with no confirmed id is written as the agent alone.
- Panels. Follow the judge row of the Models table: order `arena cross-judge pool` so that its first entry is an agent with no entry in `arena runners`.
- Custom roles and flags. Preserve `delegate-external-docs`, `explore`, `generalPurpose`, `judgment`, `prose`, `verification`, `e2e`, and `comment-review` when present instead of dropping them as retired roles. Keep `judgment` and `prose` split when present. Keep `comment-review` fixed unless the user explicitly asks to change it.
- Defaults. Map each default slug with the Models table.
- Budget. The effort is the last token of a three-token value. For a two-token Antigravity value it is the ending of the model id, so the budget step swaps that ending for a confirmed id of the same model. A value with the agent alone, a Cursor bracket slug, or the fixed `comment-review` role is left as it is.
- Write. Write `<pstack>/pstack-models.md` with no frontmatter, then the comment lines, the `# budget` line, and one line per role. Overwrite the whole file. Reinstalling pstack keeps this file.

## Paths

| Cursor | Orca |
| --- | --- |
| `.cursor/skills/`, `~/.cursor/skills/` | The skills folder of the agent you are running as. `orca skills installed` lists every folder Orca found. |
| `~/.cursor/plugins/`, `.cursor-plugin/plugin.json` | `<pstack>`. Its `VERSION` file names the pstack version and the upstream commit. |
| `.cursor/rules/*.mdc`, always-applied rules | The instruction file your agent loads, such as `AGENTS.md` or `CLAUDE.md`. The model file is the exception. See Models. |
| `https://github.com/cursor/plugins/blob/main/pstack/<path>` | `<pstack>/<path>` when that file exists. Read the local copy and never fetch it. Give the user the URL when they need a link. |
| Transcripts in `~/.cursor/projects/<slug>/agent-transcripts/` | For a worker, `orca orchestration worker-read --source transcript`. For your own project-scoped history (never glob across unrelated projects): Cursor `~/.cursor/projects/<slug>/agent-transcripts/<uuid>/<uuid>.jsonl`; Codex `~/.codex/sessions/<YYYY>/<MM>/<DD>/rollout-*.jsonl` (filter by `cwd` in `session_meta`) and `~/.codex/session_index.jsonl`; Antigravity `~/.gemini/antigravity-cli/conversations/<conversation-id>.db` indexed by `conversation_summaries.db`. Otherwise skip with the missing-backend rule below. |

## Cursor-only features and missing backends

Orca has no Cursor Automations, Bugbot, Cursor cloud agents, or built-in PR tool. Never silently treat a missing capability as a pass:

1. **Translate** to the equivalent backend the user has and authorized, and name the backend that produced the evidence.
2. **Mark unverified** when no backend exists: write `Skipped in Orca: <step>. <reason>. Artifact/check remains unverified.`, leave a placeholder when a later step references it, and never let a later step read that gap as a passing result.

| Cursor | Orca |
| --- | --- |
| Cursor Automations: routines, `update_state` routine calls, `api2.cursor.sh/automations` webhooks, routine wakes, and `SendToUser` secret requests | Skip with the line and mark the step unverified. |
| Bugbot | Bugbot comments on a GitHub PR are ordinary review threads, so triage them with `gh pr checks`, `gh pr view --comments`, and `gh api`. Skip a step that starts, waits for, or configures Bugbot when the PR has no Bugbot check or comment, and note the review lane is unverified. |
| Cursor cloud agents | `environment: "cloud"` maps to a child worktree (`--worktree new-child`) on this machine (note that disk, ports, credentials, and network are shared). Skip a step that needs the cloud agent's own VM and mark it unverified. |
| A built-in PR tool | Use the forge command that the step gives, such as `gh pr create`. That is not a skip, so write no line. |

## Clean up the worktrees you created

Each `--worktree new-child` or `new-top-level` start leaves a worktree and a branch behind. Removing them is part of finishing, not a favour.

1. Before cleaning up any worktree or finishing a delegated run, preserve required raw evidence outside the worktree (use `<pstack>/skills/poteto-mode/scripts/task_evidence.py` when durable cross-stage snapshots are needed).
2. Clean up when the Run has settled and its result is safe: merged, cherry-picked, or reported to the user who then said what to keep.
3. Audit the Run with `orca orchestration worker-list --run <run_id>` to verify every worker has settled and no unintended `--keep-open` worker or child worktree remains.
4. Remove only worktrees this Run created, child worktrees before their parent, each with `orca worktree rm --worktree "path:<path>" --delete-branch`. Orca stops the sessions in it and keeps any branch whose commits it cannot prove are merged.
5. Never use `git worktree remove`, `rm -rf`, or `--force` for this. A removal Orca refuses is a decision for the user: name the worktree and the reason.
6. End your reply with the worktrees removed and every branch Orca kept, with the commit each one holds.

| Cursor | Orca |
| --- | --- |
| The Worktree cleanup playbook: `git worktree list`, `git worktree remove --force <path>` | `orca worktree list --json` and `orca worktree rm`, with the same gates: a pinned or active chat wins, and uncommitted work needs the user's decision first. |

## Skills from Matt Pocock

`grilling`, `diagnosing-bugs`, `writing-for-agents`, `research` and `wizard` come from [mattpocock/skills](https://github.com/mattpocock/skills), unchanged. They use general names, not Cursor names. Map them like this:

| In the skill | Orca |
| --- | --- |
| A "sub-agent" that looks something up, with or without "a fresh context window" | Follow the one rule (`explore` worker when configured, otherwise yours). |
| The "background agent" in `research` | Your own background subagent if you have one, or an `explore` worker when configured; otherwise an Orca worker whose spec is the question, the primary-sources rule, and the file to write. |
| "Call the Skill tool with `<name>`" | Read `<pstack>/skills/<name>/SKILL.md` and follow it. With no such folder, that skill is not part of this install. Say so and go on. |
| `GLOSSARY.md` and ADRs | Read them when the repository has them. Do not create them. |

Where they meet pstack:

- Run `grilling` before a build when the request leaves decisions open. Hand the settled decisions to `poteto-mode`.
- `diagnosing-bugs` finds the cause of a hard bug. The Bug fix playbook then delegates the fix, verifies it, and orders the commits.
- When `poteto-mode` splits work across workers, cut each slice through every layer it needs, so that it can be verified on its own.
