#requires -Version 7.2
param(
    [Parameter(Mandatory)][string]$GameDirectory,
    [Parameter(Mandatory)][string]$Match,
    [Parameter(Mandatory)][string]$Profile,
    [ValidatePattern('^[a-zA-Z0-9-]+$')][string]$Label = $Match
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot/../..").Path
$source = (Resolve-Path -LiteralPath $Profile).Path
if (!$source.StartsWith("$root\build\", [StringComparison]::OrdinalIgnoreCase) -or
    !(Test-Path -LiteralPath "$source/session/journal.json")) { throw 'Use an isolated adventure profile.' }
$catalog = Get-Content "$PSScriptRoot/decks.json" -Raw | ConvertFrom-Json -AsHashtable
if (!$catalog.matches.Contains($Match)) { throw "Unknown match: $Match" }
$stage = Join-Path $root "build/inspect/qa-$Label"
if (Test-Path -LiteralPath $stage) { throw 'This test already exists. Choose another label.' }
$debug = Join-Path $stage 'build/debug'
New-Item -ItemType Directory -Path "$stage/scripts","$debug/session" | Out-Null
Copy-Item -LiteralPath "$root/scripts/start-local.ps1","$root/scripts/isolate_player.py","$PSScriptRoot/build.ps1" -Destination "$stage/scripts"
$setup = @{match = $Match}
foreach ($side in 'host','companion') {
    $deck = $catalog.decks[$catalog.matches[$Match][$side]]
    $cards = @(foreach ($id in $deck.Keys) { for ($i=0; $i -lt $deck[$id]; $i++) { $id } })
    if ($cards.Count -ne 15) { throw "Invalid $side deck" }
    $setup[$side] = $cards
    New-Item -ItemType Directory -Path "$debug/clients/$side" | Out-Null
    Copy-Item -LiteralPath "$source/clients/$side/SaveData" -Destination "$debug/clients/$side" -Recurse
}
Get-ChildItem -LiteralPath "$source/session" -File |
    Where-Object Name -Match '^(journal|starting-(host|companion)|battle-\d+-(host|companion))\.json$' |
    Copy-Item -Destination "$debug/session"
$setup | ConvertTo-Json | Set-Content "$debug/session/preset.json" -Encoding utf8NoBOM
& "$stage/scripts/start-local.ps1" -GameDirectory $GameDirectory -DebugPair
