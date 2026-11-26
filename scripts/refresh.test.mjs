import assert from 'node:assert/strict'
import { cpSync, existsSync, mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import test from 'node:test'
import { install, refreshInstalled, status, uninstall } from '../skill-placement.mjs'

test('automatically refreshes an existing install and preserves model and custom skill files', () => {
  const root = mkdtempSync(join(tmpdir(), 'pstack-sync-test-'))
  const home = join(root, 'home')
  const workspace = join(root, 'bundle')
  mkdirSync(join(home, '.codex'), { recursive: true })
  cpSync(new URL('../tree', import.meta.url), workspace, { recursive: true })

  const options = { home, tree: workspace }
  const installed = join(home, '.pstack-orca-sync')
  assert.equal(refreshInstalled(options), null)
  assert.equal(existsSync(installed), false)

  const skills = join(home, '.agents', 'skills')
  const custom = join(skills, 'tdd', 'SKILL.md')
  mkdirSync(join(skills, 'tdd'), { recursive: true })
  writeFileSync(custom, 'existing user skill\n')
  const retired = join(workspace, 'skills', 'old-skill')
  mkdirSync(retired)
  writeFileSync(join(retired, 'SKILL.md'), '---\nname: old-skill\n---\n')
  install(options)
  assert.ok(existsSync(join(skills, 'old-skill', 'SKILL.md')))
  assert.equal(refreshInstalled(options), null)

  const preferences = join(installed, 'pstack-models.md')
  const bundledDefaults = readFileSync(new URL('../adapter/pstack-models.md', import.meta.url), 'utf8')
  assert.equal(readFileSync(preferences, 'utf8'), bundledDefaults)
  writeFileSync(preferences, 'test model preferences\n')
  const newer = join(root, 'next-bundle')
  cpSync(new URL('../tree', import.meta.url), newer, { recursive: true })
  const version = join(newer, 'VERSION')
  const updatedVersion = readFileSync(version, 'utf8').replace(/^pstack .+/, 'pstack 99.0.0')
  writeFileSync(version, updatedVersion)

  assert.ok(refreshInstalled({ home, tree: newer }))
  assert.equal(status({ home }).version, updatedVersion.trim())
  assert.equal(readFileSync(preferences, 'utf8'), 'test model preferences\n')
  assert.equal(readFileSync(custom, 'utf8'), 'existing user skill\n')
  assert.equal(existsSync(join(skills, 'old-skill', 'SKILL.md')), false)

  uninstall({ home, tree: newer })
  assert.equal(refreshInstalled({ home, tree: newer }), null)
  assert.equal(readFileSync(preferences, 'utf8'), 'test model preferences\n')
  assert.equal(readFileSync(custom, 'utf8'), 'existing user skill\n')
})

test('dry-run does not seed default models and reinstall preserves edited models', () => {
  const root = mkdtempSync(join(tmpdir(), 'pstack-sync-models-test-'))
  const home = join(root, 'home')
  mkdirSync(join(home, '.gemini'), { recursive: true })

  const dry = install({ home, dryRun: true })
  assert.equal(dry.seededModels, true)
  const modelsPath = join(home, '.pstack-orca-sync', 'pstack-models.md')
  assert.equal(existsSync(modelsPath), false)

  const first = install({ home })
  assert.equal(first.seededModels, true)
  const bundledDefaults = readFileSync(new URL('../adapter/pstack-models.md', import.meta.url), 'utf8')
  assert.equal(readFileSync(modelsPath, 'utf8'), bundledDefaults)

  writeFileSync(modelsPath, '# custom override\n')
  const second = install({ home })
  assert.equal(second.seededModels, false)
  assert.equal(readFileSync(modelsPath, 'utf8'), '# custom override\n')
})
