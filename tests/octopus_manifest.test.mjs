import test from 'node:test';
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';

const root = new URL('../', import.meta.url);
const read = path => readFileSync(new URL(path, root), 'utf8');
const manifest = () => JSON.parse(read('plugin.json'));

test('plugin manifest has the required schema 1 identity and no activation events', () => {
  const m = manifest();

  assert.equal(m.schema, 1);
  assert.equal(m.id, 'shizhenwei1984-cell.pstack');
  assert.equal(m.publisher, 'shizhenwei1984-cell');
  assert.match(m.id, /^[a-z0-9]+(?:-[a-z0-9]+)*(?:\.[a-z0-9]+(?:-[a-z0-9]+)*)+$/);
  assert.match(m.version, /^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$/);
  assert.equal(m.engines?.api, 0);
  assert.equal(m.license, 'MIT');
  assert.match(m.main, /\.mjs$/);
  assert.ok(!Object.hasOwn(m, 'activation') || (Array.isArray(m.activation) && m.activation.length === 0),
    'the plugin must not declare activation events');
  assert.notEqual(m.unsafeEval, true);
  assert.notEqual(m.builtin, true);
});

test('plugin manifest declares clipboard write for legacy manual fallback and the shared agents launch grant', () => {
  const m = manifest();

  assert.deepEqual(m.permissions, { clipboard: ['write'], agents: ['launch'] });
  const serialized = JSON.stringify(m.permissions);
  for (const forbidden of [
    'net', 'process', 'secrets', 'terminal', 'clipboard.read', 'fs.external', 'fs.agentData',
    'agents.launchHooks', 'agents.sessions', 'agents.context', 'agents.approval',
    'unsafeEval', 'defaultPermissions', 'permissionDefaults',
  ]) {
    assert.equal(serialized.includes(forbidden), false, `forbidden permission or override present: ${forbidden}`);
  }
  assert.equal(serialized.includes('credential'), false, 'manifest must not mention credentials');
});

test('contributions are prefixed and expose a launcher pstack Swarm view', () => {
  const m = manifest();
  const prefix = `${m.id}.`;
  const views = m.contributes?.views;
  const commands = m.contributes?.commands;

  assert.ok(Array.isArray(views), 'contributes.views must be an array');
  assert.ok(Array.isArray(commands), 'contributes.commands must be an array');
  for (const item of [...views, ...commands]) {
    assert.ok(item.id === m.id || item.id.startsWith(prefix), `contribution id lacks plugin prefix: ${item.id}`);
    assert.equal(typeof item.title, 'string');
    assert.ok(item.title.length > 0);
  }

  const view = views.find(item => item.id === `${m.id}.swarm`);
  assert.ok(view, 'missing swarm view');
  assert.equal(view.title, 'pstack Swarm');
  assert.equal(view.launcher, true);

  const openCommand = commands.find(item => item.id === `${m.id}.openSwarm`);
  assert.ok(openCommand, 'missing explicit command that opens the swarm view');
});

test('configuration declares safe editable defaults and no command-type setting', () => {
  const m = manifest();
  const properties = m.contributes?.configuration?.properties;
  assert.ok(properties && typeof properties === 'object', 'missing contributes.configuration.properties');

  const expected = {
    coordinatorAgent: ['string', 'devin'],
    coordinatorModel: ['string', 'swe-2-1-medium'],
    coordinatorEffort: ['string', 'xhigh'],
    workerAgent: ['string', 'devin'],
    workerModel: ['string', 'swe-2-1-medium'],
    workerEffort: ['string', 'xhigh'],
    workerCount: ['number', 3],
    workerIsolation: ['enum', 'worktree'],
  };
  assert.deepEqual(
    Object.keys(properties).sort(),
    Object.keys(expected).map(name => `${m.id}.${name}`).sort(),
    'manifest configuration keys must remain strictly scoped (no permission or bypass defaults here)',
  );
  for (const [name, [type, defaultValue]] of Object.entries(expected)) {
    const key = `${m.id}.${name}`;
    const property = properties[key];
    assert.ok(property, `missing setting ${key}`);
    assert.equal(property.type, type, `${key} type`);
    assert.equal(property.default, defaultValue, `${key} default`);
    assert.equal(typeof property.label, 'string');
  }
  assert.deepEqual(properties[`${m.id}.workerIsolation`]?.options, ['worktree', 'shared', 'read_only']);

  for (const [key, property] of Object.entries(properties)) {
    assert.ok(key.startsWith(`${m.id}.`), `setting key lacks plugin prefix: ${key}`);
    assert.notEqual(property.type, 'command', 'command-type settings are not allowed');
    assert.notEqual(property.type, 'secret', 'secret settings are not allowed');
  }
});

test('plugin source is Jaunt-compatible and uses only the module SDK surface', () => {
  const m = manifest();
  const main = read(m.main);
  assert.match(main, /from ['"]octopus['"]/);
  assert.match(main, /clipboard\.writeText\(/);
  assert.match(main, /agents\.launchOnSurface\(/);
  assert.doesNotMatch(main, /agents\.launch\(/);
  assert.match(main, /permissions\.request\(/);
  assert.match(main, /fs\.readText\(/);
  assert.match(main, /path\.join\(/);
  assert.match(main, /views\.register\(/);

  const sourceFiles = readdirSync(new URL('../src', import.meta.url), { recursive: true })
    .filter(name => String(name).endsWith('.mjs'));
  assert.ok(sourceFiles.length >= 3, 'main, prompt, and config modules are expected');
  for (const name of sourceFiles) {
    const source = read(`src/${name}`);
    for (const [label, pattern] of [
      ['eval', /\beval\s*\(/],
      ['new Function', /new\s+Function\s*\(/],
      ['Node built-in import', /from ['"]node:/],
      ['CommonJS require', /\brequire\s*\(/],
      ['direct network fetch', /\bfetch\s*\(/],
      ['process execution', /\bprocess\.run\s*\(/],
    ]) {
      assert.doesNotMatch(source, pattern, `${label} forbidden in src/${name}`);
    }
  }
});
