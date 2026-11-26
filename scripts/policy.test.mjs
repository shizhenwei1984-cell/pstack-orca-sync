import assert from 'node:assert/strict'
import { existsSync, readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'
import test from 'node:test'
import { fileURLToPath } from 'node:url'

const ROOT = fileURLToPath(new URL('..', import.meta.url))

function walk(dir) {
  return readdirSync(dir).flatMap((name) => {
    if (name === '.DS_Store' || name === '__pycache__') return []
    const path = join(dir, name)
    return statSync(path).isDirectory() ? walk(path) : [path]
  })
}

test('adapter overlays match tree copies byte for byte', () => {
  assert.equal(
    readFileSync(join(ROOT, 'adapter', 'orca.md'), 'utf8'),
    readFileSync(join(ROOT, 'tree', 'docs', 'harness', 'orca.md'), 'utf8'),
  )
  assert.equal(
    readFileSync(join(ROOT, 'adapter', 'enhancements.md'), 'utf8'),
    readFileSync(join(ROOT, 'tree', 'docs', 'harness', 'enhancements.md'), 'utf8'),
  )
  const overlayDir = join(ROOT, 'adapter', 'poteto-mode')
  const overlayFiles = walk(overlayDir)
  assert.ok(overlayFiles.length >= 6, 'expected poteto-mode overlay scripts and references')
  for (const source of overlayFiles) {
    const rel = relative(overlayDir, source)
    const target = join(ROOT, 'tree', 'skills', 'poteto-mode', rel)
    assert.ok(existsSync(target), `missing tree copy for ${rel}`)
    assert.deepEqual(readFileSync(source), readFileSync(target), `tree copy drifted for ${rel}`)
  }
})

test('adapter/orca.md covers every Cursor term required by scripts/build-tree.mjs', () => {
  const buildScript = readFileSync(join(ROOT, 'scripts', 'build-tree.mjs'), 'utf8')
  const adapter = readFileSync(join(ROOT, 'adapter', 'orca.md'), 'utf8')
  const keys = [...buildScript.matchAll(/\{\s*key:\s*(["'`])(.+?)\1\s*,/g)].map((m) => m[2])
  assert.ok(keys.length >= 25, 'expected build-tree TERMS keys')
  for (const key of keys) {
    assert.ok(adapter.includes(key), `adapter/orca.md is missing TERMS key: ${key}`)
  }
  assert.ok(adapter.includes('Run another pstack skill'))
})

test('fork model defaults and policy invariants are present', () => {
  const models = readFileSync(join(ROOT, 'adapter', 'pstack-models.md'), 'utf8')
  const adapter = readFileSync(join(ROOT, 'adapter', 'orca.md'), 'utf8')
  const enhancements = readFileSync(join(ROOT, 'adapter', 'enhancements.md'), 'utf8')

  for (const line of [
    'delegate-external-docs: true',
    'explore: cursor composer-2.5',
    'generalPurpose: cursor composer-2.5',
    'judgment: antigravity gemini-4-neon-xhigh',
    'prose: antigravity gemini-4-hydrogen-high',
    'e2e: antigravity gemini-4-neon-high',
    'arena runners: codex gpt-6.2-astra high, antigravity gemini-4-neon-xhigh',
    'arena cross-judge pool: codex gpt-6.2-astra high, antigravity gemini-4-neon-xhigh',
    'interrogate reviewers: codex gpt-6.2-astra high, antigravity gemini-4-neon-xhigh',
    'comment-review: antigravity gemini-4-hydrogen-medium',
  ]) {
    assert.ok(models.includes(line), `adapter/pstack-models.md missing: ${line}`)
  }

  for (const phrase of [
    'enhancements.md',
    'Observed-Red TDD',
    'delegate-external-docs',
    'Git delivery stays with the coordinator',
    'comment-review',
    'Parent review',
    'Interrogate working-tree copy',
    '<project>/.pstack-models.md',
  ]) {
    assert.ok(adapter.includes(phrase), `adapter/orca.md missing: ${phrase}`)
  }

  for (const phrase of [
    'Observed-Red TDD',
    'executed',
    'independent_recheck',
    'historical_secondary',
    'Recipient review',
    'CI handoff',
    'task_evidence.py',
    'guarded_document.py',
    'validation-evidence.py',
  ]) {
    assert.ok(enhancements.includes(phrase), `adapter/enhancements.md missing: ${phrase}`)
  }
})

test('every build-time rewrite in adapter/rewrites.json is applied to tree/', () => {
  const rewrites = JSON.parse(readFileSync(join(ROOT, 'adapter', 'rewrites.json'), 'utf8'))
  assert.ok(Array.isArray(rewrites) && rewrites.length >= 14, 'expected strong-binding rewrites')
  for (const [index, entry] of rewrites.entries()) {
    assert.ok(entry.file && entry.find && entry.replace, `rewrite #${index + 1} missing required fields`)
    const target = join(ROOT, 'tree', entry.file)
    assert.ok(existsSync(target), `missing rewrite target tree/${entry.file}`)
    const text = readFileSync(target, 'utf8')
    assert.ok(text.includes(entry.replace), `rewrite #${index + 1} (${entry.file}) not applied in tree/`)
    if (!entry.replace.includes(entry.find)) {
      assert.ok(!text.includes(entry.find), `rewrite #${index + 1} (${entry.file}) still has unreplaced find text`)
    }
  }
})
