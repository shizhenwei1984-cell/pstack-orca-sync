import test from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, mkdir, cp, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { pathToFileURL } from 'node:url';

const repo = path.resolve(import.meta.dirname, '..');

function part(type, props = {}, children = []) {
  return { type, props, children };
}

function flatten(node, out = []) {
  if (!node) return out;
  if (Array.isArray(node)) {
    for (const child of node) flatten(child, out);
    return out;
  }
  out.push(node);
  for (const child of node.children ?? []) flatten(child, out);
  if (node.props?.children && typeof node.props.children === 'object') flatten(node.props.children, out);
  return out;
}

test('older hosts without launchOnSurface keep the explicit-click clipboard manual GUI path', async () => {
  const root = await mkdtemp(path.join(tmpdir(), 'pstack-legacy-plugin-'));
  await cp(path.join(repo, 'src'), path.join(root, 'src'), { recursive: true });
  await mkdir(path.join(root, 'node_modules', 'octopus'), { recursive: true });
  await writeFile(path.join(root, 'node_modules', 'octopus', 'package.json'), JSON.stringify({ type: 'module', main: 'index.mjs', exports: './index.mjs' }));

  const state = {
    clipboardWrites: [],
    permissionRequests: [],
    registeredView: null,
  };
  const ui = new Proxy({}, {
    get: (_, name) => {
      if (name === 'scroll' || name === 'column' || name === 'grid') {
        return (props, children) => part(String(name), props ?? {}, Array.isArray(children) ? children : [children]);
      }
      if (name === 'text' || name === 'code') {
        return (content, props = {}) => part(String(name), { ...props, children: String(content) });
      }
      return (props = {}) => part(String(name), props);
    },
  });

  const octopus = `import { readFile as readNodeFile } from 'node:fs/promises';\nimport nodePath from 'node:path';\nexport const agents = { launch: async (...args) => { throw new Error('legacy agents.launch must not be called') } };\nexport const clipboard = { writeText: async text => { globalThis.__pstackLegacyState.clipboardWrites.push(text) } };\nexport const commands = { register: () => ({ dispose() {} }) };\nexport const config = { get: () => undefined };\nexport const fs = { readText: file => readNodeFile(file, 'utf8') };\nexport const path = nodePath;\nexport const permissions = {\n  has: () => false,\n  request: async (name, reason) => { globalThis.__pstackLegacyState.permissionRequests.push({ name, reason }); return true },\n};\nexport const projects = { current: { locationKind: 'local', sshHost: null, remoteHost: null } };\nexport const ui = globalThis.__pstackLegacyUi;\nexport const views = { register: (id, contribution) => { globalThis.__pstackLegacyState.registeredView = { id, contribution }; return { dispose() {} } } };\nexport const workspace = { openView: async () => {} };\n`;
  await writeFile(path.join(root, 'node_modules', 'octopus', 'index.mjs'), octopus);

  globalThis.__pstackLegacyState = state;
  globalThis.__pstackLegacyUi = ui;
  try {
    const main = await import(pathToFileURL(path.join(root, 'src', 'main.mjs')).href);
    const ctx = { pluginPath: repo, subscriptions: [] };
    main.activate(ctx);
    assert.equal(state.registeredView.id, 'shizhenwei1984-cell.pstack.swarm');
    const invalidations = [];
    const view = state.registeredView.contribution.open({ state: {}, invalidate: () => invalidations.push(1) });
    const initialNodes = flatten(view.render());
    const objective = initialNodes.find(node => node.type === 'textarea' && node.props.key === 'objective');
    objective.props.onChange('legacy fallback objective');
    const button = flatten(view.render()).find(node => node.type === 'button' && node.props.key === 'launch');
    assert.equal(button.props.label, 'Prepare manual GUI coordinator');
    await button.props.onClick();

    const nodes = flatten(view.render());
    assert.equal(state.clipboardWrites.length, 1);
    assert.deepEqual(state.permissionRequests.map(entry => entry.name), ['clipboard.write']);
    assert.ok(state.clipboardWrites[0].includes('surface: "gui"'));
    assert.ok(state.clipboardWrites[0].includes('model: "swe-2-1-medium"'));
    assert.ok(state.clipboardWrites[0].includes('effort: "xhigh"'));
    assert.ok(nodes.some(node => node.type === 'alert' && node.props.title === 'Manual GUI prompt copied'));
    assert.ok(nodes.some(node => typeof node.props.children === 'string' && node.props.children.includes('older Octopus host without agents.launchOnSurface')));
    assert.ok(nodes.some(node => typeof node.props.children === 'string' && node.props.children.includes('swe-2-1-medium') && node.props.children.includes('select effort "xhigh"')));
    assert.ok(invalidations.length > 0);
  } finally {
    delete globalThis.__pstackLegacyState;
    delete globalThis.__pstackLegacyUi;
  }
});
