# pstack Swarm for Octopus

This repository is a local, first usable native Octopus plugin package for starting a pstack swarm. The upstream pstack content in `tree/` is preserved unchanged; the Octopus-specific host-operation mapping lives only in the plugin-generated coordinator prompt.

## What the plugin does

The plugin contributes a **pstack Swarm** launcher view. Nothing runs on install, enable, activation, startup, or render. The explicit-click path is surface-aware:

1. You open **pstack Swarm** from the Octopus launcher (or run **Open pstack Swarm**).
2. You enter an objective, choose 1-4 workers and a shape (`coverage`, `race`, or `mixed`).
3. You press **Launch GUI coordinator** on a host with `agents.launchOnSurface` (or **Prepare manual GUI coordinator** on an older host).
4. The plugin first verifies the open project is local from `projects.current` `locationKind`/`sshHost`/`remoteHost` metadata. Remote, SSH, inconsistent, or unverifiable projects are blocked before any permission request, launch attempt, or clipboard write.
5. For a verified local project, the plugin reads `tree/skills/swarm/SKILL.md` and `tree/VERSION` from its own package and builds a coordinator prompt embedding those exact texts.
6. When `agents.launchOnSurface` exists, the plugin requests or reuses `agents.launch`, then calls it once with the configured coordinator agent, `surface: "gui"`, selected model, prompt, and optional effort. A successful status includes the returned item id and does not touch the clipboard. The plugin never calls legacy `agents.launch`, never uses a terminal fallback, and never retries within the same click after an endpoint error; an error renders the recovery prompt and manual GUI instructions instead.
7. On an older Octopus host without `agents.launchOnSurface`, the plugin preserves the manual path: it requests or reuses `clipboard.write` only then, copies the prompt when granted, and renders the full prompt plus GUI (ACP) manual instructions. If launch permission is denied on a capable host, the prompt and instructions are rendered without launching or touching the clipboard.

The plugin does not delegate workers, monitor tasks, aggregate results, or write project files. Those are the coordinator agent's responsibilities inside its own Octopus session. The `src/launch.mjs` `coordinatorLaunchPlan(settings, prompt)` function returns the exact launch plan passed to `agents.launchOnSurface`: `agentId` plus options shaped as `{ surface: "gui", model, prompt, effort? }`.

## Required permissions

The manifest declares only:

```json
{
  "clipboard": [
    "write"
  ],
  "agents": [
    "launch"
  ]
}
```

On a host with `agents.launchOnSurface`, Octopus will ask for `agents.launch` at the moment you press the launch button if the permission is not already granted, after the project location guard passes and the prompt has been built. On an older host without that binding, Octopus instead asks for `clipboard.write` at the equivalent point in the manual path; if clipboard permission is denied or the write fails, the full prompt remains visible in the view for manual copying. The plugin does not request filesystem, network, process, terminal, secrets, or unsafe-eval permissions. The plugin package directory is implicitly read-only to the plugin, which is how it reads the bundled pstack files.

## Local development install

From this repository root, build the package:

```bash
python3 scripts/package_octopus.py
```

This creates `dist/shizhenwei1984-cell.pstack-0.1.0.octoplugin` and prints its SHA256, entry count, and uncompressed size.

For development, point Octopus at the repository itself before starting the app:

```bash
export OCTOPUS_DEV_PLUGINS=/path/to/pstack-octopus
# then start Octopus from that same environment
```

`OCTOPUS_DEV_PLUGINS` uses the operating system's PATH-like separator when multiple development packages are needed. Alternatively, install the generated `.octoplugin` through **Settings → Plugins → Install from file…**. Then enable the plugin and grant the requested permission when Octopus asks.

No publication step is documented or intended here; this is a local install/development package.

## Configuration

Settings are under **Settings → Plugins → pstack Swarm**:

| key | default | meaning |
| --- | --- | --- |
| `coordinatorAgent` | `devin` | coordinator agent id named in the manual GUI instructions and launch plan |
| `coordinatorModel` | `swe-2-1-medium` | coordinator model named in the manual GUI instructions and launch plan (Devin ACP exposes SWE-2.1 family as `swe-2-1-medium`) |
| `coordinatorEffort` | `xhigh` | optional coordinator effort (Devin ACP `thought_level`); empty omits the field |
| `workerAgent` | `devin` | worker target written into the coordinator instructions |
| `workerModel` | `swe-2-1-medium` | worker model written into the coordinator instructions (Devin ACP family id) |
| `workerEffort` | `xhigh` | optional worker effort (Devin ACP `thought_level`); empty means omit it in worker instructions |
| `workerCount` | `3` | initial worker count shown in the launcher |
| `workerIsolation` | `worktree` | requested worker isolation (`worktree`, `shared`, or `read_only`) |

Actual configuration keys are prefixed with `shizhenwei1984-cell.pstack.` as required by Octopus. There is no command-type or secret setting.

### Devin ACP depth mapping and overrides

Real Devin ACP preflight and session captures (`evidence/octopus/devin-acp-depth-preflight.json` and `evidence/octopus/devin-acp-depth-real-sessions.json`) show that Devin ACP exposes `model` (`swe-2-1-medium`) and `thought_level` (`low`, `medium`, `high`, `xhigh`, `max`) as separate config options. Passing the CLI-style compound id `swe-2-1-xhigh` to `model` is rejected with JSON-RPC `-32602` (`Invalid value 'swe-2-1-xhigh' for config option 'model'`), leaving the session at its initial `thought_level: "low"` (`swe-2-1`). Passing `model: "swe-2-1-medium"` and separate `effort: "xhigh"` lets Octopus's generic `AgentGuiTabViewModel.ApplyInitialLaunchPreferencesAsync` apply `thought_level = "xhigh"` before the first prompt.

For backward compatibility with saved `0.1.0` settings, when `coordinatorAgent` or `workerAgent` is `devin` and the model is one of the compound SWE-2.1 ids (`swe-2-1-low`, `swe-2-1-high`, `swe-2-1-xhigh`, `swe-2-1-max`), `src/config.mjs` normalizes the model to `swe-2-1-medium` and uses the embedded depth only if the configured effort is empty; an explicit effort override still wins. Explicit empty effort paired with `swe-2-1-medium` omits `effort`. Other Devin ACP model ids (for example `swe-2-high`, `gemini-4-neon-high`, `claude-opus-5-5-medium`) and all non-Devin backends (`codex`, `claude`, `agy`, etc.) are preserved verbatim.

### First-turn permission/mode limitation under Devin default Ask

On the pinned host SDK contract (`engines.api: 0`), neither `agents.launchOnSurface` nor `delegate_task` accepts a per-launch permission or ACP mode override. Octopus's `devin.json` maps permission `default` to ACP mode `ask`, under which Devin rejects mutating collaboration MCP calls (including `reply_thread`, and `await_events` when annotated non-read-only) with a `readOnlyHint` error. Until a separate host permission API exists, this plugin does not auto-enable `bypass`, does not widen permissions, and does not claim hands-free automatic completion under `Ask` mode: the coordinator prompt and manual GUI instructions explain that the operator must switch the session-scoped mode control (for example to Code / `accept-edits`) or approve the collaboration tool call in Octopus.

## What the coordinator prompt requires

The prompt embeds the exact upstream `swarm` skill and version file. It states that the upstream text is authoritative except for enumerated host-operation replacements. In particular:

- The embedded upstream skill's instruction to read `../../docs/harness/orca.md` is explicitly superseded at the plugin boundary: the coordinator must not resolve or read that package-internal relative path, because the operative Octopus mapping is the prompt's own host-operation mapping. Upstream `tree/` bytes stay unchanged.
- Every worker delegation must pass `surface: "gui"` through the current public `delegate_task` schema, together with the configured `model` and separate `effort` when non-empty, for the configured default worker target and any other explicitly authorized executable agent route. Before delegating, the coordinator must verify through `tools/list` that `delegate_task` advertises `surface` with `gui`, verify through `list_peers` that the target `supports_acp=true`, and reuse an existing session only when its surface is GUI. If those capabilities are absent or delegation resolves to terminal, the coordinator must report BLOCKED rather than use a terminal that cannot reliably report through `octopus-collab`.
- If a coordinator or worker session starts in a read-only/Ask permission mode (such as Devin default `Ask`) and rejects collaboration MCP calls with `readOnlyHint`, the coordinator must report `BLOCKED` naming the session mode/approval blocker rather than claiming automatic completion, enabling `bypass`, or falling back to a terminal.
- The coordinator must inspect the actual session-scoped `octopus-collab` MCP tools and schemas, use ordinary `delegate_task` plus repeated `await_events` as the baseline, gate any future `batch_open`/`batch_id`/`batch_seal` flow on all of those tools being advertised, use `list_peers` for worker validation, and treat `worktree` isolation as best-effort unless the host proves enforcement. If session-scoped collaboration tools are absent, the coordinator fails closed with BLOCKED.
- Ordinary task/thread state remains the completion baseline: `after_seq` may be used only as a supplemental durable cursor when advertised, because ordinary unkeyed `reply_thread` reports are not guaranteed to appear in cursor events; workers are asked to use unique `idempotency_key` values only when that field is advertised.

## Evidence and limitations

This is a **first usable swarm starter only**:

- The plugin itself does not monitor, fan out, aggregate, or repair a swarm. It prepares one coordinator prompt and, where supported, launches it as one GUI coordinator; the coordinator performs orchestration through collaboration MCP.
- The plugin never calls legacy `agents.launch`, never falls back to a terminal, and never retries a failed launch within the same click. Older hosts without `agents.launchOnSurface` use the documented manual GUI clipboard/render path instead.
- Batch collaboration tools are future/incremental. The currently observed host tool inventory had no batch tools, so ordinary `delegate_task` calls are the expected fallback.
- Runtime evidence in `evidence/octopus/` separates provider-observed facts from deterministic fixture checks: `devin-acp-depth-preflight.json` and `devin-acp-depth-real-sessions.json` preserve the real Devin ACP config-option inventory and two disposable real-provider session proofs (`quilled-trilby` rejecting `swe-2-1-xhigh` and recording `swe-2-1`, vs `lapis-truck` accepting `swe-2-1-medium` + `thought_level=xhigh` and recording `swe-2-1-xhigh`), while `runtime-validation.json` runs the real packaged `.octoplugin` in the real Jaunt `PluginManager` and replays the captured coordinator launch and worker prompt values through the real `Octopus.Acp` `AcpSessionRuntime` + `DevinAcpDialect` over an in-process NDJSON ACP peer seeded from the preserved preflight JSON. Only `projects.current`, `agents.list`, legacy `agents.launch`, `agents.launchOnSurface`, `clipboard.writeText`, and the ACP peer process are fixtures; no Devin provider process or desktop UI is launched during fixture tests.
- To avoid writing build output into the read-only Octopus checkout, the generated validation harness references the checkout's already-built Octopus assemblies rather than project references. It validates those real runtime assemblies, but does not prove that the current Octopus source projects compile fresh or that no source/assembly drift exists.
- Any real host activation proof or live delegated-task evidence must be separately evidenced and should not be inferred from the fixture harness.
- The upstream pstack `tree/`, `LICENSE`, `NOTICE.md`, and attribution are intentionally unchanged. Octopus-specific behavior is not edited into upstream skills.
- The old Orca upstream-sync release workflow `.github/workflows/sync-upstream.yml` has been removed in this repository lineage so this fork cannot run that GitHub release automation. Its content remains in git history at the upstream ancestry; it was not run here.
- Isolation is not a sandbox guarantee on the currently evidenced host: `worktree` is best-effort unless the host advertises and enforces stronger isolation. The prompt tells the coordinator not to silently widen failed isolation to `shared`.
