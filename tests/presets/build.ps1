param([Parameter(Mandatory)][string]$GameDirectory)

# Copied by start.ps1 into build/inspect/qa-*/scripts. Keep the test DLL out of ModPackage.
$ErrorActionPreference = 'Stop'
$stage = Split-Path -Parent $PSScriptRoot
$root = (Resolve-Path "$stage/../../..").Path
$managed = Join-Path $GameDirectory "Witch's Apocalyptic Journey_Data/Managed"
$package = Join-Path $stage 'ModPackage/WitchCompanion'
$targets = Join-Path $root 'tests/presets/Probe.targets'
dotnet build "$root/src/Entry/Entry.csproj" -c Release --nologo --artifacts-path "$stage/artifacts" `
    "-p:GameManagedDir=$managed" "-p:CustomAfterMicrosoftCommonTargets=$targets"
if ($LASTEXITCODE) { throw 'Test build failed.' }
New-Item -ItemType Directory -Path "$package/Scripts" -Force | Out-Null
Copy-Item -LiteralPath "$root/ModPackage/WitchCompanion/ModConfig.json","$root/ModPackage/WitchCompanion/Icon.png" -Destination $package
Copy-Item -LiteralPath "$stage/artifacts/bin/Entry/release/WitchCompanion.Entry.dll" -Destination "$package/Scripts/Entry.dll"
