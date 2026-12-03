import {
  agents,
  clipboard,
  commands,
  config,
  fs,
  path,
  permissions,
  projects,
  ui,
  views,
  workspace,
} from 'octopus';

import {
  OPEN_COMMAND_ID,
  VIEW_ID,
  clampWorkerCount,
  normalizeSettings,
  readSettings,
} from './config.mjs';
import { coordinatorLaunchPlan, manualCoordinatorInstructions, surfaceLaunchSupported } from './launch.mjs';
import { projectLocationBlocker } from './project-location.mjs';
import { buildCoordinatorPrompt } from './prompt.mjs';

const SHAPES = Object.freeze([
  { value: 'coverage', label: 'Coverage', description: 'Partition the objective into separate slices.' },
  { value: 'race', label: 'Race', description: 'Give workers the same brief and select by the declared rule.' },
  { value: 'mixed', label: 'Mixed', description: 'Combine coverage slices with one or more race arms.' },
]);

function validShape(value) {
  return SHAPES.some(option => option.value === value) ? value : 'coverage';
}

function packageFile(ctx, ...parts) {
  return path.join(ctx.pluginPath, ...parts);
}

function openSwarmView(ctx, view) {
  const initialSettings = readSettings(config);
  const restored = view.state && typeof view.state === 'object' ? view.state : {};
  let objective = typeof restored.objective === 'string' ? restored.objective : '';
  let workerCount = clampWorkerCount(restored.workerCount ?? initialSettings.workerCount);
  let shape = validShape(restored.shape);
  let status = null;
  let preparing = false;
  let manualPrompt = null;
  let manualInstructions = null;

  const invalidate = () => view.invalidate();
  const setStatus = (kind, title, text) => {
    status = { kind, title, text };
    invalidate();
  };
  const clearPrepared = () => {
    manualPrompt = null;
    manualInstructions = null;
  };

  async function prepare() {
    if (preparing) return;
    const cleanObjective = objective.trim();
    if (!cleanObjective) {
      clearPrepared();
      setStatus('warning', 'Objective required', 'Enter an objective before preparing a swarm coordinator prompt.');
      return;
    }
    const currentProject = projects.current;
    if (!currentProject) {
      clearPrepared();
      setStatus('warning', 'No project is open', 'Open a local project in Octopus before preparing a swarm coordinator prompt.');
      return;
    }
    const locationBlocker = projectLocationBlocker(currentProject);
    if (locationBlocker) {
      clearPrepared();
      setStatus('danger', 'Nonlocal project blocked', locationBlocker);
      return;
    }

    preparing = true;
    const canSurfaceLaunch = surfaceLaunchSupported(agents);
    setStatus(
      'info',
      canSurfaceLaunch ? 'Preparing GUI coordinator launch' : 'Preparing manual GUI prompt',
      canSurfaceLaunch
        ? 'Reading the bundled pstack skill and building the coordinator prompt before requesting launch permission.'
        : 'Reading the bundled pstack skill and building the coordinator prompt. This older host path does not launch an agent.',
    );
    try {
      const skillText = await fs.readText(packageFile(ctx, 'tree', 'skills', 'swarm', 'SKILL.md'));
      const versionText = await fs.readText(packageFile(ctx, 'tree', 'VERSION'));
      const settings = normalizeSettings(readSettings(config));
      const prompt = buildCoordinatorPrompt({
        objective: cleanObjective,
        shape,
        workerCount,
        settings,
        skillText,
        versionText,
      });
      const plan = coordinatorLaunchPlan(settings, prompt);
      const instructions = manualCoordinatorInstructions(plan);

      if (canSurfaceLaunch) {
        let launchGranted = permissions.has('agents.launch');
        if (!launchGranted) {
          launchGranted = await permissions.request(
            'agents.launch',
            'pstack Swarm launches one GUI coordinator agent only after you press the launch button in a verified local project. It never uses a terminal or the legacy agents.launch API.',
          );
        }
        if (!launchGranted) {
          manualPrompt = prompt;
          manualInstructions = instructions;
          setStatus('warning', 'Launch permission not granted', 'Automatic GUI launch was not attempted and the clipboard was not touched. Use the rendered prompt with the manual GUI instructions below.');
          return;
        }

        try {
          const itemId = await agents.launchOnSurface(plan.agentId, plan.options);
          clearPrepared();
          const modelSummary = plan.options.effort
            ? `model "${plan.options.model}" and effort "${plan.options.effort}"`
            : `model "${plan.options.model}"`;
          setStatus('success', 'GUI coordinator launched', `Launched "${plan.agentId}" on the GUI surface as item id ${String(itemId)} with ${modelSummary}. No clipboard copy was made.`);
        } catch (error) {
          manualPrompt = prompt;
          manualInstructions = instructions;
          const detail = String(error && error.message !== undefined ? error.message : error);
          const sentence = /[.!?]$/.test(detail) ? detail : `${detail}.`;
          setStatus('danger', 'GUI coordinator launch failed', `${sentence} No retry or legacy agents.launch fallback was attempted, so this click made no duplicate launch attempt. The recovery prompt and manual GUI instructions are shown below.`);
        }
        return;
      }

      let copied = false;
      let copyProblem = '';
      try {
        let clipboardGranted = permissions.has('clipboard.write');
        if (!clipboardGranted) {
          clipboardGranted = await permissions.request(
            'clipboard.write',
            'pstack Swarm copies the prepared coordinator prompt to the clipboard only after you press the prepare button. This older Octopus host cannot launch it automatically because agents.launchOnSurface is unavailable.',
          );
        }
        if (clipboardGranted) {
          await clipboard.writeText(prompt);
          copied = true;
        } else {
          copyProblem = 'Clipboard permission was not granted; copy the prompt from the view instead.';
        }
      } catch (error) {
        copyProblem = `Clipboard copy unavailable (${String(error && error.message !== undefined ? error.message : error)}); copy the prompt from the view instead.`;
      }

      manualPrompt = prompt;
      manualInstructions = instructions;
      setStatus(
        copied ? 'success' : 'warning',
        copied ? 'Manual GUI prompt copied' : 'Manual GUI prompt ready',
        `${instructions} ${copied ? 'The prompt is on the clipboard.' : copyProblem}`.trim(),
      );
    } catch (error) {
      clearPrepared();
      setStatus('danger', 'Preparation failed', String(error && error.message !== undefined ? error.message : error));
    } finally {
      preparing = false;
      invalidate();
    }
  }

  return {
    render() {
      const canSurfaceLaunch = surfaceLaunchSupported(agents);
      const children = [
        ui.text('pstack Swarm', { variant: 'title' }),
        ui.text(canSurfaceLaunch
          ? 'Prepare one coordinator prompt from an explicit click, then launch it as a GUI (ACP) coordinator in a verified local project through agents.launchOnSurface. Older Octopus hosts without that binding use a copyable manual GUI prompt.'
          : 'Prepare one coordinator prompt from an explicit click. This older Octopus host does not expose agents.launchOnSurface, so the plugin copies or renders the prompt for a manual GUI (ACP) coordinator session and never launches an agent.', { variant: 'caption' }),
        ui.textarea({
          key: 'objective',
          label: 'Objective',
          placeholder: 'What should the swarm accomplish?',
          rows: 7,
          value: objective,
          error: status && status.title === 'Objective required' ? status.text : undefined,
          onChange: value => {
            objective = String(value ?? '');
            clearPrepared();
            if (status && status.title === 'Objective required') {
              status = null;
            }
            invalidate();
          },
        }),
        ui.grid({ columns: 2, gap: 2 }, [
          ui.numberField({
            key: 'workers',
            label: 'Workers (1-4)',
            min: 1,
            max: 4,
            step: 1,
            value: workerCount,
            onChange: value => {
              workerCount = clampWorkerCount(value);
              clearPrepared();
              invalidate();
            },
          }),
          ui.select({
            key: 'shape',
            label: 'Shape',
            value: shape,
            options: SHAPES,
            onChange: value => {
              shape = validShape(value);
              clearPrepared();
              invalidate();
            },
          }),
        ]),
        ui.button({
          key: 'launch',
          label: preparing ? 'Preparing…' : (canSurfaceLaunch ? 'Launch GUI coordinator' : 'Prepare manual GUI coordinator'),
          variant: 'primary',
          loading: preparing,
          onClick: () => prepare(),
        }),
      ];
      if (status) {
        children.push(ui.alert({ kind: status.kind, title: status.title, description: status.text }));
      }
      if (manualPrompt) {
        children.push(ui.text('Manual coordinator prompt', { variant: 'title' }));
        if (manualInstructions) children.push(ui.text(manualInstructions, { variant: 'caption' }));
        children.push(ui.code(manualPrompt, { language: 'markdown' }));
      }
      children.push(ui.text(`Configured coordinator and workers can be changed in Settings → Plugins → pstack Swarm. Current default worker count: ${initialSettings.workerCount}. ${canSurfaceLaunch ? 'An explicit click can launch one GUI coordinator; activation and rendering never launch one.' : 'This host cannot launch through the plugin; no agent is launched by this view.'}`, { variant: 'caption' }));
      return ui.scroll({ padding: 3 }, ui.column({ gap: 3 }, children));
    },
    getState: () => ({ objective, workerCount, shape }),
  };
}

export function activate(ctx) {
  ctx.subscriptions.push(views.register(VIEW_ID, {
    open: view => openSwarmView(ctx, view),
  }));
  ctx.subscriptions.push(commands.register(OPEN_COMMAND_ID, () => workspace.openView(VIEW_ID)));
}
