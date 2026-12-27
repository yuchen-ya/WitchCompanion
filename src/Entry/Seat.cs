using System.Collections.Generic;
using System.Linq;
using System.Net;
using System.Net.Sockets;
using System.Reflection;
using System.Text.RegularExpressions;
using kcp2k;
using Mirror;
using Newtonsoft.Json.Linq;
using UnityEngine;
using Witch.Mod;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed class Seat(bool companion, bool debugPair, bool nativeHost = false,
    int ai = 0, string? humanId = null, ushort port = 0)
{
    private const string HostId = "91000000000000001";
    private const string CompanionId = "91000000000000002";
    private string localId = ai != 0 ? AiSlot.PlayerId(ai) : companion ? CompanionId : HostId;
    private bool initialized;
    private bool joining;
    private bool roomOpen;
    private bool starting;
    private bool openDebugRoom = debugPair && !companion;
    private SwitchButton? readyButton;
    private GameEntryUI? lobby;

    internal bool Connected { get; private set; }
    internal bool InLobby => lobby != null && lobby.isActiveAndEnabled && Window<GameEntryUI>() == lobby;
    internal string Status { get; private set; } = "Starting";

    internal void Install(ModConfig config)
    {
        config.AddMethodHookAfter(typeof(GameEntryUI), nameof(GameEntryUI.Init), context =>
        {
            lobby = (GameEntryUI)context.Target;
            starting = false;
            readyButton = lobby.transform.Find("ForeBack/Button").GetComponent<SwitchButton>();
            // Stop a one-person departure while the two network identities are syncing.
            if (!nativeHost && (companion || LobbyManager.Instance.CurrentLobbyModeType == "Normal"))
                readyButton.interactable = false;
        });
        // UpdateLobby resets the native ready map whenever another player joins.
        if (ai != 0)
            config.AddMethodHookAfter(typeof(GameEntryUI), nameof(GameEntryUI.UpdateLobby), context =>
            {
                if (ReferenceEquals(context.Target, lobby) && readyButton != null && readyButton.isOn &&
                    PlayerManager.Instance?.PlayerId == localId)
                    PlayerManager.Instance.CmdReady(true, localId);
            });
    }

    private static T? Window<T>() where T : UIBase =>
        UIManager.Instance.GetUI<T>(typeof(T).Name);

    private bool Initialize(LobbyManager manager)
    {
        // GameApp.StartGame replaces the offline ID when it loads the save.
        if (Window<MainMenuUI>() == null || !manager.IsNetworkStopped) return false;
        if (GameApp.STEAMBUILD || !GameApp.OFFLINE)
        {
            Status = "Requires offline test client";
            if (ai != 0) Application.Quit();
            return false;
        }
        if (Transport.active is not MultiplexTransport { transports: [KcpTransport kcp] })
        {
            Status = "KCP unavailable";
            return false;
        }

        var profile = Singleton<GameRuntimeData>.Instance;
        if (ai != 0)
        {
            kcp.Port = port;
            // Only isolated native guests reach this branch. The game's unlock
            // command respects DLC, but ShowCareer separately limits first runs.
            Commands.unlockall();
            if (profile.playCount == 0) profile.playCount = 1;
        }
        else if (debugPair) kcp.Port = 7778;
        LoopbackServer.Install(kcp);
        manager.maxConnections = 2;
        var config = Singleton<GameConfigManager>.Instance;
        config.PlayerName = ai != 0 ? AiSlot.DisplayName(null) : companion ? "Companion" : "Host";
        config.PlayerId = profile.PlayerId = localId;
        Debug.Log($"[WitchCompanion] {config.PlayerName} id={localId}");
        return true;
    }

    internal void Tick(bool hostRoomOpen)
    {
        Connected = roomOpen = false;
        if (!hostRoomOpen) joining = false;
        var manager = LobbyManager.Instance;
        if (manager == null || UIManager.Instance == null) return;
        if (nativeHost)
        {
            // The original game owns the Steam identity, save, start button and transport.
            var host = PlayerManager.Instance;
            if (!NetworkServer.activeHost || host == null || !host.isLocalPlayer || !host.isServer ||
                NetworkClient.localPlayer != host.netIdentity || string.IsNullOrEmpty(host.PlayerId) ||
                host.PlayerId != Singleton<GameConfigManager>.Instance.PlayerId ||
                RoleTable.Instance?.Id != host.PlayerId || manager.CurrentLobbyModeType != "Normal") return;
            localId = host.PlayerId;
            initialized = Connected = true;
            roomOpen = InLobby && GameServer.Instance.isAcceptJoin && NetworkServer.connections.Count < 4;
            Status = $"Host · {NetworkServer.connections.Count}/4";
            return;
        }
        if (!initialized)
        {
            initialized = Initialize(manager);
            if (!initialized) return;
        }

        var language = Window<LanguageUseUI>();
        if (language != null && manager.IsNetworkStopped)
        {
            Status = "Select language";
            if (companion || debugPair) language.ChangeChinese();
            return;
        }

        var local = PlayerManager.Instance;
        var players = local != null ? local.LobbyInfos?.AddedPlayers : null;
        bool verified = local != null && local.isLocalPlayer && local.isServer == !companion &&
            NetworkClient.isConnected && NetworkServer.active == !companion &&
            NetworkClient.localPlayer == local.netIdentity && local.PlayerId == localId &&
            RoleTable.Instance?.Id == localId && Singleton<GameConfigManager>.Instance.PlayerId == localId &&
            MapManager.Instance != null && MapManager.Instance.CurrentMode == "Normal" &&
            Transport.active is MultiplexTransport { transports: [KcpTransport] };
        Connected = verified && (ai != 0
            ? players != null && AiParty.Joined(players.Select(p => p?.Id ?? ""), humanId!, localId)
            : players is [{ Id: HostId }, { Id: CompanionId }] && (companion || NetworkServer.connections.Count == 2));
        roomOpen = !companion && verified && players is [{ Id: HostId }] &&
            InLobby && GameServer.Instance.isAcceptJoin && NetworkServer.connections.Count == 1;

        if (readyButton != null && (companion || manager.CurrentLobbyModeType == "Normal"))
            readyButton.interactable = Connected;
        if (Connected)
        {
            Status = ai == 0 ? $"KCP 2/2 · {localId}" :
                $"{players!.First(p => p.Id == localId).Name} · {players!.Count}/4";
            return;
        }
        if (!manager.IsNetworkStopped || manager.IsSwitchingConnection)
        {
            Status = roomOpen ? "KCP 1/2 · Waiting for peer" : "Checking room and identity";
            return;
        }

        if (!companion)
        {
            Status = "Open local co-op";
            if (openDebugRoom && Window<MainMenuUI>() != null && Window<ModeChoiceUI>() == null)
            {
                openDebugRoom = false;
                OpenRoom(resume: true);
            }
            return;
        }
        Status = joining ? "Joining local room" : "Waiting for host";
        if (hostRoomOpen && !joining && (Window<MainMenuUI>() != null || GameApp.Instance.IsHouseOpen))
        {
            joining = true;
            Commands.connect("127.0.0.1");
        }
    }

    internal void Draw()
    {
        if (nativeHost || companion || !initialized || !LobbyManager.Instance.IsNetworkStopped ||
            Window<LanguageUseUI>() != null || Window<ModeChoiceUI>() != null ||
            (Window<MainMenuUI>() == null && !GameApp.Instance.IsHouseOpen)) return;

        if (!GUI.Button(new Rect(Screen.width / GUI.matrix.m00 / 2 - 130, Screen.height / GUI.matrix.m11 - 62, 260, 40),
            "本机双人 · 普通模式  /  Host local co-op")) return;
        OpenRoom(resume: false);
    }

    private static void OpenRoom(bool resume)
    {
        // Fresh profiles otherwise enter the single-player tutorial. Keep its progress intact.
        var modes = UIManager.Instance.ShowUI<ModeChoiceUI>(nameof(ModeChoiceUI));
        modes.Init(startTutorialWhenFirstPlay: false);
        // A hidden debug host cannot answer the native Continue / New Game dialog.
        // Leave the normal host's decision untouched and never replace an existing debug save.
        if (resume && ModeChoiceUI.beforeSave.TryGetValue("Normal", out var save) && save != null)
            modes.ReturnGame("Normal");
        else
            modes.NormalMode();
    }

    private bool CanPrepare => Connected && InLobby && !starting && UIManager.Instance.WindowObj == null &&
        readyButton != null && readyButton.isActiveAndEnabled && readyButton.interactable &&
        (!companion || !readyButton.isOn) && RoleTable.Instance.Id == localId;

    private static bool Available(ShowCareer item) =>
        item != null && item.gameObject.activeSelf && !item.IsRandom && item.dataConfig != null &&
        !Singleton<GameConfigManager>.Instance.Dlc.IsBlockedItem(item.dataConfig);

    private bool CanReady()
    {
        var role = RoleTable.Instance;
        if (!companion && (lobby!.waitCount != 2 || GameEntryUI.selectedSave == null)) return false;
        if (Singleton<GameConfigManager>.Instance.Dlc.IsBlockedRole(role)) return false;
        // The server assigns a default career on join, before the player has opened
        // the preparation window. Only accept an actual local pick and its echo.
        return role.IsStarted || (GameEntryUI.career != null &&
            lobby!.showCareers.Any(item => Available(item) && item.dataConfig == GameEntryUI.career) &&
            PlayerManager.Instance.TryGetCachedLobbyCareerSelection(localId, out var selected, out bool random) &&
            !random && selected.InstanceID == GameEntryUI.career.InstanceID);
    }

    private IEnumerable<(string Slot, SwitchButton Button)> Origins()
    {
        foreach (var (slot, parent) in new[] { ("main", lobby!.MainParent), ("secondary", lobby.SecondParent) })
        {
            foreach (Transform child in parent)
            {
                var button = child.GetComponent<SwitchButton>();
                if (child.gameObject.activeSelf && button.interactable)
                    yield return (slot, button);
            }
        }
    }

    internal void Capture(JObject state, JObject player, JArray actions)
    {
        state["room_open"] = roomOpen;
        if (!initialized) return;
        var local = PlayerManager.Instance;
        player["id"] = local != null ? local.PlayerId : Singleton<GameConfigManager>.Instance.PlayerId;
        if (!InLobby || local == null) return;
        if (local.LobbyInfos?.AddedPlayers is { } roster)
            state["lobby"] = new JArray(roster.Select(p => new JObject { ["id"] = p?.Id, ["name"] = p?.Name }));
        if (!Connected) return;
        state["companion_ready"] = ai != 0 ? readyButton!.isOn :
            lobby!.waitCount == (nativeHost ? NetworkServer.connections.Count : 2);
        if (nativeHost) return;
        bool canPrepare = CanPrepare;
        if (canPrepare && CanReady()) actions.Add(new JObject { ["kind"] = "ready" });
        if (RoleTable.Instance.IsStarted) return;
        var preparation = new JObject
        {
            ["career_selected"] = lobby!.showCareers.Any(item => Available(item) && item.dataConfig == GameEntryUI.career),
            ["base_deck"] = BaseDeck(),
            ["starting_relics"] = new JArray(),
            ["equipment_hint"] = "普通模式开局没有遗物。进入冒险后在牌组调整卡牌，在营地个人背包调整遗物。",
            ["origin_hint"] = "主副本源各加 2 点并各附送两张牌。选择重复本源会使另一栏顺移。属性达到门槛时自动获得对应祝福。"
        };
        player["preparation"] = preparation;
        if (GameEntryUI.career != null) preparation["career"] = Career(GameEntryUI.career);
        if (GameEntryUI.partner != null) preparation["partner"] = Partner(GameEntryUI.partner);
        var profile = Singleton<GameRuntimeData>.Instance;
        if (profile.BuyedItems.ContainsKey("outsideshop_10") && profile.UsedBuyedItems.Contains("outsideshop_10"))
            preparation["profile_blessing"] = Blessing("blessing_35");
        var origins = Origins().ToList();
        var attributes = new JObject();
        preparation["origins"] = attributes;
        foreach (var (slot, button) in origins)
        {
            if (button.isOn) preparation[slot] = button.name;
            if (attributes[button.name] == null) attributes[button.name] = Origin(button.name);
        }
        CapturePacks(lobby.cardPackUI, preparation, canPrepare ? actions : null);
        if (!canPrepare) return;
        // Keep the native defaults available as explicit choices, including the first partner.
        foreach (var (slot, button) in origins)
        {
            var attribute = attributes[button.name]!;
            var choice = new JObject
            {
                ["kind"] = "configure_build", ["slot"] = slot, ["selected"] = button.isOn,
                ["instance_id"] = $"{slot}.{button.name}", ["attribute"] = button.name,
                ["name"] = attribute["name"], ["effect"] = attribute["effect"],
                ["upper_bound"] = attribute[slot + "_cap"], ["cards"] = attribute["cards"]
            };
            string other = slot == "main" ? "secondary" : "main";
            if ((string?)preparation[other] == button.name)
                choice["also_changes"] = new JObject { [other] = attribute["next"] };
            actions.Add(choice);
        }
        foreach (var item in lobby.showPartners.Where(Available))
        {
            var choice = Partner(item.dataConfig);
            choice["kind"] = "configure_build";
            choice["slot"] = "partner";
            choice["selected"] = item.dataConfig == GameEntryUI.partner;
            actions.Add(choice);
        }
        foreach (var item in lobby.showCareers.Where(Available))
        {
            if (item.dataConfig == GameEntryUI.career) continue;
            var choice = Career(item.dataConfig);
            choice["kind"] = "choose_career";
            actions.Add(choice);
        }
    }

    // CardPackUI filters locked and automatic packs, then saves its local
    // selection to GameRuntimeData on departure.
    private static void CapturePacks(CardPackUI packs, JObject preparation, JArray? actions)
    {
        const int minimum = 6; // CardPackUI.SetPackEnabled includes the basic packs.
        var choices = new JArray();
        preparation["pack_min"] = minimum;
        preparation["packs"] = choices;
        foreach (var pack in packs.TotalCardPack)
        {
            string id = pack["Id"];
            bool selected = packs.UseCardPack.Contains(id);
            bool basic = pack["Type"] == "Basic";
            choices.Add(new JObject
            {
                ["definition_id"] = id, ["name"] = pack.Localize("Name"),
                ["selected"] = selected, ["basic"] = basic
            });
            if (actions == null || basic || (selected && packs.UseCardPack.Count <= minimum)) continue;
            actions.Add(new JObject
            {
                ["kind"] = "configure_build", ["slot"] = "pack", ["definition_id"] = id,
                ["instance_id"] = PackAction(id, !selected), ["enable"] = !selected
            });
        }
    }

    private static string PackAction(string id, bool enable) => (enable ? "pack.on." : "pack.off.") + id;

    private static string ConfigurePack(GameEntryUI lobby, string action)
    {
        var packs = lobby.cardPackUI;
        foreach (var item in packs.ItemPrefab.transform.parent.GetComponentsInChildren<CardPackItem>(true))
        {
            if (!item.gameObject.activeSelf || item.dataConfig == null) continue;
            string id = item.dataConfig.data["Id"];
            bool enable = !packs.UseCardPack.Contains(id);
            if (action != PackAction(id, enable)) continue;
            // Unity only calls CardPackUI.OnDestroy (which commits the pack
            // selection) if the panel has been active in the hierarchy.
            lobby.OpenChoice();
            bool wasActive = packs.gameObject.activeSelf;
            try
            {
                packs.gameObject.SetActive(true);
                if (!packs.isActiveAndEnabled || !packs.SetPackEnabled(id, enable)) return "stale";
                item.SetSwitchStateSilently(enable);
                packs.DataUpdate();
                return packs.UseCardPack.Contains(id) == enable ? "submitted" : "unconfirmed";
            }
            finally
            {
                packs.gameObject.SetActive(wasActive);
                lobby.CloseWindow();
            }
        }
        return "stale";
    }

    // Preview the rows read by NormalMapManager.InitRoleTable and GameEntryUI.NormalGame.
    // Do not instantiate DataConfig for previews: its initializer can execute scripts.
    private static JObject Card(string id, int count = 1) => new()
    {
        ["definition_id"] = id, ["count"] = count,
        ["name"] = Singleton<GameConfigManager>.Instance.GetOne(DataType.Card, id).Localize("Name")
    };

    private static JArray BaseDeck() => new(
        Card("card_1", 3), Card("card_2", 4), Card("burningcard_1"),
        Card("card_4"), Card("card_3"), Card("burningcard_2"));

    private static JObject Blessing(string id)
    {
        var data = Singleton<GameConfigManager>.Instance.GetOne(DataType.Bless, id);
        return new JObject
        {
            ["definition_id"] = id.Replace("*", ""), ["name"] = data.Localize("Name"),
            ["effect"] = data.Localize("Description")
        };
    }

    private static JObject Origin(string key)
    {
        var role = RoleTable.Instance;
        // SelectVar uses a different order from the blessing table's column order.
        var (column, next, first, second) = key switch
        {
            "Strength" => (1, "Wisdom", "burningcard_2", "elementscard_9"),
            "Wisdom" => (3, "Perceive", "card_3", "elementscard_1"),
            "Perceive" => (4, "Lucky", "universalcard_16", "card_6"),
            "Lucky" => (2, "Strength", "card_5", "card_9"),
            _ => throw new System.ArgumentOutOfRangeException(nameof(key))
        };
        var talents = new JArray();
        for (int i = 0; i < 4; i++)
        {
            var blessing = Blessing("blessing_" + (100 + i * 4 + column));
            blessing["threshold"] = (i + 1) * 10;
            talents.Add(blessing);
        }
        // RoleTable.GetVarUpperBound uses ChooseVars, which is not populated until departure.
        int? limit = GameEntryUI.career != null && GameEntryUI.career.data.TryGetValue(key + "UpperBound", out var value)
            && int.TryParse(value, out int cap) && cap > 0 ? cap : null;
        return new JObject
        {
            ["name"] = key.Localize("TopBarUI"), ["effect"] = (key + "Msg").Localize("Tips"),
            ["base"] = role.VarsMap[key], ["bonus"] = 2, ["next"] = next,
            ["main_cap"] = limit ?? role.MainVarUpperBound, ["secondary_cap"] = limit ?? role.SecondaryVarUpperBound,
            ["other_cap"] = limit ?? role.OtherVarUpperBound, ["talents"] = talents,
            ["cards"] = new JArray(Card(first), Card(second))
        };
    }

    private static JObject Career(DataConfig career)
    {
        var item = BuildSnapshot.Definition(career);
        item["name"] = career.data.Localize("Name");
        item["title"] = career.data.Localize("Title");
        item["max_hp"] = int.Parse(career.data["SanMax"]) + Singleton<GameRuntimeData>.Instance.Gain["exMaxHp"];
        var skills = new JArray();
        foreach (string type in new[] { "Action", "Passive" })
        {
            for (int i = 1; i <= 3 && skills.Count < 3; i++)
            {
                string text = career.data.Localize(type + i);
                if (string.IsNullOrEmpty(text)) break;
                var skill = new JObject
                {
                    ["type"] = type, ["effect"] = Regex.Replace(text, "</?(name|des|cd)>", " ").Trim()
                };
                if (type == "Action" && career.data.TryGetValue("Skill" + i, out var id) && !string.IsNullOrEmpty(id))
                    skill["definition_id"] = id.Replace("*", "");
                skills.Add(skill);
            }
        }
        item["skills"] = skills;
        return item;
    }

    private static JObject Partner(DataConfig partner)
    {
        var item = BuildSnapshot.Definition(partner);
        item["name"] = partner.data.Localize("Name");
        item["blessing"] = Blessing(partner.data["Bless"]);
        return item;
    }

    internal string Execute(JObject command)
    {
        if (!CanPrepare) return "stale";
        string? kind = (string?)command["kind"];
        if (kind == "ready")
        {
            if (!CanReady()) return "stale";
            starting = !companion;
            lobby!.ChangeReady(true);
            return starting || readyButton!.isOn ? "submitted" : "unconfirmed";
        }
        if (kind is not ("choose_career" or "configure_build")) return "rejected";
        if (RoleTable.Instance.IsStarted) return "stale";
        string? id = (string?)command["instance_id"];
        if (kind == "configure_build")
        {
            if (id?.StartsWith("pack.", System.StringComparison.Ordinal) == true)
                return ConfigurePack(lobby!, id);
            foreach (var (slot, button) in Origins())
            {
                if (id != $"{slot}.{button.name}") continue;
                lobby!.OpenChoice();
                lobby.SelectVar(button.name, slot == "main" ? "Main" : "Second");
                lobby.CloseWindow();
                return button.isOn ? "submitted" : "unconfirmed";
            }
        }
        var choices = kind == "choose_career" ? lobby!.showCareers : lobby!.showPartners;
        var choice = choices.FirstOrDefault(item => Available(item) && item.dataConfig.InstanceID == id);
        if (choice == null) return "stale";
        lobby.OpenChoice();
        lobby.ShowDetail(choice, choice.belong);
        lobby.CloseWindow();
        var selected = kind == "choose_career" ? GameEntryUI.career : GameEntryUI.partner;
        return selected == choice.dataConfig ? "submitted" : "unconfirmed";
    }

    // kcp2k's standard Start binds to all network adapters. Keep the native KCP
    // session and Mirror callbacks, replacing just the listener in test clients.
    internal sealed class LoopbackServer(KcpTransport transport, KcpConfig settings) : KcpServer(
        (id, endpoint) => transport.OnServerConnectedWithAddress(id, endpoint.Address.ToString()),
        (id, segment, channel) => transport.OnServerDataReceived(id, segment, KcpTransport.FromKcpChannel(channel)),
        id => transport.OnServerDisconnected(id),
        (id, error, reason) => transport.OnServerError(id, KcpTransport.ToTransportError(error), reason),
        settings)
    {
        internal static void Install(KcpTransport transport)
        {
            const BindingFlags flags = BindingFlags.Instance | BindingFlags.NonPublic;
            var settings = (KcpConfig)typeof(KcpTransport).GetField("config", flags)!.GetValue(transport)!;
            settings.DualMode = false;
            typeof(KcpTransport).GetField("server", flags)!.SetValue(transport, new LoopbackServer(transport, settings));
        }

        public override void Start(ushort port)
        {
            socket = new Socket(AddressFamily.InterNetwork, SocketType.Dgram, ProtocolType.Udp);
            socket.Bind(new IPEndPoint(IPAddress.Loopback, port));
            transport.Port = (ushort)((IPEndPoint)socket.LocalEndPoint).Port;
            socket.Blocking = false;
            kcp2k.Common.ConfigureSocketBuffers(socket, config.RecvBufferSize, config.SendBufferSize);
        }
    }
}
