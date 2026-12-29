using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using Data.Save;
using kcp2k;
using Mirror;
using Mirror.FizzySteam;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.InputSystem;
using Witch.UI;
using Witch.UI.Window;
using Debug = UnityEngine.Debug;

namespace WitchCompanion;

// Runs only in the original player. Never starts a lobby or changes the local player.
internal sealed class NativeRoom : MonoBehaviour
{
    private readonly AiParty party = new();
    private readonly Dictionary<AiSlot, Process> clients = new();
    private readonly Dictionary<AiSlot, McpLink> links = new();
    private string root = "";
    private WorkshopSetup? setup;
    private bool prepared;
    private GameEntryUI? fillLobby;
    private AiSlot? manualSlot;
    private AiSlot? pendingCopy;
    private string? notice;
    private float noticeUntil;
    private KcpTransport? loopback;
    private string? error;
    private bool managing;

    internal void Initialize(Witch.Mod.ModConfig config, string directory, bool workshop)
    {
        root = directory;
        SaveMapDeckChanges(config);
        if (workshop)
            setup = new WorkshopSetup(config.DirectoryName, config.ModVersion,
                Directory.GetParent(Application.dataPath).FullName, root);
        prepared = setup?.Prepared() ?? true;
        gameObject.AddComponent<CompanionDriver>().StartSession(config, Path.Combine(root, "session"),
            Guid.NewGuid().ToString("N"), false, nativeSeat: new Seat(false, false, nativeHost: true), hostParty: party);
    }

    private void SaveMapDeckChanges(Witch.Mod.ModConfig config)
    {
        // Closing OutDeckUI on the map sends one role to the host. The normal
        // map checkpoint has usually finished by then. Do not start a second
        // CollectRoleTables: that would replace the pending save callback.
        RoleTable? changed = null;
        config.AddMethodHookBefore(typeof(GameServer), nameof(GameServer.ReceiveRoleTable), context =>
        {
            changed = null;
            var server = (GameServer)context.Target;
            if (!NetworkServer.activeHost || !server.IsRoleTableSynced || server.isAcceptJoin ||
                context.Arguments[0] is not RoleTable { IsStarted: true } role ||
                !party.Slots.Any(slot => slot.Id == role.Id) ||
                !server.RoleTables.TryGetValue(role.Id, out var previous) ||
                MapManager.Instance == null || MapManager.Instance.CurrentMode != "Normal" ||
                UIManager.Instance.GetUI<MapSelectUI>(nameof(MapSelectUI)) == null) return;

            if (!previous.cardList.Select(c => c.InstanceID).SequenceEqual(role.cardList.Select(c => c.InstanceID)) ||
                !previous.UnCardList.Select(c => c.InstanceID).SequenceEqual(role.UnCardList.Select(c => c.InstanceID)))
                changed = role;
        });
        config.AddMethodHookAfter(typeof(GameServer), nameof(GameServer.ReceiveRoleTable), _ =>
        {
            if (changed == null) return;
            var role = changed;
            changed = null;
            if (GameSaveManager.GetNowSave()?.roleTable.TryGetValue(role.Id, out var saved) == true &&
                ReferenceEquals(saved, role))
                GameSaveManager.Save();
        });
    }

    private string Channel(int number) => Path.Combine(root, "session", $"ai{number}");
    private string QuitFile(AiSlot slot) => Path.Combine(Channel(slot.Number), $"host-{slot.Session}.quit");

    private void Stop(AiSlot slot)
    {
        fillLobby = null;
        slot.CloseDlcOffer();
        CloseLink(slot);
        if (!File.Exists(QuitFile(slot))) File.WriteAllText(QuitFile(slot), "");
    }

    private void CloseLink(AiSlot slot)
    {
        if (pendingCopy == slot) pendingCopy = null;
        if (links.Remove(slot, out var link)) link.Dispose();
    }

    private void OnApplicationQuit()
    {
        foreach (var slot in party.Slots) Stop(slot);
    }

    private void Update()
    {
        if (setup?.Finished() == true)
        {
            prepared = setup.Failure == null;
            if (!prepared)
            {
                fillLobby = null;
                error = setup.Failure!.Contains("Install uv") ? "未找到 uv，请安装后重启 Steam" : "准备失败，请检查网络和磁盘空间";
                Debug.LogError($"[WitchCompanion] {setup.Failure}");
            }
        }
        var keyboard = Keyboard.current;
        for (int i = party.Slots.Count - 1; i >= 0; i--)
        {
            var slot = party.Slots[i];
            var process = clients[slot];
            if (process.HasExited)
            {
                fillLobby = null;
                slot.CloseDlcOffer();
                CloseLink(slot);
                if (!File.Exists(QuitFile(slot))) error = $"档案 {slot.Number} 已退出，检查 companion.log";
                File.Delete(QuitFile(slot));
                process.Dispose();
                clients.Remove(slot);
                if (manualSlot == slot) manualSlot = null;
                party.Slots.RemoveAt(i);
            }
            else if (!NetworkServer.activeHost || GameServer.Instance == null ||
                (!GameServer.Instance.isAcceptJoin && !GameServer.Instance.LobbyInfo.AddedPlayers.Any(p => p.Id == slot.Id)))
                Stop(slot);
            else if (Application.isFocused && keyboard != null && keyboard.ctrlKey.isPressed &&
                keyboard[Key.F1 + (slot.Number - 1)].wasPressedThisFrame)
                ToggleWindow(Path.Combine(Channel(slot.Number), "companion.show"));
            if (links.TryGetValue(slot, out var link) && link.Exited)
            {
                CloseLink(slot);
                error = $"档案 {slot.Number} 的 MCP 已停止，请检查 uv 和网络后重试";
            }
        }
        if (clients.Count == 0) managing = false;
        if (fillLobby != null && (!NetworkServer.activeHost || !fillLobby.isActiveAndEnabled ||
            GameServer.Instance == null || !GameServer.Instance.isAcceptJoin))
            fillLobby = null;
        if (!managing || !Application.isFocused) pendingCopy = null;
    }

    private static void ToggleWindow(string marker)
    {
        if (File.Exists(marker)) File.Delete(marker);
        else File.WriteAllText(marker, "");
    }

    private void OnGUI()
    {
        if (!NetworkServer.activeHost || LobbyManager.Instance == null ||
            LobbyManager.Instance.CurrentLobbyModeType != "Normal" ||
            PlayerManager.Instance == null || !PlayerManager.Instance.isLocalPlayer ||
            !PlayerManager.Instance.isServer || GameServer.Instance == null || GameServer.Instance.LobbyInfo == null ||
            UIManager.Instance == null || UIManager.Instance.WindowObj != null ||
            Transport.active is not MultiplexTransport { transports: [FizzySteamworks, ..] } mux) return;

        var lobby = UIManager.Instance.GetUI<GameEntryUI>("GameEntryUI");
        if (lobby == null || !lobby.isActiveAndEnabled || !GameServer.Instance.isAcceptJoin) return;
        // The native lobby hides ExitGame while selecting a career or difficulty.
        if (!lobby.transform.Find("ExitGame").gameObject.activeInHierarchy) return;
        var players = GameServer.Instance.LobbyInfo.AddedPlayers;
        var ids = players.Select(p => p?.Id ?? "").ToArray();
        if (ids.Length == 0 || ids[0] != PlayerManager.Instance.PlayerId || ids.Any(string.IsNullOrEmpty)) return;
        int next = party.NextSlot(ids, NetworkServer.connections.Count, NetworkServer.maxConnections,
            GameEntryUI.selectedSave?.roleTable.Keys);
        float center = Screen.width / 2f;
        float y = 12;
        if (!prepared)
        {
            if (next != 0) DrawSetup(lobby, center, y);
            return;
        }
        if (ids.Length >= Math.Min(4, NetworkServer.maxConnections)) fillLobby = null;
        bool filling = fillLobby == lobby;
        if (filling && next != 0 && Event.current.type == UnityEngine.EventType.Repaint)
        {
            Launch(mux, next, ids[0]);
            return;
        }
        bool hasGuests = clients.Count != 0;
        float left = center - (hasGuests ? 74 : 0);
        if (next != 0 && !filling)
        {
            if (GUI.Button(new Rect(left - 159, y, 190, 32), $"+ 添加 AI 队友 · 档案 {next}"))
                Launch(mux, next, ids[0]);
            if (GUI.Button(new Rect(left + 35, y, 124, 32), $"一键补满 · {ids.Length}/4"))
                fillLobby = lobby;
            left += 163;
        }
        else if (filling)
        {
            if (GUI.Button(new Rect(left - 80, y, 156, 32), $"取消补满 · {ids.Length}/4")) fillLobby = null;
            left += 80;
        }
        if (hasGuests && GUI.Button(new Rect(left, y, 148, 32),
            managing ? "收起管理" : $"管理队友 ({clients.Count})"))
            managing = !managing;
        if (managing)
        {
            y += 37;
            bool multiple = party.Slots.Count > 1;
            GUI.Box(new Rect(center - 331, y, multiple ? 476 : 662, 28),
                "每席一个智能体  ·  启动提示词已含本机 stdio 配置");
            var team = new Rect(center + 149, y, 182, 28);
            bool allJoined = true;
            foreach (var slot in party.Slots)
            {
                y += 33;
                string marker = Path.Combine(Channel(slot.Number), "companion.show");
                string action = File.Exists(marker) ? "隐藏" : "显示";
                var guest = players.FirstOrDefault(p => p.Id == slot.Id);
                bool joined = guest != null && slot.State != null;
                allJoined &= joined;
                string status = !joined ? "加入中" :
                    slot.State?["owner"]?.Type == JTokenType.String ? "在线" : "待连接";
                string label = slot.State?.Value<bool>("outdated_mcp") == true
                    ? $"{slot.Number} · 请重启 MCP 并刷新工具列表 · {action}"
                    : $"{slot.Number} · {guest?.Name ?? AiSlot.DisplayName(null)} · {status} · {action}";
                if (GUI.Button(new Rect(center - 331, y, 245, 31), label))
                    ToggleWindow(marker);
                var prompt = new Rect(center - 82, y, 211, 31);
                if (!joined) GUI.Box(prompt, "等待入房");
                else if (GUI.Button(prompt, multiple ? "复制本席提示词" : "复制启动提示词"))
                    Copy($"档案 {slot.Number} 的启动提示词和 stdio 配置", McpLink.StartupPrompt(root, slot.Number));
                if (GUI.Button(new Rect(center + 133, y, 138, 31), manualSlot == slot ? "收起配置" : "手动配置"))
                {
                    pendingCopy = null;
                    manualSlot = manualSlot == slot ? null : slot;
                }
                if (GUI.Button(new Rect(center + 275, y, 56, 31), "移除")) Stop(slot);
                if (manualSlot == slot)
                {
                    y += 33;
                    DrawManualConnection(slot, center, y);
                }
            }
            if (multiple)
            {
                if (filling || !allJoined) GUI.Box(team, "等待队友入房…");
                else if (GUI.Button(team, "复制全队提示词"))
                    Copy("全队提示词和 stdio 配置",
                        McpLink.StartupPrompt(root, party.Slots.Select(slot => slot.Number).ToArray()));
            }
        }
        string? message = Time.unscaledTime < noticeUntil ? notice : error;
        if (message != null) GUI.Box(new Rect(center - 240, y + 35, 480, 30), message);
    }

    private void DrawSetup(GameEntryUI lobby, float center, float y)
    {
        if (setup!.Running)
        {
            GUI.Box(new Rect(center - 225, y, 450, 32), setup.Status);
            if (fillLobby == lobby && GUI.Button(new Rect(center - 100, y + 36, 200, 30), "准备完成后不自动加人"))
                fillLobby = null;
            return;
        }
        bool fill = GUI.Button(new Rect(center - 212, y, 233, 34), "一键准备并补满 AI 队友");
        if (fill || GUI.Button(new Rect(center + 25, y, 187, 34), "只准备，稍后手动添加"))
        {
            try
            {
                error = null;
                fillLobby = fill ? lobby : null;
                setup.Start();
            }
            catch (System.ComponentModel.Win32Exception ex)
            {
                error = "无法启动 Windows PowerShell";
                Debug.LogError($"[WitchCompanion] {ex.Message}");
            }
        }
        GUI.Box(new Rect(center - 272, y + 38, 544, 30), error ??
            "首次约 4 GiB · 需要 uv 联网准备 · 每席需自行连接智能体");
        if (error != null)
        {
            if (GUI.Button(new Rect(center - 185, y + 72, 182, 30), "复制准备失败信息"))
                GUIUtility.systemCopyBuffer = setup.Failure ?? error;
            if (GUI.Button(new Rect(center + 3, y + 72, 182, 30), "查看 uv 安装说明"))
                Application.OpenURL("https://docs.astral.sh/uv/getting-started/installation/");
        }
    }

    private void Copy(string label, string text)
    {
        pendingCopy = null;
        GUIUtility.systemCopyBuffer = text;
        notice = "已复制" + label;
        noticeUntil = Time.unscaledTime + 3;
    }

    private void DrawManualConnection(AiSlot slot, float center, float y)
    {
        GUI.Box(new Rect(center - 331, y, 245, 31), "地址仅本次入队有效，请勿分享");
        links.TryGetValue(slot, out var link);
        string profile = $"档案 {slot.Number} 的";
        if (pendingCopy == slot && link?.Url is string url) Copy(profile + "本机 MCP 地址", url);
        var address = new Rect(center - 82, y, 126, 31);
        if (slot.State == null) GUI.Box(address, "等待入房");
        else if (link != null && link.Url == null) GUI.Box(address, "启动 MCP 中…");
        else if (GUI.Button(address, "复制 MCP 地址"))
        {
            if (link?.Url is string current) Copy(profile + "本机 MCP 地址", current);
            else
            {
                try
                {
                    links.Add(slot, new McpLink(root, slot.Number, slot.Session));
                    pendingCopy = slot;
                    error = null;
                }
                catch (System.ComponentModel.Win32Exception ex)
                {
                    error = "无法启动 MCP，请确认已安装 uv 后重启 Steam";
                    Debug.LogError($"[WitchCompanion] {ex.Message}");
                }
            }
        }
        if (GUI.Button(new Rect(center + 48, y, 104, 31), "复制 stdio"))
            Copy(profile + "stdio 配置", McpLink.StdioConfig(root, slot.Number));
        if (GUI.Button(new Rect(center + 156, y, 115, 31), "仅复制提示词"))
            Copy(profile + "纯提示词", McpLink.PlayPrompt(slot.Number));
    }

    // Start only the extra listener, once the host actually requests a guest.
    // Preserve index 0 and its existing Mirror connection IDs, including Steam friends.
    private ushort Listen(MultiplexTransport mux)
    {
        if (loopback == null)
        {
            loopback = gameObject.AddComponent<KcpTransport>();
            Seat.LoopbackServer.Install(loopback);
        }
        if (loopback.ServerActive()) return loopback.Port;
        var callbacks = typeof(MultiplexTransport).GetMethod("AddServerCallbacks",
            BindingFlags.NonPublic | BindingFlags.Instance);
        if (callbacks == null || mux.transports.Length != 1)
        {
            error = "当前传输配置不支持添加 AI";
            return 0;
        }
        loopback.Port = 0;
        loopback.ServerStart();
        mux.transports = new Transport[] { mux.transports[0], loopback };
        callbacks.Invoke(mux, null);
        // Steam only counts humans. Enforce the shared limit even if a friend
        // joins while the last requested AI is still starting.
        NetworkServer.maxConnections = Math.Min(4, NetworkServer.maxConnections);
        return loopback.Port;
    }

    private void Launch(MultiplexTransport mux, int number, string host)
    {
        var queue = fillLobby;
        fillLobby = null;
        string client = Path.Combine(root, "clients", $"ai{number}");
        string exe = Path.Combine(client, WorkshopSetup.GameName + ".exe");
        if ((setup != null && !setup.Prepared()) || !File.Exists(exe) || !Directory.Exists(Channel(number)))
        {
            if (setup != null && clients.Count == 0) prepared = false;
            error = "请先准备 AI 客户端";
            return;
        }
        ushort port = Listen(mux);
        if (port == 0) return;
        var slot = new AiSlot(number, new SessionFiles(Channel(number)));
        string log = Path.Combine(Channel(number), "companion.log");
        var start = new ProcessStartInfo(exe)
        {
            WorkingDirectory = client, UseShellExecute = false, WindowStyle = ProcessWindowStyle.Hidden,
            Arguments = $"-screen-fullscreen 0 -screen-width 1120 -screen-height 630 -logFile \"{log}\" " +
                $"-witch-seat ai{number} -witch-session {slot.Session} -witch-host {host} -witch-port {port}"
        };
        // A child started from the Steam client must not inherit the human's app session.
        start.EnvironmentVariables.Remove("SteamAppId");
        start.EnvironmentVariables.Remove("SteamGameId");
        start.EnvironmentVariables.Remove("SteamOverlayGameId");
        File.Delete(Path.Combine(Channel(number), "companion.show"));
        slot.DlcOffer = RoomDlc.Offer(slot.Session, host, number, port);
        try
        {
            clients.Add(slot, Process.Start(start));
            party.Slots.Add(slot);
            fillLobby = queue;
            managing = true;
            error = null;
        }
        catch (System.ComponentModel.Win32Exception ex)
        {
            slot.CloseDlcOffer();
            error = $"档案 {number} 启动失败";
            Debug.LogError($"[WitchCompanion] {error}: {ex.Message}");
        }
    }
}
