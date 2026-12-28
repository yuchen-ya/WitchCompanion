#requires -Version 7.2
param([Parameter(Mandatory)] [string]$GameDirectory)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$package = Join-Path $project 'ModPackage/WitchCompanion'
$config = Get-Content -LiteralPath "$package/ModConfig.json" -Raw | ConvertFrom-Json
if ($config.PublishedFileId -or $config.WorkshopPublishedFileId) {
    throw 'Keep the Workshop item ID in the uploader project, outside ModConfig.json.'
}
if ($config.IconPath -cne 'Icon.png' -or (Get-Item -LiteralPath "$package/Icon.png").Length -ge 1MB) {
    throw 'Provide Icon.png below 1 MiB for the Workshop preview.'
}
& "$PSScriptRoot/build.ps1" -GameDirectory $GameDirectory

# A new, allowlisted tree for every build. Never stage the repo or installed Mods folder.
$version = [version]$config.ModVersion
$release = Join-Path $project "build/workshop/$version-$(Get-Date -Format 'yyyyMMdd-HHmmss-fff')"
$mod = Join-Path $release 'WitchCompanion'
$setupLib = Join-Path $mod 'Setup/lib'
New-Item -Path "$mod/Scripts", "$mod/Setup/scripts", "$mod/Setup/docs", $setupLib -ItemType Directory | Out-Null
Copy-Item -LiteralPath "$package/ModConfig.json", "$package/Icon.png" -Destination $mod
Copy-Item -LiteralPath "$project/LICENSE", "$project/AGENT_SETUP.md" -Destination $mod
Copy-Item -LiteralPath "$package/Scripts/Entry.dll" -Destination "$mod/Scripts"
Copy-Item -LiteralPath "$project/docs/rules.md" -Destination "$mod/Setup/docs"
foreach ($file in 'start-local.ps1', 'isolate_player.py', 'extract_game_tables.py', 'companion_mcp.py',
                  'companion_bridge.py', 'companion_compact.py', 'knowledge.py', 'knowledge_mcp.py') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination "$mod/Setup/scripts"
}

# Windows PowerShell 5.1 runs on .NET Framework.
$cecilVersion = '0.11.6'
$cecilEntry = 'lib/net40/Mono.Cecil.dll'
$cecilDestination = Join-Path $setupLib 'Mono.Cecil.dll'
$nugetPackages = if ($env:NUGET_PACKAGES) { $env:NUGET_PACKAGES } else { Join-Path $HOME '.nuget/packages' }
$cachedCecil = Join-Path $nugetPackages "mono.cecil/$cecilVersion/$cecilEntry"
if (Test-Path -LiteralPath $cachedCecil -PathType Leaf) {
    Copy-Item -LiteralPath $cachedCecil -Destination $cecilDestination
} else {
    $cecilUri = "https://api.nuget.org/v3-flatcontainer/mono.cecil/$cecilVersion/mono.cecil.$cecilVersion.nupkg"
    $cecilPackage = [IO.Compression.ZipArchive]::new((Invoke-WebRequest -Uri $cecilUri).RawContentStream)
    try {
        $entry = $cecilPackage.GetEntry($cecilEntry)
        if ($null -eq $entry) { throw "The Mono.Cecil $cecilVersion package is missing $cecilEntry." }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $cecilDestination)
    } finally {
        $cecilPackage.Dispose()
    }
}
# Upstream LICENSE.txt from https://github.com/jbevain/cecil/tree/0.11.6
Copy-Item -LiteralPath "$PSScriptRoot/Mono.Cecil.LICENSE.txt" -Destination $setupLib

Copy-Item -LiteralPath "$project/docs/workshop-install.md" -Destination "$mod/安装说明.md"
Copy-Item -LiteralPath "$project/docs/workshop-page.txt" -Destination "$release/创意工坊正文.txt"
Write-Output "Title: $($config.ModName)"
Write-Output "Workshop folder: $mod"
Write-Output "Description (outside the uploaded folder): $release/创意工坊正文.txt"
