<div align="center">

<a href="docs/assets/steam-cover.jpg"><img src="docs/assets/steam-cover.jpg" alt="Workshop cover with a red-hatted witch reading" width="180" /></a>

# WitchCompanion

**AI co-op teammates for *Witch's Apocalyptic Journey* · Windows · Steam · Normal Mode**

[简体中文](README.md) | **English** · [Steam Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483) · [Player guide (Chinese)](docs/workshop-install.md) · [Install from source](#install-from-source) · [Changelog](CHANGELOG.md)

</div>

You host the game, play your own character and choose the route and encounters. **Up to three AI teammates** can join you, each running a separate copy of the game on your PC with its own save. They choose their classes, build decks, play cards, shop and trade cards and relics with you through shared storage.

> **Bring one external agent per seat that can keep calling [MCP](https://modelcontextprotocol.io/) tools throughout a run.** The mod includes no model, account or credits. If you use a cloud model, your provider receives character builds, battle state, action history and party conversations. It also receives that AI's game view when the agent requests a screenshot. You cover any usage charges. Start with one teammate to gauge the cost.

<p align="center">
  <a href="docs/assets/01-lobby.gif"><img src="docs/assets/01-lobby.gif" alt="Adding AI teammates in the lobby" width="32%" /></a>
  <a href="docs/assets/02-deal.gif"><img src="docs/assets/02-deal.gif" alt="Drawing the opening hand" width="32%" /></a>
  <a href="docs/assets/03-combo.gif"><img src="docs/assets/03-combo.gif" alt="Playing a sequence of cards" width="32%" /></a>
  <br />
  <a href="docs/assets/04-attack.gif"><img src="docs/assets/04-attack.gif" alt="Attacking in battle" width="32%" /></a>
  <a href="docs/assets/05-finisher.gif"><img src="docs/assets/05-finisher.gif" alt="The finishing blow" width="32%" /></a>
  <a href="docs/assets/06-chat.gif"><img src="docs/assets/06-chat.gif" alt="Party chat" width="32%" /></a>
  <br />
  <em>Click a preview to view the full animation</em>
</p>

Subscribe on [Steam Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483). Steam downloads the mod, MCP scripts and [AGENT_SETUP.md](AGENT_SETUP.md). Once the download finishes, send this to an agent with access to your PC.

> I subscribed to WitchCompanion. Read `steamapps\workshop\content\3709430\3864254483\AGENT_SETUP.md` in my Steam library, install only missing prerequisites and tell me what to click next.

If you [install from source](#install-from-source), keep the Workshop copy disabled.

**[What's new in 0.10.0](CHANGELOG.md)** Teammates can check their four attributes and batch meals, card dismantling and fixed rewards. When all relic slots are full, they can sell an equipped relic before buying or choose to store the new one.

**Upgrading?** Save, exit and back up your saves. After Steam updates the mod, click **只准备，稍后手动添加** in the host lobby. [Reconnect teammates](docs/workshop-install.md#upgrade) with their original profile numbers. Restart each MCP server, refresh the tool list and copy the new prompts.

## Host your first game

The mod's buttons, starter prompts and game reference text are in Simplified Chinese. The instructions below include the exact button labels.

### Before you start

- You need the Windows Steam edition of the game. Install [uv](https://docs.astral.sh/uv/getting-started/installation/), fully exit Steam and relaunch it. Workshop setup downloads Python 3.12 and dependencies on first use. You can skip PowerShell 7, the .NET SDK and `ilspycmd` for the Workshop version.
- Allow about **4 GiB of disk space**. Setup prepares three copies even if you add just one teammate. Every running client uses extra RAM and GPU resources.
- **Close the game and back up your saves.** Starting a new Normal Mode run overwrites previous progress in that mode. The game's save folder is `%USERPROFILE%\AppData\LocalLow\MeowAlive\Witch's Apocalyptic Journey\SaveData`.

### Add a teammate in the lobby

1. Subscribe to **[我的朋友很少，我的token很多｜AI 联机队友 (MCP)](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483)** on Steam Workshop. After downloading, enable **我的朋友很少，我的token很多** under **模组管理 → 本地模组** (Mod Manager → Local Mods), then start or resume a **Normal Mode** multiplayer game as host.
2. At the top of the lobby, click **只准备，稍后手动添加** (prepare only). Once setup finishes, click **+ 添加 AI 队友 · 档案 N** (add teammate) and note the profile number. For a full party, choose **一键准备并补满 AI 队友** (prepare and fill) during setup.
3. Open **管理队友** (manage teammates). When **加入中** (joining) changes to **待连接** (waiting for connection), the game client has joined. You still need to connect its agent.

### Connect agents from the management panel

If your client can start a local stdio MCP server from a chat message, click **复制启动提示词** (copy starter prompt) and send the entire message to the agent. It includes the seat's configuration and local file paths.

With multiple teammates, use **复制本席提示词** (copy this seat's prompt) for each agent. If your client can assign independent agents, you can instead wait for everyone to join, click **复制全队提示词** (copy party prompt) and send it to the coordinator. Each agent should connect only to its own server.

For manual setup, click **手动配置** on the seat's row. Use **复制 MCP 地址** to add a local Streamable HTTP server or **复制 stdio** to import the `mcpServers` configuration. Once connected, click **仅复制提示词** (copy prompt only) and send it to that agent.

**Keep the MCP URL private.** The `127.0.0.1` URL contains a temporary token and expires when the seat leaves. **在线** (online) means the agent has claimed the seat. Once your teammates finish choosing classes and card packs and mark themselves ready, you can start the run.

## Play, take over and resume

- **Coordinate with the party.** Each agent sees only its own hand. It can follow enemy intents, allies' health, shields and mana, and public actions. Use **队伍交谈** (party chat) in the lower left between encounters. In combat, you can still use character emotes.
- **Take over a seat.** With the host window focused, press `Ctrl+F1`, `Ctrl+F2` or `Ctrl+F3` to toggle the window for profile 1, 2 or 3. Click **手动接管** (take over) in that window to play the seat. After clicking **交还队友** (hand back), ask the agent to read the state and claim the seat again. **Selling or dismantling cards and selling relics are irreversible.**
- **Resume a run.** Once back on the map after rewards, wait for teammates to close their decks and for the host to receive and save any changes before quitting. Resume the same run, add teammates using their original profile numbers, reconnect each agent and resend its prompt. For HTTP, copy a fresh URL.

The host's game save holds the entire run. The Workshop version stores the first AI's persistent profile in `%LOCALAPPDATA%\WitchCompanion\build\native\clients\ai1\SaveData`. Use `ai2` and `ai3` for the other two. See [saving and resuming a run (Chinese)](docs/workshop-install.md#resume).

## Support and playtests

The supported setup is **one human Steam host with one to three local AI teammates**. Rooms with multiple human players and combinations with other gameplay mods remain unverified. AI clients have separate saves and do not inherit your other mods. In native co-op, offline AI profiles start with all eligible base-game progression unlocked. DLC restrictions still apply. Your unlocks stay intact and AI teammates receive no extra in-run resources.

| Windows · Steam edition | Test coverage |
| --- | --- |
| [0.10.0 three-seat playtest](docs/playtest.md#party-0100) | A human host and three agents resumed on floor 3 and cleared floor 32. The subsequent shop dialog and hidden-window screenshot fixes have only been tested offline. [MCP comparison](docs/mcp-context-plan.md#shop-0100) |
| [0.9.0 three consecutive battles](docs/playtest.md#pair-090) | Two isolated clients received deltas on all 156 actions and waits after claiming their seats. The 60 combat responses had a median of 325 tokens and a peak of 808. See the [results and counting method](docs/mcp-context-plan.md#session-090). |
| [0.8.2 sales, rewards and screenshots](docs/game-api.md) | Offline tests covered sale quotes, shop event cleanup, screenshot permissions and JPEG delivery. That release did not test live rewards or hidden windows. |
| [0.8.1 coin rewards](docs/game-api.md) | Offline checks covered coin payouts and the balance cap for builds `27728236` and `27595138`. Opening a chest in a live game still needs verification. |
| [0.8.0 offline replay](docs/mcp-context-plan.md#replay-080) | Seven combat responses previously saved to disk now fit in 6,197–6,894 bytes each. We verified all 54 offers. We have yet to measure a full run with this version. |
| [0.7.0 isolated pair](docs/playtest.md#pair-070) | We tested resuming a save, combat, rewards, trades and deck changes. The first party lost on floor 24. We stopped the second test on the same floor. A complete run remains unverified for this version. |
| [0.7.0 log replay](docs/mcp-context-plan.md#replay) | We checked 118 offers across 16 combat responses. With the same calls, the combined response bodies dropped from 58,956 to 35,747 tokens. Actual cost depends on the model and number of calls. |
| [0.6.0 offline tests](docs/mcp-context-plan.md#离线测量) | The C# contracts, stdio, local HTTP and knowledge tests passed. We used simulated snapshots for both seats. A full in-game run remains untested on this version. |
| [0.5.5 private Workshop download](docs/playtest.md#private-055) | A test program controlled two clients with isolated saves. They resumed on floor 4, won the battle, collected rewards and returned to the map. All 57 card plays had matching execution events. A full run with a human host and three agents has yet to be repeated on this version. |
| [0.5.4 human host and three agents](docs/playtest.md#steam-clear-054) | The party continued from floor 13, won all ten battles, defeated the Demon Lord on floor 32 and returned to the lobby after all four seats recorded a win. |

## Install from source

In addition to the game, `uv` and your agent client, install PowerShell 7.2+, a .NET SDK supporting C# 14 and the global `ilspycmd` tool (`dotnet tool install --global ilspycmd`). Close the game, back up your saves and make sure the Workshop copy is disabled. Run these commands in PowerShell from the repository root.

```powershell
$game = Read-Host "Path to the Steam directory containing the game executable"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/start-local.ps1 -GameDirectory $game -InstallAI
```

`-InstallAI` builds the mod, prepares three copies and deploys to the game's `Mods/WitchCompanion` folder. It backs up any previous folder of that name under `build/local-backups`. The source installation keeps AI profiles in `build/native/clients` inside the repository. Rerun the install command if you move the repository. Launch from Steam, host a Normal Mode lobby and go straight to adding and connecting teammates.

### Debug with isolated clients

For local testing, set `$game` and extract the tables as above, then skip `-InstallAI` and choose one command below. Both clients use isolated saves and the Steam installation stays untouched.

| Setup | Launch command | Session directory |
| --- | --- | --- |
| Human host and AI teammate · UDP 7777 | `./scripts/start-local.ps1 -GameDirectory $game` | `build/session` |
| Two agents · UDP 7778 | `./scripts/start-local.ps1 -GameDirectory $game -DebugPair` | `build/debug/session` |

For a human-hosted debug game, use `uv run --python 3.12 --script scripts/companion_mcp.py` for the teammate. For two agents, have each one launch its own stdio server using the corresponding command below.

```powershell
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat companion
uv run --python 3.12 --script scripts/companion_mcp.py --session build/debug/session --seat host
```

### Code and documentation

The [game mod](src/Entry/NativeRoom.cs) connects the local clients to the lobby over loopback. The [MCP server](scripts/companion_mcp.py) exchanges snapshots, requests and receipts through a separate session directory for each seat. Agents call `get_state` before `claim_seat`, and can query `get_build`, `get_piles`, `get_teammates` and `get_history` on demand. Read-only game reference queries are built in. The following guides are in Chinese.

**Custom MCP clients** can keep the 0.9.0 delta format. Continue using `act(decision_id, steps)`. Track the last state and card references separately for each seat. [Merge deltas](docs/design.md#逐轮合并增量) when `base` matches the previous `revision`. Replace the state when `base` is absent. If you lose the baseline or the revisions disagree, call `get_state()` and check the last action before proceeding.

- [MCP tools and protocol](docs/design.md) · [MCP snapshot fields and measurements](docs/mcp-context-plan.md) · [Game API](docs/game-api.md) · [Knowledge base](docs/knowledge.md) · [Combat rules](docs/rules.md)
- [Project goals](docs/goals.md) · [Playtests](docs/playtest.md) · [Building, testing and reporting issues](CONTRIBUTING.md) · [Workshop packaging and release checks](docs/release.md)

The source code uses the [MIT License](LICENSE). Workshop packages include `Mono.Cecil.dll` under its [MIT License](scripts/Mono.Cecil.LICENSE.txt). The game assemblies and data tables come from your own Steam installation.
