#!/usr/bin/env python3
"""Run the packaged plugin in a disposable real Jaunt PluginManager harness."""

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
OCTOPUS = Path(os.environ.get(
    "PSTACK_OCTOPUS_SOURCE",
    "/Users/shizhenwei/orca/workspaces/Octopus/octopus-plugin-agent-surface-final",
))
WORK = Path("/tmp/pstack-octopus-validation")
EVIDENCE = REPO / "evidence" / "octopus"
NOTES = REPO / ".notes" / "octopus-plugin"
PLUGIN_BIN = OCTOPUS / "src" / "Octopus.Plugins.Jaunt" / "bin" / "Debug" / "net10.0"
APP_BIN = OCTOPUS / "src" / "Octopus.App" / "bin" / "Debug" / "net10.0"


def resolve_dotnet():
    if "PSTACK_DOTNET" in os.environ:
        return Path(os.environ["PSTACK_DOTNET"])
    candidates = [
        Path("/private/tmp/dotnet-sdk-10.0.403/dotnet"),
        OCTOPUS / "artifacts" / "integration-wave2" / "dotnet-sdk" / "dotnet",
    ]
    for candidate in candidates:
        if candidate.exists():
            return candidate
    return candidates[0]


def resolve_nuget_cache():
    if "PSTACK_OCTOPUS_NUGET_CACHE" in os.environ:
        return Path(os.environ["PSTACK_OCTOPUS_NUGET_CACHE"])
    candidates = [
        OCTOPUS / "artifacts" / "integration-wave2" / "nuget-packages",
        Path.home() / ".nuget" / "packages",
    ]
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


DOTNET = resolve_dotnet()
OCTOPUS_PACKAGES = resolve_nuget_cache()
PACKAGE_DIRS = [
    "acornima/1.9.1",
    "jaunt/1.0.3",
    "microsoft.data.sqlite/10.0.10",
    "microsoft.data.sqlite.core/10.0.10",
    "microsoft.extensions.dependencyinjection/11.0.0",
    "microsoft.extensions.dependencyinjection.abstractions/11.0.0",
    "sqlitepclraw.bundle_e_sqlite3/2.1.11",
    "sqlitepclraw.core/2.1.11",
    "sqlitepclraw.lib.e_sqlite3/2.1.11",
    "sqlitepclraw.provider.e_sqlite3/2.1.11",
]
REFERENCES = [
    "Octopus.Acp",
    "Octopus.Agents",
    "Octopus.Core",
    "Octopus.FileSystem",
    "Octopus.Git",
    "Octopus.Platform",
    "Octopus.Plugins",
    "Octopus.Plugins.Jaunt",
    "Octopus.Storage",
]


def write_failure(message):
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    result = {
        "kind": "octopus-plugin-runtime-validation",
        "ok": False,
        "error": message,
        "fixtureBoundary": "validation harness could not start",
    }
    (EVIDENCE / "runtime-validation.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (EVIDENCE / "runtime-validation.log").write_text("RESULT: FAIL\n" + message + "\n", encoding="utf-8")
    print(message, file=sys.stderr)


def copy_nuget_cache(target):
    for relative in PACKAGE_DIRS:
        source = OCTOPUS_PACKAGES / relative
        if not source.is_dir():
            raise RuntimeError(f"missing offline NuGet package cache entry {source}")
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination)


def resolve_reference_dll(name):
    for base in (PLUGIN_BIN, APP_BIN):
        candidate = base / f"{name}.dll"
        if candidate.exists():
            return candidate
    return PLUGIN_BIN / f"{name}.dll"


def project_xml():
    references = "\n".join(
        f'    <Reference Include="{name}"><HintPath>{resolve_reference_dll(name)}</HintPath><Private>true</Private></Reference>'
        for name in REFERENCES
    )
    return f'''<Project Sdk="Microsoft.NET.Sdk">
  <PropertyGroup>
    <OutputType>Exe</OutputType>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>enable</Nullable>
    <ImplicitUsings>enable</ImplicitUsings>
    <LangVersion>latest</LangVersion>
  </PropertyGroup>
  <ItemGroup>
{references}
  </ItemGroup>
  <ItemGroup>
    <PackageReference Include="Jaunt" Version="1.0.3" />
    <PackageReference Include="Microsoft.Data.Sqlite" Version="10.0.10" />
    <PackageReference Include="Microsoft.Extensions.DependencyInjection" Version="11.0.0" />
  </ItemGroup>
</Project>
'''


def run_command(command, env, log_path):
    with log_path.open("w", encoding="utf-8") as log:
        completed = subprocess.run(
            command,
            stdout=log,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
            check=False,
        )
    return completed.returncode


def main():
    package = REPO / "dist" / "shizhenwei1984-cell.pstack-0.1.0.octoplugin"
    if len(sys.argv) > 1:
        package = Path(sys.argv[1]).resolve()
    preflight = EVIDENCE / "devin-acp-depth-preflight.json"
    required = [
        package,
        preflight,
        DOTNET,
        resolve_reference_dll("Octopus.Acp"),
        resolve_reference_dll("Octopus.Plugins"),
        resolve_reference_dll("Octopus.Plugins.Jaunt"),
        OCTOPUS / "tests" / "Octopus.Plugins.Jaunt.Tests" / "Harness.cs",
    ]
    missing = [str(path) for path in required if not path.exists()]
    if missing:
        write_failure("missing required local fixture inputs: " + ", ".join(missing))
        return 1

    run_dir = WORK / ("runtime-" + time.strftime("%Y%m%d-%H%M%S"))
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "nuget-packages").mkdir()
    (run_dir / "empty-source").mkdir()
    copy_nuget_cache(run_dir / "nuget-packages")
    shutil.copy2(OCTOPUS / "tests" / "Octopus.Plugins.Jaunt.Tests" / "Harness.cs", run_dir / "Harness.cs")
    shutil.copy2(REPO / "tests" / "octopus-runtime" / "Program.cs", run_dir / "Program.cs")
    (run_dir / "RuntimeValidation.csproj").write_text(project_xml(), encoding="utf-8")

    env = os.environ.copy()
    env.update({
        "DOTNET_CLI_HOME": str(run_dir / "dotnet-home"),
        "NUGET_PACKAGES": str(run_dir / "nuget-packages"),
        "DOTNET_CLI_TELEMETRY_OPTOUT": "1",
        "DOTNET_NOLOGO": "1",
    })
    NOTES.mkdir(parents=True, exist_ok=True)
    restore_log = NOTES / "runtime-restore.log"
    build_log = NOTES / "runtime-build.log"
    run_log = NOTES / "runtime-run.log"

    code = run_command([str(DOTNET), "restore", str(run_dir / "RuntimeValidation.csproj"), "--source", str(run_dir / "empty-source")], env, restore_log)
    if code != 0:
        write_failure(f"dotnet restore failed ({code}); see .notes/octopus-plugin/runtime-restore.log")
        return code
    code = run_command([str(DOTNET), "build", str(run_dir / "RuntimeValidation.csproj"), "--no-restore", "-v:minimal"], env, build_log)
    if code != 0:
        write_failure(f"dotnet build failed ({code}); see .notes/octopus-plugin/runtime-build.log")
        return code

    assembly = run_dir / "bin" / "Debug" / "net10.0" / "RuntimeValidation.dll"
    code = run_command([str(DOTNET), str(assembly), str(package), str(EVIDENCE), str(preflight)], env, run_log)
    result_path = EVIDENCE / "runtime-validation.json"
    if result_path.exists():
        try:
            result = json.loads(result_path.read_text(encoding="utf-8"))
            result["octopusSource"] = str(OCTOPUS)
            result["dotnet"] = str(DOTNET)
            result["nugetCache"] = str(OCTOPUS_PACKAGES)
            commit = subprocess.run(
                ["git", "-C", str(OCTOPUS), "rev-parse", "HEAD"],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=False,
            )
            if commit.returncode == 0:
                result["octopusSourceCommit"] = commit.stdout.strip()
            result_path.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        except (OSError, json.JSONDecodeError):
            pass
    print(f"runtime harness exit: {code}")
    print(f"runtime harness project: {run_dir}")
    print(f"runtime evidence: {EVIDENCE / 'runtime-validation.json'}")
    return code


if __name__ == "__main__":
    sys.exit(main())
