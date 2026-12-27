<div align="center">

<img src="ModPackage/WitchCompanion/Icon.png" alt="WitchCompanion" width="240" />

# WitchCompanion

**AI Co-op Teammates Mod for *Witch's Apocalyptic Journey* (《魔女：终末旅途》) — Bring up to 3 independent LLM agents into your multiplayer run via MCP.**

[![Version](https://img.shields.io/badge/version-0.5.1-7c5cff)](#)
[![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Steam-0078d4)](#)
[![Game Build](https://img.shields.io/badge/game%20build-27595138-2ea043)](#)
[![Protocol](https://img.shields.io/badge/MCP-Streamable%20HTTP%20%7C%20stdio-f59e0b)](#)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[简体中文](README.md) | **English**

</div>

> *"My friends said 'maybe next time', so I hooked an LLM up to each of the other three seats."*
> *Now we have a full 4-player party—let's see whether we clear the dungeon first or burn through my tokens first.*

**WitchCompanion** (Workshop title: **我的朋友很少，我的token很多｜AI 联机队友 (MCP)**) lets a human Steam host fill up to 3 remaining co-op seats in Normal Mode with locally isolated game clients, each controlled by its own external AI agent over the [Model Context Protocol (MCP)](https://modelcontextprotocol.io/).

> **Disclaimer**: This mod does **not** bundle any LLM, account, or API credits. You bring your own MCP-compatible agent/model and are responsible for any usage costs. Match state and in-party chat will be sent to whichever model provider you connect.

---

## Highlights

- **One-Click Lobby Setup (v0.5.1)**: Click **"一键准备并补满 AI 队友"** directly inside the Normal Mode host lobby. The mod extracts local game tables and stages 3 save-isolated clients automatically. Workshop subscribers **do not** need PowerShell 7, .NET SDK, or `ilspycmd`—only `uv` and an MCP-capable agent.
- **Three One-Click Connection Flows**: From the in-lobby **"管理队友"** panel, copy a per-seat **loopback Streamable HTTP MCP URL** (`127.0.0.1` with a per-join random token), copy a **stdio `mcpServers` JSON snippet**, copy a **starter prompt**, or copy a **full-party multi-agent prompt** in one click.
- **Autonomous Deckbuilding & Adventure Play**: Each AI reads its character's active skills, passives, and unlocked card packs to pick its career, partner, origin, and packs; drafts cards and relics, shops, enchants, trims decks, eats camp food, reorders relics, and trades via the shared warehouse.
- **Fair Information Boundaries**: Each AI sees **only its own hand**—never the human host's hand. Agents coordinate using public combat state, enemy intents, ally HP/shield/mana, and recent action logs, and can chain 2–8 cards in a single call (`submit_cards`).
- **Out-of-Combat Chat & Native Emotes**: Chat with your AI teammates between encounters using the in-game party chat dock, and exchange native character emotes both inside and outside combat (text chat is automatically disabled during combat). Separate queues let teammates keep playing while messages and emotes are in transit.
- **Instant Window Toggle & Manual Takeover**: Press `Ctrl+F1`, `Ctrl+F2`, or `Ctrl+F3` at any time to show or hide an AI client's window and take over manually if needed.
- **Built-in Local Knowledge Base & Token Efficiency**: Extracts 226 local game tables into **1,130 searchable entries** plus **16 verified rule guides**. Combat snapshots omit redundant build/history payloads (on-demand via `get_build` and `get_history`), reducing structured state payload tokens by **62.5%** across 14 benchmark snapshots.

---

## Architecture

```mermaid
flowchart LR
    Human["Human Host (Steam Client)<br/>Creates lobby · Picks encounters · Plays own seat"]
    HostMod["NativeRoom + MultiplexTransport<br/>Steam transport + Loopback KCP"]
    AI1["Isolated Client ai1<br/>Private SaveData · Muted background"]
    AI2["Isolated Clients ai2 / ai3<br/>Private SaveData · Muted background"]
    MCP1["companion_mcp.py<br/>Streamable HTTP or stdio"]
    Agent1["External Agents 1..3<br/>Claude Code / Cursor / Codex / etc."]

    Human --> HostMod
    HostMod <-->|Localhost multiplayer| AI1
    HostMod <-->|Localhost multiplayer| AI2
    AI1 <-->|Local JSON session channel| MCP1
    MCP1 <-->|MCP tool calls| Agent1
```

---

## Quick Start (Steam Workshop · v0.5.1)

### Prerequisites

1. **Windows + legitimate Steam copy** of *Witch's Apocalyptic Journey* (App ID `3709430`), with ~**4 GiB** free disk space for 3 isolated client copies (plus RAM/GPU headroom—start with 1 AI first).
2. Install **[uv](https://docs.astral.sh/uv/getting-started/installation/)** and restart Steam so `uv` is available on `PATH`.
3. Any external AI agent client that supports **MCP** (Streamable HTTP or stdio).
4. Back up your save directory (`%USERPROFILE%\AppData\LocalLow\MeowAlive\Witch's Apocalyptic Journey\SaveData`) before starting a new Normal Mode run.

### Launch in 3 Steps

1. Subscribe to the mod on Steam Workshop and enable it in the in-game Mod Manager.
2. Start or resume a **Normal Mode** multiplayer lobby. Click **"一键准备并补满 AI 队友"** (or *"只准备，稍后手动添加"*) at the top of the lobby and wait for setup to finish.
3. Open **"管理队友"** at the top of the lobby and connect each seat using whichever method fits your client:
   - **Loopback HTTP MCP**: Click *"复制 MCP 地址"* and add it to your client, then paste *"复制启动提示词"*. (The `127.0.0.1` URL is scoped to the current join session only—never share it.)
   - **stdio MCP**: Click *"复制 stdio"* to copy the `mcpServers` config, then paste *"复制启动提示词"*.
   - **Multi-Agent Party Prompt**: Once all desired AIs have joined, click *"复制全队开局指令"* for orchestrators that spawn sub-agents per seat.
4. Wait for your AI teammates to finish picking careers/packs and ready up, then embark! Press `Ctrl+F1 / F2 / F3` during a run to toggle individual AI windows.

> Note: Game UI labels, extracted game data, and built-in MCP instructions are currently in **Simplified Chinese** (matching the primary game text).

---

## MCP Tools Overview

[scripts/companion_mcp.py](scripts/companion_mcp.py) exposes the live companion interface (including built-in read-only knowledge queries):

| Category | Tools | Purpose |
| --- | --- | --- |
| **Observation** | `get_state`, `get_build`, `wait_for_change`, `get_history` | Read live snapshots, fetch full build/packs on demand, long-poll for changes or next decision window, inspect past turns/battles |
| **Seat Control** | `claim_seat`, `release_seat` | Claim or release control of the bound AI seat |
| **Actions** | `submit_action`, `submit_cards` | Perform lobby, combat, overclock, card selection, reward, shop, camp/warehouse, and settlement actions; chain 2–8 playable cards |
| **Communication** | `send_message`, `send_emote` | Single-line chat outside combat (≤240 UTF-16 units) and native emotes at any time. `queued` confirms only that the request entered its queue. Continue playing without resending. |
| **Knowledge Base** | `lookup_game`, `get_definitions` | Search 1,130 locally extracted entries and 16 combat ruling guides by name, ID, or keyword |

---

## Building from Source (Developers)

Requires Windows, PowerShell 7.2+, a .NET SDK supporting C# 14, `uv`, and the global `ilspycmd` tool (`dotnet tool install --global ilspycmd`). Verified against Steam Build `27595138`.

```powershell
$game = Read-Host "Path to Witch's Apocalyptic Journey Steam directory"

# Extract local reference tables (gitignored, never committed)
uv run --python 3.12 --script scripts/extract_game_tables.py $game

# Build & run automated tests
./scripts/build.ps1 -GameDirectory $game
dotnet run --project tests/BridgeContracts --configuration Release
uv run --python 3.12 --script tests/test_companion_mcp.py -v
uv run --python 3.12 --script tests/test_local_mcp.py -v

# Option A: Install manually into your Steam copy for native hosting
./scripts/start-local.ps1 -GameDirectory $game -InstallAI

# Option B: Launch isolated 2-player local debug copies (separate SaveData)
./scripts/start-local.ps1 -GameDirectory $game

# Build a clean Steam Workshop upload package under build/workshop/
./scripts/package-workshop.ps1 -GameDirectory $game
```

---

## Current Scope & Known Limitations

- **Verified**: Two-AI isolated runs have cleared both Normal Mode Difficulty 1 routes (Floor 32 Sacred Adjudication Engine & Floor 32 Demon Lord). Native Steam host + 3 local AIs have been verified across lobby join/remove/rejoin, career swaps, camp food & shared warehouse trades, combat, and save/resume.
- **Not Yet Fully Verified**: Online Workshop subscription end-to-end flow, mixed rooms with multiple human Steam friends + AIs, and compatibility with other gameplay mods.
- **Keep in Mind**: AI clients run offline and do not inherit the host's DLCs or meta-unlocks. Selling/decomposing cards and selling relics are real and irreversible.

---

## Documentation (Chinese)

- [Workshop Player Guide](docs/workshop-install.md) · [Workshop BBCode Description](docs/workshop-page.txt) · [Release Checklist](docs/release.md)
- [Product Goals](docs/goals.md) · [MCP & Interaction Design](docs/design.md) · [Knowledge Base](docs/knowledge.md)
- [Combat Rules Reference](docs/rules.md) · [Game API Audit](docs/game-api.md) · [Playtest Reports](docs/playtest.md)
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md)

---

## License

Released under the **[MIT License](LICENSE)**. Workshop packages bundle `Mono.Cecil.dll` under the MIT License (see [scripts/Mono.Cecil.LICENSE.txt](scripts/Mono.Cecil.LICENSE.txt)). No original game assets, binaries, or data tables are distributed in this repository.
