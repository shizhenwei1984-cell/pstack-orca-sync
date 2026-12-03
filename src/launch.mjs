import { coordinatorLaunchOptions, normalizeSettings } from './config.mjs';

export const GUI_SURFACE = 'gui';

export function coordinatorLaunchPlan(settings, prompt) {
  const normalized = normalizeSettings(settings);
  return {
    agentId: normalized.coordinatorAgent,
    surface: GUI_SURFACE,
    options: {
      surface: GUI_SURFACE,
      ...coordinatorLaunchOptions(normalized, prompt),
    },
  };
}

export function surfaceLaunchSupported(agentsApi) {
  return !!(agentsApi && typeof agentsApi.launchOnSurface === 'function');
}

export function manualCoordinatorInstructions(plan) {
  const effort = plan.options.effort ? `select effort "${plan.options.effort}"` : 'leave effort unset because the configured value is empty';
  return `Manual GUI path for an older Octopus host without agents.launchOnSurface: open a new GUI (ACP) agent session for "${plan.agentId}" in this local Octopus project, select model "${plan.options.model}", ${effort}, paste the prepared prompt as the first message, and keep the session in GUI. If the session starts in default Ask mode and rejects collaboration MCP calls with readOnlyHint, switch that session's mode control (for example to Code / accept-edits) or approve the tool call; do not auto-enable bypass. Do not use a terminal: legacy agents.launch cannot reliably request a GUI surface, and a terminal coordinator cannot reliably report through octopus-collab.`;
}
