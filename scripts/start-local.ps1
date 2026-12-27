#requires -Version 5.1
[CmdletBinding(DefaultParameterSetName = 'Show')]
param(
    [Parameter(Mandatory, ParameterSetName = 'Start')] [string]$GameDirectory,
    [Parameter(ParameterSetName = 'Start')] [switch]$PrepareOnly,
    [Parameter(ParameterSetName = 'Start')] [switch]$PrepareAI,
    [Parameter(ParameterSetName = 'Start')] [switch]$InstallAI,
    [Parameter(ParameterSetName = 'Start')] [switch]$WorkshopAI,
    [Parameter(ParameterSetName = 'Start')] [ValidateRange(1, 2147483647)] [int]$WorkshopHostPid,
    [switch]$DebugPair,
    [Parameter(ParameterSetName = 'Start')]
    [Parameter(Mandatory, ParameterSetName = 'Show')] [switch]$ShowCompanion,
    [Parameter(Mandatory, ParameterSetName = 'Hide')] [switch]$HideCompanion
)

$ErrorActionPreference = 'Stop'
if (!$WorkshopAI -and $PSVersionTable.PSVersion -lt [version]'7.2') {
    throw 'Use PowerShell 7.2 or newer for local development commands.'
}
$project = Split-Path -Parent $PSScriptRoot
$nativeModeCount = @($PrepareAI, $InstallAI, $WorkshopAI).Where({ $_.IsPresent }).Count
$native = $nativeModeCount -gt 0
if ($native -and ($DebugPair -or $ShowCompanion -or $PrepareOnly -or $nativeModeCount -gt 1)) {
    throw 'Use -PrepareAI, -InstallAI or -WorkshopAI on its own with -GameDirectory.'
}
$allowWorkshopHost = $PSBoundParameters.ContainsKey('WorkshopHostPid')
if ($allowWorkshopHost -and !$WorkshopAI) { throw 'Use -WorkshopHostPid with -WorkshopAI.' }
$package = Join-Path $project 'ModPackage/WitchCompanion'
if ($WorkshopAI) {
    $package = Split-Path -Parent $project
    $localData = $env:LOCALAPPDATA
    if ($localData -notmatch '^(?:[A-Z]:[\\/]|[\\/]{2})') {
        throw 'LOCALAPPDATA must point to the Windows LocalAppData folder.'
    }
    $project = [IO.Path]::GetFullPath((Join-Path $localData 'WitchCompanion'))
}
$scripts = Join-Path $project 'scripts'
$buildProfile = if ($native) { 'build/native' } elseif ($DebugPair) { 'build/debug' } else { 'build' }
$build = Join-Path $project $buildProfile
$seats = if ($native) { 'ai1','ai2','ai3' } else { 'host','companion' }
$session = Join-Path $build 'session'
$port = if ($DebugPair) { 7778 } else { 7777 }

function Set-CompanionVisibility([bool]$Visible) {
    $marker = Join-Path $session 'companion.show'
    if ($Visible) {
        if (!(Test-Path -LiteralPath $marker -PathType Leaf)) {
            New-Item -Path $marker -ItemType File | Out-Null
        }
    } elseif (Test-Path -LiteralPath $marker -PathType Leaf) {
        Remove-Item -LiteralPath $marker
    }
}

# During a session, toggle just the companion window without restaging or relaunching either client.
if ($PSCmdlet.ParameterSetName -ne 'Start') {
    if (!(Test-Path -LiteralPath $session -PathType Container)) { throw 'Start the local clients first.' }
    Set-CompanionVisibility $ShowCompanion.IsPresent
    return
}

$game = (Resolve-Path -LiteralPath $GameDirectory).Path
$name = "Witch's Apocalyptic Journey"
$gameExecutable = Join-Path $game "$name.exe"
$source = Join-Path $game ($name + '_Data')
$clients = Join-Path $build 'clients'

function Assert-GameProcesses {
    $runningGames = @(Get-Process -Name $name -ErrorAction SilentlyContinue)
    if ($allowWorkshopHost) {
        if ($runningGames.Count -ne 1 -or $runningGames[0].Id -ne $WorkshopHostPid -or
            ![string]::Equals($runningGames[0].Path, $gameExecutable, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Workshop AI setup requires the installed game to be the only running game process.'
        }
        return
    }
    foreach ($running in $runningGames) {
        if (!$running.Path -or $running.Path.StartsWith("$clients\", [StringComparison]::OrdinalIgnoreCase) -or
            !$running.Path.StartsWith("$project\build\", [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Close the installed game or the test clients in this profile first.'
        }
    }
}

function Assert-NoLinks([string[]]$Paths) {
    foreach ($path in $Paths) {
        $item = Get-Item -LiteralPath $path -Force -ErrorAction SilentlyContinue
        if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw "Unexpected link at $path" }
    }
}

if (!$WorkshopAI) { Assert-GameProcesses }
if (!$native -and !$PrepareOnly -and [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveUdpListeners().Port -contains $port) {
    throw "UDP port $port is already in use. Close the other local room first."
}
if ($game.StartsWith("$project\build\", [StringComparison]::OrdinalIgnoreCase)) {
    throw 'Supply the original Steam installation, not a test copy.'
}
$modConfig = Join-Path $package 'ModConfig.json'
$modEntry = Join-Path $package 'Scripts/Entry.dll'
if ($WorkshopAI) {
    $mods = Join-Path $source 'Mods'
    if ((Split-Path -Parent $package) -ne $mods -or !(Test-Path -LiteralPath $gameExecutable -PathType Leaf)) {
        throw 'Run this script from the installed Workshop Mod under the selected game Data/Mods directory.'
    }
    if ($project -eq $game -or $project.StartsWith("$game\", [StringComparison]::OrdinalIgnoreCase)) {
        throw 'The WitchCompanion workspace must be outside the game installation.'
    }
    if (!(Test-Path -LiteralPath $modEntry -PathType Leaf) -or !(Test-Path -LiteralPath $modConfig -PathType Leaf)) {
        throw 'The Workshop Mod is missing ModConfig.json or Scripts/Entry.dll.'
    }
    $config = Get-Content -LiteralPath $modConfig -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($config.ModAuthor -cne 'WitchCompanion' -or [string]::IsNullOrWhiteSpace($config.ModName) -or
        [string]::IsNullOrWhiteSpace($config.ModVersion)) {
        throw 'Invalid WitchCompanion Workshop ModConfig.json.'
    }
    $bundledCecil = Join-Path (Split-Path -Parent $PSScriptRoot) 'lib/Mono.Cecil.dll'
    if (!(Test-Path -LiteralPath $bundledCecil -PathType Leaf)) {
        throw 'The Workshop Mod is missing Setup/lib/Mono.Cecil.dll.'
    }
    [Reflection.Assembly]::LoadFrom($bundledCecil) | Out-Null
    if (!(Get-Command uv -ErrorAction SilentlyContinue)) { throw 'Install uv and make it available on PATH first.' }
    $docs = Join-Path $project 'docs'
    $ready = Join-Path $build 'workshop-ready.txt'
} else {
    $cecilStore = Join-Path $HOME '.dotnet/tools/.store/ilspycmd'
    $cecil = if (Test-Path -LiteralPath $cecilStore -PathType Container) {
        Get-ChildItem -LiteralPath $cecilStore -Filter Mono.Cecil.dll -Recurse |
            Sort-Object LastWriteTime -Descending | Select-Object -First 1
    }
    if (!$cecil) { throw 'Install ilspycmd as a .NET global tool first.' }
    Add-Type -Path $cecil.FullName
}

# Redirect before GameRuntimeData.Init and even if Unity fails to load the mod.
# Only the private copies are written. Never invoke legacy save migration.
function Set-TestSaveDirectory([string]$Destination, [string]$SaveDirectory) {
    $module = [Mono.Cecil.ModuleDefinition]::ReadModule("$source/Managed/Witch.Core.dll")
    try {
        $getter = $module.GetType('Globals').Properties.Where({$_.Name -eq 'SavePath'})[0].GetMethod
        if (!$getter.IsStatic -or $getter.ReturnType.FullName -ne 'System.String') {
            throw 'Unexpected Globals.SavePath. Review this game build before launching.'
        }
        $getter.Body = [Mono.Cecil.Cil.MethodBody]::new($getter)
        $il = $getter.Body.GetILProcessor()
        $il.Emit([Mono.Cecil.Cil.OpCodes]::Ldstr, $SaveDirectory)
        $il.Emit([Mono.Cecil.Cil.OpCodes]::Ret)
        $module.Write($Destination)
    } finally { $module.Dispose() }

    $copy = [Mono.Cecil.ModuleDefinition]::ReadModule($Destination)
    try {
        $body = $copy.GetType('Globals').Properties.Where({$_.Name -eq 'SavePath'})[0].GetMethod.Body
        if ($body.Instructions.Count -ne 2 -or $body.Instructions[0].Operand -cne $SaveDirectory) {
            throw "Save redirection failed for $SaveDirectory"
        }
    } finally { $copy.Dispose() }
}

function Initialize-WorkshopWorkspace {
    Assert-NoLinks @($scripts, $docs, $ready, $session, $clients)
    [IO.File]::WriteAllText($ready, 'preparing')
    $setup = Split-Path -Parent $PSScriptRoot
    New-Item -ItemType Directory -Force -Path $scripts, $docs | Out-Null
    $runtimeFiles = 'start-local.ps1', 'isolate_player.py', 'extract_game_tables.py', 'companion_mcp.py',
        'companion_bridge.py', 'companion_compact.py', 'knowledge.py', 'knowledge_mcp.py'
    foreach ($file in $runtimeFiles) {
        $destination = Join-Path $scripts $file
        Assert-NoLinks @($destination)
        Copy-Item -LiteralPath (Join-Path $PSScriptRoot $file) -Destination $destination
    }
    $rules = Join-Path $docs 'rules.md'
    Assert-NoLinks @($rules)
    Copy-Item -LiteralPath (Join-Path $setup 'docs/rules.md') -Destination $rules
    Write-Output 'WC_STAGE:tables'
    uv run --python 3.12 --script (Join-Path $scripts 'extract_game_tables.py') $game
    if ($LASTEXITCODE) { throw 'Unable to extract the installed game tables.' }
}

function Copy-Clients {
    # Robocopy uses status codes 1 through 7 for successful copies and differences.
    $PSNativeCommandUseErrorActionPreference = $false
    New-Item -ItemType Directory -Force -Path $session | Out-Null
    $clientModConfig = if ($WorkshopAI) {
        $config.Enabled = $true
        $config | ConvertTo-Json -Depth 20
    }
    $excludedFiles = 'boot.config', 'app.info', 'Witch.Core.dll', 'data.unity3d', 'steam_appid.txt',
        '*.sav', '*.lock', '*.lck', 'UnityLockfile'
    foreach ($seat in $seats) {
        if ($WorkshopAI) { Write-Output "WC_STAGE:$seat" }
        $client = Join-Path $clients $seat
        $data = Join-Path $client ($name + '_Data')
        $save = Join-Path $client 'SaveData'
        Assert-NoLinks @($client)
        if ((Test-Path -LiteralPath $client -PathType Container) -and
            (Get-ChildItem -LiteralPath $client -Recurse -Force -Attributes ReparsePoint)) {
            throw "Unexpected link inside $client"
        }
        New-Item -ItemType Directory -Force -Path $save, "$data/Mods/WitchCompanion/Scripts" | Out-Null
        if ($native) {
            $seatSession = Join-Path $session $seat
            Assert-NoLinks @($seatSession)
            New-Item -ItemType Directory -Force -Path $seatSession | Out-Null
        }
        # Keep the source installation and each client's existing SaveData out of the copy.
        & robocopy $game $client /E /XJ /XD "$source\Mods" SaveData /XF $excludedFiles /R:1 /W:1 /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { throw "Failed to stage $seat" }
        $boot = Get-Content -LiteralPath "$source/boot.config" -Encoding UTF8
        $boot = $boot | Where-Object { $_ -notmatch '^single-instance=' }
        [IO.File]::WriteAllLines("$data/boot.config", [string[]]@($boot))
        Set-TestSaveDirectory "$data/Managed/Witch.Core.dll" $save
        if ($WorkshopAI) {
            [IO.File]::WriteAllText("$data/Mods/WitchCompanion/ModConfig.json", $clientModConfig)
        } else {
            Copy-Item -LiteralPath $modConfig -Destination "$data/Mods/WitchCompanion/"
        }
        Copy-Item -LiteralPath $modEntry -Destination "$data/Mods/WitchCompanion/Scripts/"
        Copy-Item -LiteralPath "$package/Icon.png" -Destination "$data/Mods/WitchCompanion/"
        Write-Output "Verified $seat save path: $save"
    }
    $original = Get-Item -LiteralPath "$source/data.unity3d"
    $profile = if ($DebugPair) { 'Debug' } else { 'Local' }
    foreach ($seat in $seats) {
        $data = Join-Path "$clients/$seat" ($name + '_Data')
        $expected = if ($native) { "WitchCompanion - Native $seat" } else { "WitchCompanion - $profile *" }
        if (!(Test-Path -LiteralPath "$data/app.info") -or (Get-Content -LiteralPath "$data/app.info")[1] -notlike $expected -or
            !(Test-Path -LiteralPath "$data/data.unity3d") -or (Get-Item -LiteralPath "$data/data.unity3d").LastWriteTimeUtc -lt $original.LastWriteTimeUtc) {
            $options = @()
            if ($DebugPair) { $options += '--debug-pair' }
            if ($native) { $options += '--native' }
            uv run --python 3.12 --script (Join-Path $scripts 'isolate_player.py') $original.FullName @options
            if ($LASTEXITCODE) { throw 'Unable to isolate Unity settings.' }
            break
        }
    }
}

if ($WorkshopAI) {
    $lockPath = Join-Path $build 'workshop-prepare.lock'
    Assert-NoLinks @($project, (Join-Path $project 'build'), $build, $lockPath)
    New-Item -ItemType Directory -Force -Path $build | Out-Null
    try {
        $lock = [IO.File]::Open($lockPath, 'OpenOrCreate', 'ReadWrite', 'None')
    } catch [IO.IOException] {
        if (($_.Exception.GetBaseException().HResult -band 0xffff) -eq 32) {
            throw 'Another Workshop AI setup is already running.'
        }
        throw
    }
    try {
        Assert-GameProcesses
        Initialize-WorkshopWorkspace
        Copy-Clients
        [IO.File]::WriteAllText($ready, $config.ModVersion)
        Write-Output "MCP workspace: $project"
    } finally {
        $lock.Dispose()
    }
} else {
    & "$PSScriptRoot/build.ps1" -GameDirectory $game
    Copy-Clients
}
if ($native) {
    if ($InstallAI) {
        & "$PSScriptRoot/build.ps1" -GameDirectory $game -Deploy
        [IO.File]::WriteAllText("$source/Mods/WitchCompanion/ai-root.txt", $build)
    }
    if ($InstallAI -or ($WorkshopAI -and !$allowWorkshopHost)) {
        Write-Output 'Launch from Steam and add AI players in a normal multiplayer lobby.'
    }
    Write-Output "AI sessions: $session\ai1, ai2, ai3"
    # A successful update can leave robocopy's nonzero "extra files" status.
    exit 0
}
if ($PrepareOnly) { return }
$sessionId = [Guid]::NewGuid().ToString('N')
Get-ChildItem -LiteralPath $session -File -Filter 'host-*.quit' | Remove-Item
Set-CompanionVisibility $ShowCompanion.IsPresent
foreach ($seat in 'host','companion') {
    $client = Join-Path $clients $seat
    $arguments = "-screen-fullscreen 0 -screen-width 1120 -screen-height 630 -logFile ""$session\$seat.log"" -witch-seat $seat -witch-session $sessionId"
    if ($DebugPair) { $arguments += ' -witch-debug-pair' }
    $style = if (($seat -eq 'companion' -or $DebugPair) -and !$ShowCompanion) { 'Hidden' } else { 'Normal' }
    $process = Start-Process -FilePath "$client\$name.exe" -WorkingDirectory $client -ArgumentList $arguments -WindowStyle $style -PassThru
    Write-Output "$seat PID $($process.Id), log $session\$seat.log"
}
Write-Output "Session: $session"
if ($DebugPair) { Write-Output 'AI host enabled. Show both muted windows with ./scripts/start-local.ps1 -DebugPair -ShowCompanion.' }
else { Write-Output 'To show or hide the muted peer, run ./scripts/start-local.ps1 -ShowCompanion or -HideCompanion.' }
