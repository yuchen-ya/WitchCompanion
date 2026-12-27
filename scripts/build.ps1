param(
    [Parameter(Mandatory = $true)]
    [string]$GameDirectory,
    [switch]$Deploy
)

$ErrorActionPreference = 'Stop'
$modName = 'WitchCompanion'
$projectRoot = Split-Path -Parent $PSScriptRoot
$gameRoot = (Resolve-Path -LiteralPath $GameDirectory).Path
$gameDataDirectory = Join-Path $gameRoot "Witch's Apocalyptic Journey_Data"
$managedDirectory = Join-Path $gameDataDirectory 'Managed'
if (-not (Test-Path -LiteralPath (Join-Path $managedDirectory 'Witch.dll'))) {
    throw 'GameDirectory does not contain the expected game Managed/Witch.dll.'
}

dotnet build (Join-Path $projectRoot 'src/Entry/Entry.csproj') -c Release --nologo "-p:GameManagedDir=$managedDirectory"
if ($LASTEXITCODE -ne 0) { throw "Build failed with exit code $LASTEXITCODE." }

$packageDirectory = Join-Path $projectRoot "ModPackage/$modName"
$packageScripts = Join-Path $packageDirectory 'Scripts'
New-Item -ItemType Directory -Path $packageScripts -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $projectRoot "src/Entry/bin/Release/netstandard2.1/$modName.Entry.dll") -Destination (Join-Path $packageScripts 'Entry.dll')
Write-Output "Package: $packageDirectory"

if ($Deploy) {
    if (Get-Process -Name "Witch's Apocalyptic Journey" -ErrorAction SilentlyContinue) {
        throw 'Close the game before deploying the DLL.'
    }
    $modsDirectory = Join-Path $gameDataDirectory 'Mods'
    $targetDirectory = [IO.Path]::GetFullPath((Join-Path $modsDirectory $modName))
    $expectedTarget = [IO.Path]::GetFullPath((Join-Path $gameRoot "Witch's Apocalyptic Journey_Data/Mods/WitchCompanion"))
    if ($targetDirectory -ne $expectedTarget) { throw 'Unexpected deployment target.' }
    if (Test-Path -LiteralPath $targetDirectory) {
        $backupDirectory = Join-Path $projectRoot ("build/local-backups/$modName-" + (Get-Date -Format 'yyyyMMdd-HHmmss-fff'))
        New-Item -ItemType Directory -Path (Split-Path -Parent $backupDirectory) -Force | Out-Null
        # Keep the previous installation separate from the new package.
        Move-Item -LiteralPath $targetDirectory -Destination $backupDirectory
        Write-Output "Previous Mod backed up: $backupDirectory"
    }
    New-Item -ItemType Directory -Path $modsDirectory -Force | Out-Null
    Copy-Item -LiteralPath $packageDirectory -Destination $targetDirectory -Recurse
    Write-Output "Deployed: $targetDirectory"
}
