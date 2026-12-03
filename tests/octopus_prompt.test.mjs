import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

import { buildCoordinatorPrompt } from '../src/prompt.mjs';
import {
  DEFAULT_SETTINGS,
  clampWorkerCount,
  coordinatorLaunchOptions,
  normalizeSettings,
} from '../src/config.mjs';

const skillText = readFileSync(new URL('../tree/skills/swarm/SKILL.md', import.meta.url), 'utf8');
const versionText = readFileSync(new URL('../tree/VERSION', import.meta.url), 'utf8');

function promptFixture(overrides = {}) {
  const settings = normalizeSettings({
    coordinatorAgent: 'devin',
    coordinatorModel: 'swe-2-1-medium',
    coordinatorEffort: 'xhigh',
    workerAgent: 'codex',
    workerModel: 'gpt-test',
    workerEffort: 'high',
    workerIsolation: 'worktree',
    workerCount: 2,
    ...overrides,
  });
  return buildCoordinatorPrompt({
    objective: 'Audit payment retries and report correctness gaps',
    shape: 'mixed',
    workerCount: 2,
    settings,
    skillText,
    versionText,
  });
}

test('coordinator prompt embeds the exact upstream skill, version, and phase names', () => {
  const prompt = promptFixture();

  assert.ok(prompt.includes(skillText), 'prompt must embed tree/skills/swarm/SKILL.md byte-for-byte as text');
  assert.ok(prompt.includes(versionText), 'prompt must embed tree/VERSION exactly');
  for (const phase of ['Frame', 'Fan out', 'Aggregate', 'Report']) {
    assert.ok(prompt.includes(phase), `missing phase name ${phase}`);
  }
  assert.ok(prompt.includes('authoritative except for the host-operation replacements'));
});

test('coordinator prompt requires the Octopus collaboration tool contract', () => {
  const prompt = promptFixture();

  const requiredFragments = [
    'session-scoped octopus-collab MCP tools',
    'surface: "gui"',
    'Do not delegate a worker without surface: "gui"',
    'configured default worker',
    'executable agent route',
    'supports_acp',
    'report BLOCKED rather than launching or reusing a terminal',
    'never use credentials embedded by the plugin',
    'inspect the exposed tools and schemas',
    'ordinary delegate_task calls plus repeated await_events',
    'only if batch_open, delegate_task(batch_id), and batch_seal are all advertised by tools/list',
    'ordinary await_events plus read_session/task state as the completion baseline',
    'never as the only completion signal',
    'ordinary unkeyed reply_thread reports may not appear in durable cursor events',
    'idempotency_key',
    'list_peers',
    'PASS, ISSUES, or BLOCKED',
    'do not silently widen isolation to shared',
    'best-effort unless the host advertises enforcement',
    'one consolidated report in the coordinator session',
    'instruction to read ../../docs/harness/orca.md is superseded',
    'Do not resolve or read that package-internal relative path',
    'operative Octopus mapping is this prompt',
    'dropouts and gaps',
    'readOnlyHint',
    'Ask',
    'accept-edits',
  ];
  for (const fragment of requiredFragments) {
    assert.ok(prompt.includes(fragment), `missing required host mapping fragment: ${fragment}`);
  }
});

test('coordinator prompt carries the objective, shape, count, and configured worker values', () => {
  const prompt = promptFixture();

  for (const fragment of [
    'Audit payment retries and report correctness gaps',
    'shape: mixed',
    'worker count: 2',
    'target: "codex"',
    'model: "gpt-test"',
    'effort: "high"',
    'isolation: "worktree"',
  ]) {
    assert.ok(prompt.includes(fragment), `missing configured value fragment: ${fragment}`);
  }
});

test('default Devin prompt carries separate ACP model family and xhigh effort', () => {
  const prompt = buildCoordinatorPrompt({
    objective: 'Audit default Devin depth mapping',
    shape: 'coverage',
    workerCount: 3,
    settings: normalizeSettings({}),
    skillText,
    versionText,
  });

  for (const fragment of [
    'target: "devin"',
    'model: "swe-2-1-medium"',
    'effort: "xhigh"',
    'isolation: "worktree"',
    'surface: "gui"',
  ]) {
    assert.ok(prompt.includes(fragment), `missing default Devin worker fragment: ${fragment}`);
  }
});

test('settings defaults, Devin compound depth normalization, and non-Devin overrides are safe', () => {
  assert.equal(DEFAULT_SETTINGS.coordinatorAgent, 'devin');
  assert.equal(DEFAULT_SETTINGS.coordinatorModel, 'swe-2-1-medium');
  assert.equal(DEFAULT_SETTINGS.coordinatorEffort, 'xhigh');
  assert.equal(DEFAULT_SETTINGS.workerAgent, 'devin');
  assert.equal(DEFAULT_SETTINGS.workerModel, 'swe-2-1-medium');
  assert.equal(DEFAULT_SETTINGS.workerEffort, 'xhigh');
  assert.equal(DEFAULT_SETTINGS.workerCount, 3);
  assert.equal(DEFAULT_SETTINGS.workerIsolation, 'worktree');

  const defaults = normalizeSettings({});
  assert.equal(defaults.coordinatorModel, 'swe-2-1-medium');
  assert.equal(defaults.coordinatorEffort, 'xhigh');
  assert.equal(defaults.workerModel, 'swe-2-1-medium');
  assert.equal(defaults.workerEffort, 'xhigh');

  const normalized = normalizeSettings({
    coordinatorAgent: '  custom-agent  ',
    coordinatorModel: '  custom-model ',
    coordinatorEffort: '   ',
    workerAgent: '',
    workerModel: null,
    workerCount: 99,
    workerIsolation: 'invalid',
  });
  assert.equal(normalized.coordinatorAgent, 'custom-agent');
  assert.equal(normalized.coordinatorModel, 'custom-model');
  assert.equal(normalized.coordinatorEffort, '');
  assert.equal(normalized.workerAgent, 'devin');
  assert.equal(normalized.workerModel, 'swe-2-1-medium');
  assert.equal(normalized.workerEffort, 'xhigh');
  assert.equal(normalized.workerCount, 4);
  assert.equal(normalized.workerIsolation, 'worktree');

  // Legacy/CLI-style compound SWE-2.1 IDs on Devin normalize to ACP family + thought_level.
  const legacyDevin = normalizeSettings({
    coordinatorAgent: 'devin',
    coordinatorModel: 'swe-2-1-xhigh',
    coordinatorEffort: '',
    workerAgent: 'devin',
    workerModel: 'swe-2-1-high',
    workerEffort: '',
  });
  assert.equal(legacyDevin.coordinatorModel, 'swe-2-1-medium');
  assert.equal(legacyDevin.coordinatorEffort, 'xhigh');
  assert.equal(legacyDevin.workerModel, 'swe-2-1-medium');
  assert.equal(legacyDevin.workerEffort, 'high');

  // Explicit effort override wins even when paired with a legacy compound Devin SWE-2.1 model id.
  const explicitOverrideOnCompound = normalizeSettings({
    coordinatorAgent: 'devin',
    coordinatorModel: 'swe-2-1-xhigh',
    coordinatorEffort: 'low',
    workerAgent: 'devin',
    workerModel: 'swe-2-1-xhigh',
    workerEffort: 'max',
  });
  assert.equal(explicitOverrideOnCompound.coordinatorModel, 'swe-2-1-medium');
  assert.equal(explicitOverrideOnCompound.coordinatorEffort, 'low');
  assert.equal(explicitOverrideOnCompound.workerModel, 'swe-2-1-medium');
  assert.equal(explicitOverrideOnCompound.workerEffort, 'max');

  // Other Devin ACP models whose real option IDs end with -high/-max and non-Devin backends stay untouched.
  const otherModelsAndBackends = normalizeSettings({
    coordinatorAgent: 'devin',
    coordinatorModel: 'swe-2-high',
    coordinatorEffort: '',
    workerAgent: 'codex',
    workerModel: 'swe-2-1-xhigh',
    workerEffort: '',
  });
  assert.equal(otherModelsAndBackends.coordinatorModel, 'swe-2-high');
  assert.equal(otherModelsAndBackends.coordinatorEffort, '');
  assert.equal(otherModelsAndBackends.workerAgent, 'codex');
  assert.equal(otherModelsAndBackends.workerModel, 'swe-2-1-xhigh');
  assert.equal(otherModelsAndBackends.workerEffort, '');

  const nonDevinDefaultEffortOmitted = normalizeSettings({
    coordinatorAgent: 'agy',
    coordinatorModel: 'gemini-4-neon-high',
    workerAgent: 'claude',
    workerModel: 'claude-opus-5-5',
  });
  assert.equal(nonDevinDefaultEffortOmitted.coordinatorEffort, '');
  assert.equal(nonDevinDefaultEffortOmitted.workerEffort, '');

  assert.equal(clampWorkerCount(0), 1);
  assert.equal(clampWorkerCount(2.6), 3);
  assert.equal(clampWorkerCount(99), 4);
});

test('coordinator launch options include default xhigh effort and omit explicitly empty effort', () => {
  const defaultOptions = coordinatorLaunchOptions(normalizeSettings({}), 'prompt');
  assert.equal(defaultOptions.model, 'swe-2-1-medium');
  assert.equal(defaultOptions.effort, 'xhigh');
  assert.equal(defaultOptions.prompt, 'prompt');

  const withoutEffort = coordinatorLaunchOptions(normalizeSettings({ coordinatorEffort: '' }), 'prompt');
  assert.equal(withoutEffort.model, 'swe-2-1-medium');
  assert.equal(withoutEffort.prompt, 'prompt');
  assert.equal(Object.hasOwn(withoutEffort, 'effort'), false);

  const withEffort = coordinatorLaunchOptions(normalizeSettings({ coordinatorEffort: 'high' }), 'prompt');
  assert.equal(withEffort.model, 'swe-2-1-medium');
  assert.equal(withEffort.effort, 'high');
});
