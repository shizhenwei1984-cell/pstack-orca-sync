using System.IO.Pipes;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Nodes;
using System.Text.RegularExpressions;
using Octopus.Acp.Dialects;
using Octopus.Acp.Protocol;
using Octopus.Acp.Transport;
using Octopus.Agents;
using Octopus.Core.Agents;
using Octopus.Core.Plugins;
using Octopus.FileSystem;
using Octopus.Platform;
using Octopus.Plugins;
using Octopus.Plugins.Catalog;
using Octopus.Plugins.Jaunt.Tests;
using Octopus.Plugins.Packages;
using Octopus.Plugins.Runtime;
using Octopus.Plugins.Runtime.Modules;
using Octopus.Plugins.Security;

namespace PstackOctopusRuntimeValidation;

public static class Program
{
    private const string PluginId = "shizhenwei1984-cell.pstack";
    private const string ViewId = PluginId + ".swarm";
    private const string InstanceId = "runtime-validation-view";

    public static async Task<int> Main(string[] args)
    {
        if (args.Length < 3)
        {
            Console.Error.WriteLine("usage: validation <package.octoplugin> <evidence-dir> <devin-acp-preflight.json>");
            return 2;
        }
        var packagePath = Path.GetFullPath(args[0]);
        var evidenceDir = Path.GetFullPath(args[1]);
        var preflightPath = Path.GetFullPath(args[2]);
        var lines = new List<string>();
        var result = new JsonObject
        {
            ["kind"] = "octopus-plugin-runtime-validation",
            ["package"] = packagePath,
            ["preflightEvidence"] = preflightPath,
            ["ok"] = false,
        };
        try
        {
            await RunAsync(packagePath, preflightPath, lines, result).ConfigureAwait(false);
            result["ok"] = true;
            lines.Add("RESULT: PASS");
        }
        catch (Exception e)
        {
            result["error"] = e.ToString();
            lines.Add("RESULT: FAIL");
            lines.Add(e.ToString());
        }

        Directory.CreateDirectory(evidenceDir);
        var json = result.ToJsonString(new JsonSerializerOptions { WriteIndented = true }) + "\n";
        await File.WriteAllTextAsync(Path.Combine(evidenceDir, "runtime-validation.json"), json).ConfigureAwait(false);
        await File.WriteAllTextAsync(Path.Combine(evidenceDir, "runtime-validation.log"), string.Join('\n', lines) + "\n").ConfigureAwait(false);
        foreach (var line in lines) Console.WriteLine(line);
        return result["ok"]?.GetValue<bool>() == true ? 0 : 1;
    }

    private static async Task RunAsync(string packagePath, string preflightPath, List<string> lines, JsonObject result)
    {
        var preflightSpec = DevinPreflightFixtureSpec.Load(preflightPath);
        lines.Add($"loaded preserved Devin ACP preflight options: {preflightSpec.ModelOptionValues.Count} models, {preflightSpec.ThoughtLevelOptionValues.Count} thought_levels");

        await using var harness = new Harness();
        var consent = new FixedConsent(answer: true);
        var projectDirectory = Path.Combine("/tmp", "pstack-octopus-validation", "runtime-fixture-project");
        Directory.CreateDirectory(projectDirectory);
        var projects = new FixtureProject(projectDirectory);
        var fake = new FakeHostModule(projects);
        harness.Consent = consent;
        harness.ExtraModules.Add(fake);
        var fsCatalog = new PluginCatalog(harness.Paths, harness.State, PluginHostInfo.Current(new SemanticVersion(1, 0, 0)), new PluginCatalogOptions());
        harness.ExtraModules.Add(new FsModule(new FileAccessService(), new PluginAccessPolicy(), new NoTrashService(), harness.Paths, harness,
            projects, new NoAgents(), fsCatalog));

        var installer = new PluginInstaller(harness.Paths);
        var staged = installer.Stage(packagePath);
        if (!staged.Result.IsValid || staged.Manifest is null)
        {
            throw new InvalidOperationException("staged manifest is invalid: " + string.Join("; ", staged.Result.Issues.Select(i => i.ToString())));
        }
        var installedRoot = installer.Install(staged);
        var version = staged.Manifest.Version;
        lines.Add($"staged and installed {staged.Manifest.Id} {version} into disposable {installedRoot}");
        result["installedRootDisposable"] = installedRoot;
        result["manifestValid"] = true;
        result["manifestIssueCount"] = staged.Result.Issues.Count;

        harness.State.Update(d => d.Plugins[PluginId] = new PluginRecord
        {
            Enabled = true,
            Source = PluginSource.File,
            Version = version,
            InstalledAt = DateTimeOffset.Now,
        });

        var manager = await harness.StartAsync().ConfigureAwait(false);
        var host = manager.Find(PluginId) ?? throw new InvalidOperationException("plugin host was not catalogued");
        Check(host.State == PluginHostState.Inactive, $"host starts inactive, not {host.State}");
        Check(host.Manifest.Activation.Count == 0, "manifest has no activation events");
        Check(fake.LegacyLaunches.Count == 0, "no legacy agents.launch before activation");
        Check(fake.SurfaceLaunchCalls.Count == 0, "no agents.launchOnSurface before activation");
        lines.Add("start/enable check: host inactive, no activation events, no launch");

        string? openedJson = null;
        manager.ViewOpener = async (pluginHost, contribution, _) =>
        {
            var active = await manager.EnsureActiveAsync(pluginHost.Id).ConfigureAwait(false)
                ?? throw new InvalidOperationException("plugin did not activate for the view");
            openedJson = await active.InvokeAsync("view.open", Args(
                "view",
                contribution.Id,
                new JsonObject { ["instanceId"] = InstanceId })).ConfigureAwait(false);
        };
        await manager.ExecuteCommandAsync(ViewId + ".open").ConfigureAwait(false);
        Check(openedJson is not null, "view.open returned a tree");
        Check(fake.LegacyLaunches.Count == 0, "no legacy agents.launch on activation or initial render");
        Check(fake.SurfaceLaunchCalls.Count == 0, "no agents.launchOnSurface on activation or initial render");
        Check(fake.ClipboardWrites.Count == 0, "no clipboard write on activation or initial render");
        Check(consent.Asked.Count == 0, "permission was not requested during activation or initial render");
        lines.Add("activation/render check: launcher view rendered without launching or asking permission");

        var opened = JsonNode.Parse(openedJson!) ?? throw new InvalidOperationException("view.open returned invalid JSON");
        var tree = opened["tree"] ?? throw new InvalidOperationException("view.open result has no tree");
        var objectiveNode = FindNode(tree, "Textarea", "objective") ?? throw new InvalidOperationException("objective textarea missing");
        var workersNode = FindNode(tree, "NumberField", "workers") ?? throw new InvalidOperationException("workers field missing");
        var shapeNode = FindNode(tree, "Select", "shape") ?? throw new InvalidOperationException("shape select missing");
        var launchNode = FindNode(tree, "Button", "launch") ?? throw new InvalidOperationException("launch button missing");
        Check(GetText(launchNode, "label") == "Launch GUI coordinator", "launch button has the surface-aware label");

        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);
        Check(fake.LegacyLaunches.Count == 0, "empty objective is validated locally without legacy launch");
        Check(fake.SurfaceLaunchCalls.Count == 0, "empty objective is validated locally without surface launch");
        Check(fake.ClipboardWrites.Count == 0, "empty objective does not write the clipboard");
        Check(consent.Asked.Count == 0, "empty objective does not request permission");
        lines.Add("empty objective check: no permission request and no launch");

        await host.InvokeAsync("view.event", Args(InstanceId, Handler(objectiveNode), new JsonArray(JsonValue.Create("Validate the runtime harness fixture objective")))).ConfigureAwait(false);
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(workersNode), new JsonArray(JsonValue.Create(2)))).ConfigureAwait(false);
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(shapeNode), new JsonArray(JsonValue.Create("mixed")))).ConfigureAwait(false);

        projects.UseRemoteProject();
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);
        var remoteRendered = RenderedTexts(harness).ToList();
        lines.Add("rendered after remote click: " + string.Join(" | ", remoteRendered.Take(12)));
        Check(fake.LegacyLaunches.Count == 0, $"remote project must not use legacy agents.launch, saw {fake.LegacyLaunches.Count}");
        Check(fake.SurfaceLaunchCalls.Count == 0, $"remote project must not use agents.launchOnSurface, saw {fake.SurfaceLaunchCalls.Count}");
        Check(fake.ClipboardWrites.Count == 0, $"remote project must not write the clipboard, saw {fake.ClipboardWrites.Count}");
        Check(consent.Asked.Count == 0, $"remote project must be blocked before permission requests, saw {consent.Asked.Count}");
        Check(remoteRendered.Any(text => text.Contains("Nonlocal project blocked", StringComparison.Ordinal)), "remote project blocker status is rendered");
        lines.Add("remote guard check: blocker rendered before permission, clipboard, or launch");

        projects.UseLocalProject();
        fake.FailNextSurfaceLaunch = true;
        var failureCallsBefore = fake.SurfaceLaunchCalls.Count;
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);

        var failureRendered = RenderedTexts(harness).ToList();
        lines.Add("rendered after injected launch error: " + string.Join(" | ", failureRendered.Take(12)));
        var injectedErrorAttempts = fake.SurfaceLaunchCalls.Count - failureCallsBefore;
        Check(injectedErrorAttempts == 1, $"injected endpoint error must come from exactly one in-click surface launch attempt, saw {injectedErrorAttempts}");
        Check(fake.LegacyLaunches.Count == 0, $"endpoint error must not fall back to legacy agents.launch, saw {fake.LegacyLaunches.Count}");
        Check(fake.ClipboardWrites.Count == 0, $"endpoint error must not write the clipboard on the capable path, saw {fake.ClipboardWrites.Count}");
        Check(consent.Asked.Count == 1, $"expected one agents.launch permission request, saw {consent.Asked.Count}");
        Check(consent.Asked[0].StartsWith("agents.launch:", StringComparison.Ordinal), "permission request is agents.launch with a reason");
        Check(failureRendered.Any(text => text.Contains("GUI coordinator launch failed", StringComparison.Ordinal)), "launch failure status is rendered");
        Check(failureRendered.Any(text => text.Contains("No retry or legacy agents.launch fallback was attempted", StringComparison.Ordinal)), "launch failure states that no retry or legacy fallback was attempted");
        Check(failureRendered.Any(text => text.Contains("Manual GUI path", StringComparison.Ordinal) && text.Contains("GUI (ACP)", StringComparison.Ordinal)), "launch failure renders manual GUI recovery instructions");
        lines.Add("error check: injected endpoint error produced one attempt, no retry, no legacy fallback, and no clipboard write");

        // Default local launch check
        var successCallsBefore = fake.SurfaceLaunchCalls.Count;
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);

        var rendered = RenderedTexts(harness).ToList();
        lines.Add("rendered after successful local click: " + string.Join(" | ", rendered.Take(12)));
        foreach (var entry in host.Log.TakeLast(8)) lines.Add($"plugin log {entry.Level}: {entry.Text}");
        var successfulClickCalls = fake.SurfaceLaunchCalls.Count - successCallsBefore;
        Check(successfulClickCalls == 1, $"successful local click must make exactly one surface launch call, saw {successfulClickCalls}");
        Check(fake.LegacyLaunches.Count == 0, $"expected zero legacy agents.launch calls, saw {fake.LegacyLaunches.Count}; rendered: {string.Join(" | ", rendered.Take(12))}");
        Check(consent.Asked.Count == 1, $"expected the agents.launch permission to be reused without a second request, saw {consent.Asked.Count}");
        Check(consent.Asked.All(entry => entry.StartsWith("agents.launch:", StringComparison.Ordinal)), "no clipboard permission is requested on the capable path");
        Check(fake.ClipboardWrites.Count == 0, $"expected zero clipboard writes on the capable path, saw {fake.ClipboardWrites.Count}");
        Check(rendered.Any(text => text.Contains("GUI coordinator launched", StringComparison.Ordinal)), "launched status is rendered");
        Check(rendered.Any(text => text.Contains(FakeHostModule.LaunchedItemId, StringComparison.Ordinal)), "launched status includes the returned item id");

        var launchArgs = fake.SurfaceLaunchCalls[^1];
        var launchModel = launchArgs["model"]?.GetValue<string>();
        var launchEffort = launchArgs["effort"]?.GetValue<string>();
        var launchAgent = launchArgs["agentId"]?.GetValue<string>();
        var launchSurface = launchArgs["surface"]?.GetValue<string>();
        var prompt = launchArgs["prompt"]?.GetValue<string>() ?? throw new InvalidOperationException("surface launch prompt missing");
        var promptSha256 = Convert.ToHexString(SHA256.HashData(Encoding.UTF8.GetBytes(prompt))).ToLowerInvariant();

        // Replay the plugin's actual coordinator launch preferences through the real Octopus.Acp AcpSessionRuntime
        // against the Devin-shaped ACP JSON-RPC fixture (seeded from devin-acp-depth-preflight.json).
        var coordinatorAcpFromDefault = await DevinAcpHostFixture.ApplyLaunchPreferencesAsync(
            preflightSpec,
            initialModel: "swe-2-1-medium",
            initialThoughtLevel: "low",
            desiredModel: launchModel,
            desiredEffort: launchEffort).ConfigureAwait(false);
        var coordinatorAcpFromOtherModel = await DevinAcpHostFixture.ApplyLaunchPreferencesAsync(
            preflightSpec,
            initialModel: "adaptive",
            initialThoughtLevel: "low",
            desiredModel: launchModel,
            desiredEffort: launchEffort).ConfigureAwait(false);

        // Negative control: prove the exact old compound-only mapping fails in the same ACP fixture.
        var oldCompoundControl = await DevinAcpHostFixture.ApplyLaunchPreferencesAsync(
            preflightSpec,
            initialModel: "swe-2-1-medium",
            initialThoughtLevel: "low",
            desiredModel: "swe-2-1-xhigh",
            desiredEffort: null).ConfigureAwait(false);
        Check(oldCompoundControl.RejectedModelError is not null && oldCompoundControl.RejectedModelError.Contains("Invalid value 'swe-2-1-xhigh' for config option 'model'", StringComparison.Ordinal),
            $"negative control expected -32602 rejection for swe-2-1-xhigh, got: {oldCompoundControl.RejectedModelError}");
        Check(oldCompoundControl.FinalThoughtLevel == "low", $"negative control must stay at thought_level=low, got {oldCompoundControl.FinalThoughtLevel}");

        // Parse the worker delegation fields from the coordinator prompt and replay them through the same ACP fixture.
        var workerTarget = ExtractPromptField(prompt, "target");
        var workerModel = ExtractPromptField(prompt, "model");
        var workerEffort = ExtractOptionalPromptField(prompt, "effort");
        var workerSurface = ExtractPromptField(prompt, "surface");
        var workerAcpResult = await DevinAcpHostFixture.ApplyLaunchPreferencesAsync(
            preflightSpec,
            initialModel: "swe-2-1-medium",
            initialThoughtLevel: "low",
            desiredModel: workerModel,
            desiredEffort: workerEffort).ConfigureAwait(false);

        result["coordinatorLaunchObserved"] = new JsonObject
        {
            ["agentId"] = launchAgent,
            ["surface"] = launchSurface,
            ["model"] = launchModel,
            ["effort"] = launchEffort,
        };
        result["coordinatorAcpFromDefault"] = coordinatorAcpFromDefault.ToJson();
        result["coordinatorAcpFromOtherModel"] = coordinatorAcpFromOtherModel.ToJson();
        result["workerAcpFromPrompt"] = workerAcpResult.ToJson();
        result["oldCompoundNegativeControl"] = oldCompoundControl.ToJson();

        // Assertions that prove GREEN after the depth mapping fix (and fail RED on the old b04ac95 package):
        Check(launchArgs.Count == 5, $"default surface launch endpoint args must contain exactly agentId/surface/model/effort/prompt, saw keys {string.Join(",", launchArgs.Select(pair => pair.Key))}");
        Check(launchAgent == "devin", $"surface launch agentId must be devin, saw {launchAgent}");
        Check(launchSurface == "gui", $"surface launch surface must be gui, saw {launchSurface}");
        Check(launchModel == "swe-2-1-medium", $"surface launch model must be swe-2-1-medium, saw {launchModel}");
        Check(launchEffort == "xhigh", $"surface launch effort must be xhigh, saw {launchEffort ?? "<null>"}");
        Check(coordinatorAcpFromDefault.RejectedModelError is null, $"coordinator ACP launch (from default) rejected model: {coordinatorAcpFromDefault.RejectedModelError}");
        Check(coordinatorAcpFromDefault.FinalModel == "swe-2-1-medium", $"coordinator ACP final model must be swe-2-1-medium, saw {coordinatorAcpFromDefault.FinalModel}");
        Check(coordinatorAcpFromDefault.FinalThoughtLevel == "xhigh", $"coordinator ACP final thought_level must be xhigh, saw {coordinatorAcpFromDefault.FinalThoughtLevel}");
        Check(coordinatorAcpFromOtherModel.RejectedModelError is null, $"coordinator ACP launch (from adaptive) rejected model: {coordinatorAcpFromOtherModel.RejectedModelError}");
        Check(coordinatorAcpFromOtherModel.FinalModel == "swe-2-1-medium", $"coordinator ACP (from adaptive) final model must be swe-2-1-medium, saw {coordinatorAcpFromOtherModel.FinalModel}");
        Check(coordinatorAcpFromOtherModel.FinalThoughtLevel == "xhigh", $"coordinator ACP (from adaptive) final thought_level must be xhigh, saw {coordinatorAcpFromOtherModel.FinalThoughtLevel}");

        Check(workerTarget == "devin", $"worker prompt target must be devin, saw {workerTarget}");
        Check(workerSurface == "gui", $"worker prompt surface must be gui, saw {workerSurface}");
        Check(workerModel == "swe-2-1-medium", $"worker prompt model must be swe-2-1-medium, saw {workerModel}");
        Check(workerEffort == "xhigh", $"worker prompt effort must be xhigh, saw {workerEffort ?? "<null>"}");
        Check(workerAcpResult.RejectedModelError is null, $"worker ACP launch rejected model: {workerAcpResult.RejectedModelError}");
        Check(workerAcpResult.FinalModel == "swe-2-1-medium", $"worker ACP final model must be swe-2-1-medium, saw {workerAcpResult.FinalModel}");
        Check(workerAcpResult.FinalThoughtLevel == "xhigh", $"worker ACP final thought_level must be xhigh, saw {workerAcpResult.FinalThoughtLevel}");

        Check(prompt.Contains("session-scoped octopus-collab MCP tools", StringComparison.Ordinal), "prompt names session-scoped collab MCP");
        Check(prompt.Contains("surface: \"gui\"", StringComparison.Ordinal), "prompt requires worker GUI surface");
        Check(prompt.Contains("Do not delegate a worker without surface: \"gui\"", StringComparison.Ordinal), "prompt forbids omitting worker GUI surface");
        Check(prompt.Contains("supports_acp", StringComparison.Ordinal), "prompt requires ACP capable worker validation");
        Check(prompt.Contains("readOnlyHint", StringComparison.Ordinal) && prompt.Contains("Ask", StringComparison.Ordinal), "prompt explains the Ask/readOnlyHint mode blocker");
        Check(prompt.Contains("instruction to read ../../docs/harness/orca.md is superseded", StringComparison.Ordinal), "prompt supersedes the embedded adapter instruction");
        Check(prompt.Contains("Do not resolve or read that package-internal relative path", StringComparison.Ordinal), "prompt forbids package-relative adapter resolution");
        Check(prompt.Contains("ordinary delegate_task calls plus repeated await_events", StringComparison.Ordinal), "prompt makes ordinary delegate/await baseline");
        Check(prompt.Contains("batch_open", StringComparison.Ordinal) && prompt.Contains("batch_seal", StringComparison.Ordinal), "prompt gates future batch operations");
        Check(prompt.Contains("after_seq", StringComparison.Ordinal), "prompt gates after_seq");
        Check(prompt.Contains("ordinary unkeyed reply_thread reports may not appear in durable cursor events", StringComparison.Ordinal), "prompt warns that unkeyed reports may not cursor");
        Check(prompt.Contains("ordinary await_events plus read_session/task state as the completion baseline", StringComparison.Ordinal), "prompt keeps ordinary completion baseline");
        Check(prompt.Contains("do not silently widen isolation to shared", StringComparison.Ordinal), "prompt contains isolation widening prohibition");
        Check(prompt.Contains("Validate the runtime harness fixture objective", StringComparison.Ordinal), "prompt contains the entered objective");
        Check(prompt.Contains("worker count: 2", StringComparison.Ordinal), "prompt contains selected worker count");
        Check(prompt.Contains("shape: mixed", StringComparison.Ordinal), "prompt contains selected shape");

        var bundledSkill = await File.ReadAllTextAsync(Path.Combine(installedRoot, "tree", "skills", "swarm", "SKILL.md")).ConfigureAwait(false);
        var bundledVersion = await File.ReadAllTextAsync(Path.Combine(installedRoot, "tree", "VERSION")).ConfigureAwait(false);
        Check(prompt.Contains(bundledSkill, StringComparison.Ordinal), "prompt embeds exact packaged swarm skill text");
        Check(prompt.Contains(bundledVersion, StringComparison.Ordinal), "prompt embeds exact packaged VERSION text");

        // Verify config overrides through real PluginConfigStore:
        // 1) Legacy saved compound Devin settings normalize cleanly to ACP family + thought_level.
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorModel", JsonValue.Create("swe-2-1-xhigh"));
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorEffort", JsonValue.Create(""));
        harness.Config.Set(host.Manifest, PluginId + ".workerModel", JsonValue.Create("swe-2-1-xhigh"));
        harness.Config.Set(host.Manifest, PluginId + ".workerEffort", JsonValue.Create(""));
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);
        var legacySavedArgs = fake.SurfaceLaunchCalls[^1];
        Check(legacySavedArgs["model"]?.GetValue<string>() == "swe-2-1-medium", "legacy saved swe-2-1-xhigh normalizes to swe-2-1-medium");
        Check(legacySavedArgs["effort"]?.GetValue<string>() == "xhigh", "legacy saved swe-2-1-xhigh with empty effort normalizes to effort=xhigh");
        var legacySavedPrompt = legacySavedArgs["prompt"]?.GetValue<string>() ?? "";
        Check(ExtractPromptField(legacySavedPrompt, "model") == "swe-2-1-medium" && ExtractOptionalPromptField(legacySavedPrompt, "effort") == "xhigh",
            "legacy saved worker swe-2-1-xhigh normalizes in coordinator prompt");

        // 2) Explicit effort override is preserved and applied via ACP thought_level.
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorModel", JsonValue.Create("swe-2-1-medium"));
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorEffort", JsonValue.Create("high"));
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);
        var highOverrideArgs = fake.SurfaceLaunchCalls[^1];
        Check(highOverrideArgs["model"]?.GetValue<string>() == "swe-2-1-medium", "explicit override keeps swe-2-1-medium");
        Check(highOverrideArgs["effort"]?.GetValue<string>() == "high", "explicit override keeps effort=high");
        var highOverrideAcp = await DevinAcpHostFixture.ApplyLaunchPreferencesAsync(
            preflightSpec, "swe-2-1-medium", "low", highOverrideArgs["model"]?.GetValue<string>(), highOverrideArgs["effort"]?.GetValue<string>()).ConfigureAwait(false);
        Check(highOverrideAcp.FinalThoughtLevel == "high", $"explicit effort=high override must resolve to thought_level=high, saw {highOverrideAcp.FinalThoughtLevel}");

        // 3) Explicit empty effort on swe-2-1-medium omits the effort option.
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorEffort", JsonValue.Create(""));
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);
        var emptyEffortArgs = fake.SurfaceLaunchCalls[^1];
        Check(emptyEffortArgs["model"]?.GetValue<string>() == "swe-2-1-medium", "explicit empty effort keeps swe-2-1-medium");
        Check(!emptyEffortArgs.ContainsKey("effort"), "explicit empty effort omits effort key");

        // 4) Non-Devin backend preserves exact agent, model, and effort untouched.
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorAgent", JsonValue.Create("codex"));
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorModel", JsonValue.Create("gpt-test"));
        harness.Config.Set(host.Manifest, PluginId + ".coordinatorEffort", JsonValue.Create("high"));
        harness.Config.Set(host.Manifest, PluginId + ".workerAgent", JsonValue.Create("codex"));
        harness.Config.Set(host.Manifest, PluginId + ".workerModel", JsonValue.Create("gpt-test"));
        harness.Config.Set(host.Manifest, PluginId + ".workerEffort", JsonValue.Create("high"));
        await host.InvokeAsync("view.event", Args(InstanceId, Handler(launchNode), new JsonArray())).ConfigureAwait(false);
        var codexArgs = fake.SurfaceLaunchCalls[^1];
        Check(codexArgs["agentId"]?.GetValue<string>() == "codex", "non-Devin agentId preserved");
        Check(codexArgs["model"]?.GetValue<string>() == "gpt-test", "non-Devin model preserved");
        Check(codexArgs["effort"]?.GetValue<string>() == "high", "non-Devin effort preserved");
        var codexPrompt = codexArgs["prompt"]?.GetValue<string>() ?? "";
        Check(ExtractPromptField(codexPrompt, "target") == "codex" && ExtractPromptField(codexPrompt, "model") == "gpt-test" && ExtractOptionalPromptField(codexPrompt, "effort") == "high",
            "non-Devin worker prompt fields preserved");

        result["legacyLaunchCount"] = fake.LegacyLaunches.Count;
        result["surfaceLaunchCallCount"] = fake.SurfaceLaunchCalls.Count;
        result["injectedErrorSurfaceLaunchAttempts"] = injectedErrorAttempts;
        result["successfulClickSurfaceLaunchCount"] = successfulClickCalls;
        result["permissionRequestCount"] = consent.Asked.Count;
        result["clipboardWriteCount"] = fake.ClipboardWrites.Count;
        result["agentLaunchAttempted"] = fake.SurfaceLaunchCalls.Count > 0;
        result["launchedItemId"] = FakeHostModule.LaunchedItemId;
        result["manualGuiPath"] = false;
        result["coordinatorModel"] = launchModel;
        result["coordinatorEffort"] = launchEffort;
        result["workerModel"] = workerModel;
        result["workerEffort"] = workerEffort;
        result["promptSha256"] = promptSha256;
        result["promptLength"] = prompt.Length;
        result["requiredMappingConfirmed"] = true;
        result["overrideChecksPassed"] = true;
        result["fixtureBoundary"] = "real manifest reader/installer/PluginConfigStore/Jaunt PluginManager + real Octopus.Acp AcpSessionRuntime & DevinAcpDialect over in-process NDJSON pipe seeded from preserved devin-acp-depth-preflight.json; fake projects.current, agents.list, agents.launch, agents.launchOnSurface, clipboard.writeText, and ACP peer process only; no Devin provider process launched";
        lines.Add($"click + ACP fixture check: default coordinator & worker resolved to model=swe-2-1-medium thought_level=xhigh with zero RPC errors; old compound swe-2-1-xhigh reproduced -32602 and stayed thought_level=low; overrides and non-Devin backend preserved; prompt sha256 {promptSha256}");
    }

    private static string ExtractPromptField(string prompt, string field)
    {
        var match = Regex.Match(prompt, $@"^- {Regex.Escape(field)}: ""([^""]+)""$", RegexOptions.Multiline);
        if (!match.Success) throw new InvalidOperationException($"missing worker prompt field {field}");
        return match.Groups[1].Value;
    }

    private static string? ExtractOptionalPromptField(string prompt, string field)
    {
        var match = Regex.Match(prompt, $@"^- {Regex.Escape(field)}: ""([^""]+)""$", RegexOptions.Multiline);
        return match.Success ? match.Groups[1].Value : null;
    }

    private static JsonArray Args(params object?[] values)
    {
        var array = new JsonArray();
        foreach (var value in values)
        {
            array.Add(value switch
            {
                null => null,
                JsonNode node => node,
                string text => JsonValue.Create(text),
                int number => JsonValue.Create(number),
                bool boolean => JsonValue.Create(boolean),
                _ => throw new ArgumentException($"unsupported invoke argument {value.GetType()}"),
            });
        }
        return array;
    }

    private static string Handler(JsonNode node) =>
        node["p"]?["onChange"]?["$h"]?.GetValue<string>()
        ?? node["p"]?["onClick"]?["$h"]?.GetValue<string>()
        ?? throw new InvalidOperationException("node has no serialized event handler");

    private static string? GetText(JsonNode node, string property) => node["p"]?[property]?.GetValue<string>();

    private static JsonObject? FindNode(JsonNode? node, string type, string key)
    {
        if (node is not JsonObject obj) return null;
        if (obj["t"]?.GetValue<string>() == type && obj["k"]?.GetValue<string>() == key) return obj;
        if (obj["c"] is JsonArray children)
        {
            foreach (var child in children)
            {
                if (FindNode(child, type, key) is { } found) return found;
            }
        }
        return null;
    }

    private static IReadOnlyList<string> RenderedTexts(Harness harness)
    {
        var update = harness.Captured.Notifications.LastOrDefault(n => n.Method == "view.update").Args?["tree"];
        var values = new List<string>();
        CollectText(update, values);
        return values;
    }

    private static void CollectText(JsonNode? node, List<string> values)
    {
        if (node is not JsonObject obj) return;
        foreach (var name in new[] { "value", "title", "description", "label" })
        {
            if (obj["p"]?[name] is JsonValue value && value.TryGetValue<string>(out var text) && text.Length > 0) values.Add(text);
        }
        if (obj["c"] is JsonArray children)
        {
            foreach (var child in children) CollectText(child, values);
        }
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException("check failed: " + message);
    }

    private sealed record DevinPreflightFixtureSpec(
        IReadOnlyList<string> ModeOptionValues,
        IReadOnlyList<string> ModelOptionValues,
        IReadOnlyList<string> ThoughtLevelOptionValues,
        IReadOnlyList<string> SpeedOptionValues)
    {
        public static DevinPreflightFixtureSpec Load(string path)
        {
            var root = JsonNode.Parse(File.ReadAllText(path)) ?? throw new InvalidOperationException($"unable to parse {path}");
            var initial = root["cases"]?[0]?["initial_config"] as JsonArray
                ?? throw new InvalidOperationException($"missing cases[0].initial_config in {path}");
            IReadOnlyList<string> ValuesOf(string id)
            {
                var opt = initial.OfType<JsonObject>().FirstOrDefault(o => o["id"]?.GetValue<string>() == id)
                    ?? throw new InvalidOperationException($"missing config option '{id}' in {path}");
                var arr = opt["optionValues"] as JsonArray
                    ?? throw new InvalidOperationException($"missing optionValues for '{id}' in {path}");
                return arr.Select(n => n?.GetValue<string>() ?? "").Where(s => s.Length > 0).ToList();
            }
            return new DevinPreflightFixtureSpec(
                ValuesOf("mode"),
                ValuesOf("model"),
                ValuesOf("thought_level"),
                ValuesOf("speed"));
        }
    }

    private sealed record AcpReplayResult(
        string InitialModel,
        string InitialThoughtLevel,
        string? DesiredModel,
        string? DesiredEffort,
        List<string> SentConfigCalls,
        string? RejectedModelError,
        string? RejectedEffortError,
        string? FinalModel,
        string? FinalThoughtLevel)
    {
        public JsonObject ToJson() => new()
        {
            ["initialModel"] = InitialModel,
            ["initialThoughtLevel"] = InitialThoughtLevel,
            ["desiredModel"] = DesiredModel,
            ["desiredEffort"] = DesiredEffort,
            ["sentConfigCalls"] = new JsonArray(SentConfigCalls.Select(s => (JsonNode)JsonValue.Create(s)!).ToArray()),
            ["rejectedModelError"] = RejectedModelError,
            ["rejectedEffortError"] = RejectedEffortError,
            ["finalModel"] = FinalModel,
            ["finalThoughtLevel"] = FinalThoughtLevel,
        };
    }

    /// <summary>
    /// Exercises real Octopus.Acp <see cref="AcpSessionRuntime"/> + <see cref="DevinAcpDialect"/>
    /// over anonymous NDJSON pipes against a Devin-shaped ACP peer seeded from preserved preflight JSON,
    /// mirroring AgentGuiTabViewModel.ApplyInitialLaunchPreferencesAsync.
    /// </summary>
    private static class DevinAcpHostFixture
    {
        public static async Task<AcpReplayResult> ApplyLaunchPreferencesAsync(
            DevinPreflightFixtureSpec spec,
            string initialModel,
            string initialThoughtLevel,
            string? desiredModel,
            string? desiredEffort)
        {
            using var clientToAgentServer = new AnonymousPipeServerStream(PipeDirection.In);
            using var clientToAgentClient = new AnonymousPipeClientStream(PipeDirection.Out, clientToAgentServer.ClientSafePipeHandle);
            using var agentToClientServer = new AnonymousPipeServerStream(PipeDirection.Out);
            using var agentToClientClient = new AnonymousPipeClientStream(PipeDirection.In, agentToClientServer.ClientSafePipeHandle);

            var sentCalls = new List<string>();
            using var serverCts = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            var serverTask = Task.Run(() => RunDevinAcpPeerAsync(
                spec,
                clientToAgentServer,
                agentToClientServer,
                initialModel,
                initialThoughtLevel,
                sentCalls,
                serverCts.Token));

            string? rejectedModelError = null;
            string? rejectedEffortError = null;
            string? finalModel;
            string? finalThoughtLevel;

            await using (var runtime = new AcpSessionRuntime(
                agentToClientClient,
                clientToAgentClient,
                new AcpSessionRuntimeOptions
                {
                    Dialect = new AcpDialectRegistry().Resolve("devin"),
                    GetActivePermissionMode = () => PermissionModes.Default,
                }))
            {
                await runtime.StartSessionAsync("/tmp/pstack-octopus-validation/runtime-fixture-project", cancellationToken: serverCts.Token).ConfigureAwait(false);

                // Mirror AgentComposerCapabilities + AgentGuiTabViewModel.ApplyInitialLaunchPreferencesAsync:
                var modelOpt = runtime.ConfigOptions.FirstOrDefault(o =>
                    string.Equals(o.Category, "model", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Id, "model", StringComparison.OrdinalIgnoreCase));
                var effortOpt = runtime.ConfigOptions.FirstOrDefault(o =>
                    string.Equals(o.Category, "thought_level", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Category, "reasoning_effort", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Category, "effort", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Id, "thought_level", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Id, "reasoning_effort", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Id, "effort", StringComparison.OrdinalIgnoreCase));

                if (!string.IsNullOrWhiteSpace(desiredModel)
                    && modelOpt is not null
                    && !string.Equals(modelOpt.CurrentValue, desiredModel, StringComparison.OrdinalIgnoreCase))
                {
                    try
                    {
                        await runtime.SetConfigOptionAsync(modelOpt.Id, desiredModel, serverCts.Token).ConfigureAwait(false);
                    }
                    catch (AcpRpcException ex)
                    {
                        rejectedModelError = $"{ex.Code}:{ex.Message}:{ex.ErrorData}";
                    }
                }

                // Refresh effort option from live runtime ConfigOptions after any model update.
                effortOpt = runtime.ConfigOptions.FirstOrDefault(o =>
                    string.Equals(o.Category, "thought_level", StringComparison.OrdinalIgnoreCase)
                    || string.Equals(o.Id, "thought_level", StringComparison.OrdinalIgnoreCase));
                if (!string.IsNullOrWhiteSpace(desiredEffort)
                    && effortOpt is { Options.Count: > 0 }
                    && !string.Equals(effortOpt.CurrentValue, desiredEffort, StringComparison.OrdinalIgnoreCase))
                {
                    try
                    {
                        await runtime.SetConfigOptionAsync(effortOpt.Id, desiredEffort, serverCts.Token).ConfigureAwait(false);
                    }
                    catch (AcpRpcException ex)
                    {
                        rejectedEffortError = $"{ex.Code}:{ex.Message}:{ex.ErrorData}";
                    }
                }

                finalModel = runtime.ConfigOptions.FirstOrDefault(o => o.Id == "model")?.CurrentValue;
                finalThoughtLevel = runtime.ConfigOptions.FirstOrDefault(o => o.Id == "thought_level")?.CurrentValue;
            }

            clientToAgentClient.Dispose();
            await serverTask.ConfigureAwait(false);

            return new AcpReplayResult(
                initialModel,
                initialThoughtLevel,
                desiredModel,
                desiredEffort,
                sentCalls,
                rejectedModelError,
                rejectedEffortError,
                finalModel,
                finalThoughtLevel);
        }

        private static async Task RunDevinAcpPeerAsync(
            DevinPreflightFixtureSpec spec,
            Stream input,
            Stream output,
            string initialModel,
            string initialThoughtLevel,
            List<string> sentCalls,
            CancellationToken ct)
        {
            var currentMode = "accept-edits";
            var currentModel = initialModel;
            var currentThought = initialThoughtLevel;
            var currentSpeed = "standard";

            JsonArray BuildConfigOptions()
            {
                JsonObject SelectOpt(string id, string category, string current, IReadOnlyList<string> values)
                {
                    var opts = new JsonArray();
                    foreach (var v in values)
                    {
                        opts.Add(new JsonObject { ["value"] = v, ["name"] = v });
                    }
                    return new JsonObject
                    {
                        ["id"] = id,
                        ["name"] = id,
                        ["category"] = category,
                        ["type"] = "select",
                        ["currentValue"] = current,
                        ["options"] = opts,
                    };
                }

                return new JsonArray
                {
                    SelectOpt("mode", "mode", currentMode, spec.ModeOptionValues),
                    SelectOpt("model", "model", currentModel, spec.ModelOptionValues),
                    SelectOpt("thought_level", "thought_level", currentThought, spec.ThoughtLevelOptionValues),
                    SelectOpt("speed", "model_config", currentSpeed, spec.SpeedOptionValues),
                };
            }

            using var reader = new StreamReader(input, Encoding.UTF8, leaveOpen: true);
            using var writer = new StreamWriter(output, new UTF8Encoding(false), leaveOpen: true) { AutoFlush = true };

            while (!ct.IsCancellationRequested)
            {
                var line = await reader.ReadLineAsync(ct).ConfigureAwait(false);
                if (line is null) break;
                if (string.IsNullOrWhiteSpace(line)) continue;

                var msg = JsonNode.Parse(line) as JsonObject;
                if (msg is null) continue;
                var id = msg["id"]?.DeepClone();
                var method = msg["method"]?.GetValue<string>();
                var @params = msg["params"] as JsonObject;
                if (id is null || method is null) continue;

                JsonObject response;
                if (method == "initialize")
                {
                    response = new JsonObject
                    {
                        ["jsonrpc"] = "2.0",
                        ["id"] = id,
                        ["result"] = new JsonObject
                        {
                            ["protocolVersion"] = 1,
                            ["agentCapabilities"] = new JsonObject(),
                            ["agentInfo"] = new JsonObject { ["name"] = "devin-acp-fixture", ["version"] = "fixture" },
                        },
                    };
                }
                else if (method == "session/new")
                {
                    response = new JsonObject
                    {
                        ["jsonrpc"] = "2.0",
                        ["id"] = id,
                        ["result"] = new JsonObject
                        {
                            ["sessionId"] = "fixture-devin-session",
                            ["configOptions"] = BuildConfigOptions(),
                        },
                    };
                }
                else if (method == "session/set_config_option")
                {
                    var configId = @params?["configId"]?.GetValue<string>() ?? "";
                    var value = @params?["value"]?.GetValue<string>() ?? "";
                    sentCalls.Add($"{configId}={value}");

                    if (configId == "model")
                    {
                        if (!spec.ModelOptionValues.Contains(value, StringComparer.Ordinal))
                        {
                            response = new JsonObject
                            {
                                ["jsonrpc"] = "2.0",
                                ["id"] = id,
                                ["error"] = new JsonObject
                                {
                                    ["code"] = -32602,
                                    ["message"] = "Invalid params",
                                    ["data"] = $"Invalid value '{value}' for config option 'model'",
                                },
                            };
                        }
                        else
                        {
                            currentModel = value;
                            // Mirror real Devin ACP behavior observed in devin-acp-depth-preflight.json:
                            // setting model to swe-2-1-medium updates thought_level to medium.
                            if (string.Equals(value, "swe-2-1-medium", StringComparison.Ordinal))
                            {
                                currentThought = "medium";
                            }
                            response = new JsonObject
                            {
                                ["jsonrpc"] = "2.0",
                                ["id"] = id,
                                ["result"] = new JsonObject { ["configOptions"] = BuildConfigOptions() },
                            };
                        }
                    }
                    else if (configId == "thought_level")
                    {
                        if (!spec.ThoughtLevelOptionValues.Contains(value, StringComparer.Ordinal))
                        {
                            response = new JsonObject
                            {
                                ["jsonrpc"] = "2.0",
                                ["id"] = id,
                                ["error"] = new JsonObject
                                {
                                    ["code"] = -32602,
                                    ["message"] = "Invalid params",
                                    ["data"] = $"Invalid value '{value}' for config option 'thought_level'",
                                },
                            };
                        }
                        else
                        {
                            currentThought = value;
                            response = new JsonObject
                            {
                                ["jsonrpc"] = "2.0",
                                ["id"] = id,
                                ["result"] = new JsonObject { ["configOptions"] = BuildConfigOptions() },
                            };
                        }
                    }
                    else
                    {
                        response = new JsonObject
                        {
                            ["jsonrpc"] = "2.0",
                            ["id"] = id,
                            ["result"] = new JsonObject { ["configOptions"] = BuildConfigOptions() },
                        };
                    }
                }
                else
                {
                    response = new JsonObject
                    {
                        ["jsonrpc"] = "2.0",
                        ["id"] = id,
                        ["error"] = new JsonObject { ["code"] = -32601, ["message"] = $"Method not found: {method}" },
                    };
                }

                await writer.WriteLineAsync(response.ToJsonString()).ConfigureAwait(false);
            }
        }
    }

    private sealed class FixtureProject(string path) : IPluginProjectContext
    {
        public PluginProjectInfo? Current { get; private set; } = Local(path);
        public IReadOnlyList<PluginProjectInfo> All => Current is { } current ? [current] : [];
        public event EventHandler? CurrentChanged { add { } remove { } }

        public void UseRemoteProject() =>
            Current = new PluginProjectInfo("p1", "Runtime Fixture", "/remote/project", null, "remote:host-a", "remote", null, "host-a");

        public void UseLocalProject() => Current = Local(path);

        private static PluginProjectInfo Local(string projectPath) =>
            new("p1", "Runtime Fixture", projectPath, null, "local", "local", null, null);
    }

    private sealed class NoAgents : IAgentCatalog
    {
        public IReadOnlyList<AgentDefinition> Definitions => [];
        public AgentDefinition? Find(string agentId) => null;
        public void Reload() { }
        public event EventHandler? Changed { add { } remove { } }
    }

    private sealed class FakeHostModule(FixtureProject projects) : IPluginApiModule
    {
        public const string LaunchedItemId = "runtime-fixture-gui-item";

        public List<JsonObject> LegacyLaunches { get; } = [];
        public List<JsonObject> SurfaceLaunchCalls { get; } = [];
        public List<string> ClipboardWrites { get; } = [];
        public bool FailNextSurfaceLaunch { get; set; }

        public void Register(PluginApiRouter router)
        {
            router.Sync("projects.current", _ => ProjectsModule.Json(projects.Current)?.ToJsonString() ?? "");
            router.Request("agents.list", (_, _) => Task.FromResult(PluginReply.Of(new JsonArray
            {
                new JsonObject { ["id"] = "devin", ["name"] = "Devin CLI", ["installed"] = true, ["version"] = "fixture" },
            })));
            router.Request("agents.launch", (call, _) =>
            {
                LegacyLaunches.Add(call.Args?.DeepClone() as JsonObject ?? new JsonObject());
                call.Plugin.Grants.Require("agents.launch");
                return Task.FromResult(PluginReply.Of("runtime-fixture-legacy-item"));
            });
            router.Request("agents.launchOnSurface", (call, _) =>
            {
                SurfaceLaunchCalls.Add(call.Args?.DeepClone() as JsonObject ?? new JsonObject());
                call.Plugin.Grants.Require("agents.launch");
                if (FailNextSurfaceLaunch)
                {
                    FailNextSurfaceLaunch = false;
                    return Task.FromException<PluginReply>(new InvalidOperationException("injected surface launch failure"));
                }
                return Task.FromResult(PluginReply.Of(LaunchedItemId));
            });
            router.Request("clipboard.writeText", (call, _) =>
            {
                call.Plugin.Grants.Require("clipboard.write");
                ClipboardWrites.Add(call.Text);
                return Task.FromResult(PluginReply.Empty);
            });
        }
    }
}
