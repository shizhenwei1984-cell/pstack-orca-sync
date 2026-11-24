import { install, refreshInstalled, status, summarize, uninstall } from './skill-placement.mjs'

const actions = { install, status, uninstall }

export default async function activate(orca) {
  async function showVersion() {
    try {
      const installed = status().version?.split('\n')[0]
      await orca.host.call('statusBar.update', {
        id: 'pstack-sync-version',
        text: installed ?? 'pstack Sync',
        tooltip: installed ?? 'pstack Sync: run Install or update to install skills',
      })
    } catch (error) {
      orca.log(String(error))
    }
  }

  for (const [name, run] of Object.entries(actions)) {
    const handler = async (input) => {
      const result = run({ dryRun: input?.dryRun === true })
      await showVersion()
      return summarize(result)
    }
    orca.commands.register(`pstack-sync.${name}`, handler)
    orca.panels.handle(name, handler)
  }

  try {
    const result = refreshInstalled()
    if (result) orca.log(summarize(result))
  } catch (error) {
    orca.log(`pstack update failed: ${error.message}`)
  }
  await showVersion()
}
