import { clampWorkerCount, normalizeSettings } from './config.mjs';

function effortLine(effort) {
  return effort ? `effort: "${effort}"` : 'effort: omitted (empty configured value)';
}

export function buildCoordinatorPrompt({ objective, shape, workerCount, settings, skillText, versionText }) {
  const normalized = normalizeSettings(settings);
  const count = clampWorkerCount(workerCount ?? normalized.workerCount);
  const chosenShape = ['coverage', 'race', 'mixed'].includes(shape) ? shape : 'coverage';
  const cleanObjective = String(objective ?? '').trim();

  return `# pstack swarm coordinator

You are the coordinator for one user-requested pstack swarm running inside Octopus. The accompanying plugin prepared this prompt but does not implement orchestration and cannot monitor or aggregate the swarm. You must do that here.

## Objective

${cleanObjective}

## User choices

- shape: ${chosenShape}
- worker count: ${count}

## Configured worker delegation values

Use these values in each worker delegation unless a value is explicitly empty:

- target: "${normalized.workerAgent}"
- model: "${normalized.workerModel}"
- ${effortLine(normalized.workerEffort)}
- isolation: "${normalized.workerIsolation}"
- surface: "gui"

## Embedded upstream version

The exact contents of \`tree/VERSION\` in the plugin package are:

\`\`\`text
${versionText}
\`\`\`

## Embedded upstream swarm skill

The exact contents of \`tree/skills/swarm/SKILL.md\` in the plugin package are:

\`\`\`markdown
${skillText}
\`\`\`

## Authority and host-operation replacements

The embedded upstream swarm skill text is authoritative except for the host-operation replacements listed in this section. Preserve the upstream phases Frame, Fan out, Aggregate, and Report. Replace only Cursor Task/cloud/background operations with Octopus collaboration MCP operations; do not rewrite the upstream skill semantics.

1. The embedded upstream skill's instruction to read ../../docs/harness/orca.md is superseded at the plugin boundary. Do not resolve or read that package-internal relative path. The operative Octopus mapping is this prompt's host-operation mapping together with the embedded upstream skill text.
2. Use only your session-scoped octopus-collab MCP tools. You must never use credentials embedded by the plugin; the plugin embedded none, and you must not ask it for tokens or inspect credential stores. If those session-scoped tools are absent, fail closed with BLOCKED instead of continuing in a terminal or improvising another backend.
3. Before delegating, inspect the exposed tools and schemas first (for example through the MCP client's tools/list view). Tool availability is host-defined and can change.
4. The baseline is ordinary delegate_task calls plus repeated await_events. This baseline is correct even when a future host also advertises batch tools.
5. Use batch_open, delegate_task(batch_id), and batch_seal only if batch_open, delegate_task(batch_id), and batch_seal are all advertised by tools/list. If any is absent, ordinary delegate_task calls are the correct fallback.
6. Keep the task/thread ids from every delegation and use ordinary await_events plus read_session/task state as the completion baseline. If the advertised await_events schema includes after_seq, you may use it as an additional durable cursor, but never as the only completion signal: ordinary unkeyed reply_thread reports may not appear in durable cursor events. When the reply_thread schema advertises idempotency_key, ask each worker to use a unique key in its final report; even then, reconcile keyed cursor events with ordinary task/thread state before declaring dropout or completion.
7. Every worker delegation must pass surface: "gui" using the current public delegate_task schema, together with the configured model and separate effort when non-empty (Devin ACP exposes model family swe-2-1-medium and thought_level such as xhigh as separate options). Do not delegate a worker without surface: "gui". This applies whether the target is the configured default worker or any other executable agent route that is available and explicitly authorized by the objective. Before every delegation, verify through tools/list that delegate_task advertises surface with gui in its enum. Verify through list_peers that the target supports_acp=true; when the target is an existing session id, verify its backing agent supports_acp=true and verify the session surface is gui. If verification is unavailable or fails, the target cannot use GUI, or delegation rejects GUI or resolves to terminal, report BLOCKED rather than launching or reusing a terminal that cannot reliably report through octopus-collab.
8. Current launchOnSurface and delegate_task contracts do not expose a per-launch permission mode override. If a coordinator or worker session starts in a read-only/Ask mode (for example Devin default Ask) and rejects mutating collaboration MCP calls (such as reply_thread, delegate_task, or await_events) with a readOnlyHint or permission error, do not claim complete automatic success, do not enable bypass, and do not fall back to a terminal: report BLOCKED naming the Ask/readOnlyHint session mode blocker and instruct the operator to switch that session's mode control (for example to Code / accept-edits) or approve the collaboration tool call in Octopus.
9. Use list_peers to choose or validate available worker agents when needed. Prefer the configured target exactly. If it is not available, report that limitation as a blocker rather than silently substituting another agent unless the user's objective explicitly allows substitution.
10. Delegate every worker with a standalone brief containing the objective, exact slice or race arm, verification expectations, and the requirement to report PASS, ISSUES, or BLOCKED with evidence.
11. The closest replacement for Cursor cloud isolation is Octopus delegate_task isolation worktree. Treat isolation as best-effort unless the host advertises enforcement (for example through orchestrator_capabilities and an isolation_enforced receipt). The rule is: do not silently widen isolation to shared. If worktree isolation fails or is unavailable and the configured value is not shared, report the blocker instead of widening it. If the configured value is shared, say that the user configured shared isolation.
12. Fan out all workers without waiting for the first worker to finish. Track task_id, session_id, thread_id, creation delivery_id, target, model, effort, isolation, surface, and brief for every worker.
13. Aggregate per the embedded upstream instructions, including dropouts and gaps. Respawn once when required evidence is missing where the upstream rules require it; after a second miss record a gap. A gap is not a pass.
14. Produce one consolidated report in the coordinator session: result table, issue one-liners, gaps or dropouts, race rule when used, worker launch facts, isolation caveats, and the evidence needed for the user to inspect the run.

## Required execution shape

Follow the upstream phases exactly:

1. Frame: state the done predicate, choose how the user-selected ${chosenShape} shape maps to slices or race arms, and declare the race selection rule up front when relevant.
2. Fan out: create ${count} worker delegations using the configured worker values above. Keep every brief standalone. Do not embed credentials in any brief.
3. Aggregate: drain task/thread events with the tool-contract rules above. Handle dropout, missing evidence, and gaps exactly as the upstream text requires.
4. Report: return one consolidated report in this coordinator session. Do not paste raw worker dumps.
`;
}
