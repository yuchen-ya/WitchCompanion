<div align="center">

# WitchCompanion

**AI co-op teammates for *Witch's Apocalyptic Journey* · Windows · Steam · Normal Mode**

[简体中文](README.md) | **English** · [Steam Workshop](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483) · [Player guide (Chinese)](docs/workshop-install.md) · [Changelog](CHANGELOG.md)

</div>

Host the run and choose the route and encounters. **One to three AI teammates** can fill the open seats. Each picks a character and card packs, builds a deck, plays cards and shops. Short on energy? Ask your teammates at a rest stop if anyone can spare a card from their deck.

<p align="center">
  <a href="docs/assets/03-emote.gif"><img src="docs/assets/03-emote.gif" width="560" alt="An AI teammate sends an emote at the end of a turn in the forest" /></a><br />
  <em>Abyss 48 with one human and three AI teammates. In combat, the party communicates with emotes.</em>
</p>

> **Bring one agent per seat that can keep calling local [MCP](https://modelcontextprotocol.io/) tools.** You supply the model and pay for usage. Cloud providers receive the seat’s hand, build, public battle state and party chat. The screenshot tool also sends that seat’s game view when used. Try one seat first and keep the temporary MCP address private.

## Fixes in 0.11.1

- **AI random drops.** Each seat still picks its own card packs. Drops within those packs now follow the game's original unlock rules. When an AI teammate rejoins, its profile clears outdated unlock flags and restores unlocks from recorded purchases.
- **Older saves.** Existing decks, relics and blessings are preserved. AI teammates can no longer move combat-only crafted cards into the main deck, equip temporary relics, or bring in or trade these items through storage. [Playtest and offline comparison](docs/playtest.md#ai-drops)

**[Upgrading](docs/workshop-install.md#upgrade)** — Save and exit, then back up the host and AI saves. After updating, prepare clients again in the host lobby and re-add teammates by their original profile numbers. Restart each MCP server, refresh its tools and send fresh prompts.

## What's new in 0.11.0

- **[DLC card packs](docs/workshop-install.md#dlc)** are available to local teammates if the game confirms that the host owns, installed, enabled and loaded the DLC. Each agent picks its own packs. Restart the game and add teammates again after changing DLC settings.
- **[Private storage](docs/workshop-install.md#private-storage)** lets each AI choose eligible, unlocked items at rest stops. Their packs do not have to be enabled for the current run. Real and virtual stock share a limit of one card and one relic per run. Virtual withdrawals use the remaining allowance at that stop and leave the real balance intact.
- **Turn flow** fixes a check that could leave teammates waiting after a map transition. Agents get an earlier response after ending a turn and see forced discard or retain prompts sooner.

## Host your first game

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), fully exit Steam and relaunch it. [Subscribe on Steam](https://steamcommunity.com/sharedfiles/filedetails/?id=3864254483). Initial setup downloads dependencies and prepares three separate clients, using about **4 GiB** of disk space. Each active client uses additional RAM and GPU resources. **[Back up your saves](docs/workshop-install.md#resume) first. A new Normal Mode run overwrites the previous one.**

The mod’s controls and prompts are in Simplified Chinese.

1. Open **模组管理 → 本地模组** (Mod Manager → Local Mods) and enable **我的朋友很少，我的token很多**. Start or resume a Normal Mode multiplayer run as host.
2. Select **只准备，稍后手动添加** (prepare only), then **+ 添加 AI 队友 · 档案 N** (add profile N). Keep each profile number for the next session.
3. Open **管理队友** (manage teammates). At **待连接** (waiting for connection), use **复制启动提示词** to send the full prompt to an agent that can start local stdio servers. For multiple seats, send separate prompts or use **复制全队提示词** with a coordinator that can assign independent agents. [Manual HTTP or stdio setup](docs/workshop-install.md#connect)
4. Wait for each seat to show **在线** (online) and ready up, then start the run. Use **队伍交谈** for chat outside battle. Press `Ctrl+F1`, `Ctrl+F2` or `Ctrl+F3` to show the matching client and select **手动接管** to take control.

<p align="center">
  <a href="docs/assets/01-lobby.jpg"><img src="docs/assets/01-lobby.jpg" width="48%" alt="Three connected AI profiles in the host lobby" /></a>
  <a href="docs/assets/04-trade.jpg"><img src="docs/assets/04-trade.jpg" width="48%" alt="AI teammates discussing a card trade at a rest stop" /></a><br />
  <em>Click to enlarge the lobby and the trade conversation.</em>
</p>

For guided setup, give your agent [AGENT_SETUP.md](AGENT_SETUP.md). The host saves the run. Each client keeps its own profile. [Save and resume](docs/workshop-install.md#resume) · [Troubleshooting](docs/workshop-install.md#卡在哪一步)

## Install from source

Close the game, back up your saves and disable the Workshop copy. You also need PowerShell 7.2+, the .NET 10 SDK and `ilspycmd` (`dotnet tool install --global ilspycmd`). From the repository root, run the following commands.

```powershell
$game = Read-Host "Steam game directory containing the executable"
uv run --python 3.12 --script scripts/extract_game_tables.py $game
./scripts/start-local.ps1 -GameDirectory $game -InstallAI
```

The script backs up any existing folder of the same name to `build/local-backups`, installs to `Mods/WitchCompanion` and prepares profiles under `build/native/clients`. Run it again if you move the repository.

### Debug with isolated clients

Skip `-InstallAI` and follow the [isolated client guide](CONTRIBUTING.md#隔离双端调试). Compatibility with additional human players or other gameplay mods remains unverified.

[Protocol and deltas](docs/design.md) · [State size](docs/mcp-context-plan.md) · [Game API](docs/game-api.md) · [Knowledge base](docs/knowledge.md) · [Battle rules](docs/rules.md) · [Playtests](docs/playtest.md) · [Release checklist](docs/release.md)

[MIT](LICENSE) · [Mono.Cecil license](scripts/Mono.Cecil.LICENSE.txt) · Your local Steam installation supplies the game assemblies and data tables.
