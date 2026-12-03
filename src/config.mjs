export const PLUGIN_ID = 'shizhenwei1984-cell.pstack';
export const VIEW_ID = `${PLUGIN_ID}.swarm`;
export const OPEN_COMMAND_ID = `${PLUGIN_ID}.openSwarm`;

export const SETTING_KEYS = Object.freeze({
  coordinatorAgent: `${PLUGIN_ID}.coordinatorAgent`,
  coordinatorModel: `${PLUGIN_ID}.coordinatorModel`,
  coordinatorEffort: `${PLUGIN_ID}.coordinatorEffort`,
  workerAgent: `${PLUGIN_ID}.workerAgent`,
  workerModel: `${PLUGIN_ID}.workerModel`,
  workerEffort: `${PLUGIN_ID}.workerEffort`,
  workerCount: `${PLUGIN_ID}.workerCount`,
  workerIsolation: `${PLUGIN_ID}.workerIsolation`,
});

export const DEVIN_SWE_2_1_ACP_MODEL = 'swe-2-1-medium';

const DEVIN_SWE_2_1_COMPOUND_EFFORTS = Object.freeze({
  'swe-2-1-low': 'low',
  'swe-2-1-high': 'high',
  'swe-2-1-xhigh': 'xhigh',
  'swe-2-1-max': 'max',
});

export const DEFAULT_SETTINGS = Object.freeze({
  coordinatorAgent: 'devin',
  coordinatorModel: DEVIN_SWE_2_1_ACP_MODEL,
  coordinatorEffort: 'xhigh',
  workerAgent: 'devin',
  workerModel: DEVIN_SWE_2_1_ACP_MODEL,
  workerEffort: 'xhigh',
  workerCount: 3,
  workerIsolation: 'worktree',
});

export const WORKER_ISOLATIONS = Object.freeze(['worktree', 'shared', 'read_only']);

export function clampWorkerCount(value) {
  const number = Number(value);
  if (!Number.isFinite(number)) return DEFAULT_SETTINGS.workerCount;
  return Math.min(4, Math.max(1, Math.round(number)));
}

function text(value, fallback) {
  if (typeof value !== 'string') return fallback;
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : fallback;
}

function resolveRoleModelAndEffort(agent, rawModel, rawEffort, defaultModel, defaultEffort) {
  let model = text(rawModel, defaultModel);
  const isDevin = agent.toLowerCase() === 'devin';

  let effort;
  if (rawEffort === undefined || rawEffort === null) {
    effort = isDevin && model.toLowerCase() === DEVIN_SWE_2_1_ACP_MODEL ? defaultEffort : '';
  } else if (typeof rawEffort === 'string') {
    effort = rawEffort.trim();
  } else {
    effort = '';
  }

  if (isDevin) {
    const compoundEffort = DEVIN_SWE_2_1_COMPOUND_EFFORTS[model.toLowerCase()];
    if (compoundEffort) {
      model = DEVIN_SWE_2_1_ACP_MODEL;
      if (effort.length === 0) effort = compoundEffort;
    }
  }

  return { model, effort };
}

export function normalizeSettings(raw = {}) {
  const source = raw && typeof raw === 'object' ? raw : {};
  const isolation = text(source.workerIsolation, DEFAULT_SETTINGS.workerIsolation);
  const coordinatorAgent = text(source.coordinatorAgent, DEFAULT_SETTINGS.coordinatorAgent);
  const workerAgent = text(source.workerAgent, DEFAULT_SETTINGS.workerAgent);
  const coordinator = resolveRoleModelAndEffort(
    coordinatorAgent,
    source.coordinatorModel,
    source.coordinatorEffort,
    DEFAULT_SETTINGS.coordinatorModel,
    DEFAULT_SETTINGS.coordinatorEffort,
  );
  const worker = resolveRoleModelAndEffort(
    workerAgent,
    source.workerModel,
    source.workerEffort,
    DEFAULT_SETTINGS.workerModel,
    DEFAULT_SETTINGS.workerEffort,
  );
  return {
    coordinatorAgent,
    coordinatorModel: coordinator.model,
    coordinatorEffort: coordinator.effort,
    workerAgent,
    workerModel: worker.model,
    workerEffort: worker.effort,
    workerCount: clampWorkerCount(source.workerCount ?? DEFAULT_SETTINGS.workerCount),
    workerIsolation: WORKER_ISOLATIONS.includes(isolation) ? isolation : DEFAULT_SETTINGS.workerIsolation,
  };
}

export function readSettings(configApi) {
  const raw = {};
  for (const [name, key] of Object.entries(SETTING_KEYS)) raw[name] = configApi.get(key);
  return normalizeSettings(raw);
}

export function coordinatorLaunchOptions(settings, prompt) {
  const normalized = normalizeSettings(settings);
  const options = {
    model: normalized.coordinatorModel,
    prompt: String(prompt),
  };
  if (normalized.coordinatorEffort.length > 0) options.effort = normalized.coordinatorEffort;
  return options;
}
