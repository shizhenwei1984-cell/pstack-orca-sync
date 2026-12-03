import test from 'node:test';
import assert from 'node:assert/strict';

import { normalizeSettings } from '../src/config.mjs';
import { GUI_SURFACE, coordinatorLaunchPlan, manualCoordinatorInstructions, surfaceLaunchSupported } from '../src/launch.mjs';
import { projectLocationBlocker } from '../src/project-location.mjs';

test('coordinator launch plan requires GUI and maps default Devin ACP model family and effort', () => {
  const defaults = coordinatorLaunchPlan(normalizeSettings({}), 'prompt text');

  assert.equal(GUI_SURFACE, 'gui');
  assert.equal(defaults.agentId, 'devin');
  assert.equal(defaults.surface, 'gui');
  assert.equal(defaults.options.model, 'swe-2-1-medium');
  assert.equal(defaults.options.effort, 'xhigh');
  assert.equal(defaults.options.prompt, 'prompt text');
  assert.equal(defaults.options.surface, 'gui');

  const legacyCompound = coordinatorLaunchPlan(normalizeSettings({
    coordinatorAgent: 'devin',
    coordinatorModel: 'swe-2-1-xhigh',
    coordinatorEffort: '',
  }), 'prompt text');
  assert.equal(legacyCompound.options.model, 'swe-2-1-medium');
  assert.equal(legacyCompound.options.effort, 'xhigh');

  const withoutEffort = coordinatorLaunchPlan(normalizeSettings({
    coordinatorAgent: 'devin',
    coordinatorModel: 'swe-2-1-medium',
    coordinatorEffort: '',
  }), 'prompt text');
  assert.equal(withoutEffort.options.model, 'swe-2-1-medium');
  assert.equal(Object.hasOwn(withoutEffort.options, 'effort'), false);

  const customEffort = coordinatorLaunchPlan(normalizeSettings({ coordinatorEffort: 'high' }), 'prompt text');
  assert.equal(customEffort.options.model, 'swe-2-1-medium');
  assert.equal(customEffort.options.effort, 'high');
  assert.equal(customEffort.options.surface, 'gui');

  const nonDevin = coordinatorLaunchPlan(normalizeSettings({
    coordinatorAgent: 'codex',
    coordinatorModel: 'gpt-test',
    coordinatorEffort: 'high',
  }), 'prompt text');
  assert.equal(nonDevin.agentId, 'codex');
  assert.equal(nonDevin.options.model, 'gpt-test');
  assert.equal(nonDevin.options.effort, 'high');
});


test('surface launch capability is feature-detected and never inferred from legacy agents.launch', () => {
  assert.equal(surfaceLaunchSupported({ launchOnSurface: async () => 'item' }), true);
  assert.equal(surfaceLaunchSupported({ launch: async () => 'item' }), false);
  assert.equal(surfaceLaunchSupported({ launchOnSurface: null }), false);
  assert.equal(surfaceLaunchSupported(undefined), false);
});

test('manual coordinator instructions are a usable GUI path and never excuse terminal fallback', () => {
  const plan = coordinatorLaunchPlan(normalizeSettings({}), 'prompt text');
  const instructions = manualCoordinatorInstructions(plan);

  for (const fragment of [
    'Manual GUI path',
    'GUI (ACP)',
    'devin',
    'swe-2-1-medium',
    'select effort "xhigh"',
    'paste the prepared prompt',
    'Do not use a terminal',
    'older Octopus host',
    'Ask',
    'readOnlyHint',
  ]) {
    assert.ok(instructions.includes(fragment), `missing manual path fragment: ${fragment}`);
  }
});

test('project location guard allows only a verified local project', () => {
  assert.equal(projectLocationBlocker({
    id: 'p1',
    locationKind: 'local',
    sshHost: null,
    remoteHost: null,
  }), null);

  for (const [project, fragments] of [
    [{ locationKind: 'remote', remoteHost: 'host-a' }, ['remote', 'host-a']],
    [{ locationKind: 'ssh', sshHost: 'builder' }, ['SSH', 'builder']],
    [{ locationKind: 'local', remoteHost: 'host-a' }, ['remote', 'host-a']],
    [{ locationKind: 'local', sshHost: 'builder' }, ['SSH', 'builder']],
    [{ path: '/tmp/project' }, ['unable to verify', 'local']],
  ]) {
    const blocker = projectLocationBlocker(project);
    assert.equal(typeof blocker, 'string');
    for (const fragment of fragments) {
      assert.ok(blocker.includes(fragment), `expected ${JSON.stringify(project)} blocker to include ${fragment}: ${blocker}`);
    }
  }
});
