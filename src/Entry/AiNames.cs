using System.Collections.Generic;
using System.Linq;
using Mirror;
using TMPro;
using UnityEngine;
using UnityEngine.UI;
using Witch.Mod;
using Witch.UI.Window;

namespace WitchCompanion;

internal static class AiNames
{
    internal static void Install(ModConfig config)
    {
        // The lobby RPC can arrive before the matching Mirror SyncVar. Use the
        // order that GameEntryUI actually rendered, including human guests.
        string[] displayed = [];
        Sprite emptyRole = null!;
        config.AddMethodHookAfter(typeof(GameEntryUI), "Awake", context =>
        {
            displayed = [];
            var lobby = (GameEntryUI)context.Target;
            emptyRole = lobby.transform.Find("Content/1P/RoleParent/role").GetComponent<Image>().sprite;
        });
        config.AddMethodHookAfter(typeof(PlayerManager), nameof(PlayerManager.LeaveLobby), context =>
        {
            if (!NetworkServer.activeHost || context.Arguments[0] is not LobbyInfo.PlayerInfo guest ||
                !AiSlot.IsGuest(guest.Id) || !GameServer.Instance.isAcceptJoin) return;

            // Mirror despawns the departing sender before the host processes its
            // queued RPC. Send the authoritative list from the surviving host.
            var roster = GameServer.Instance.LobbyInfo.AddedPlayers;
            PublishRoster(roster);
            PlayerManager.Instance.RpcUpdateLobby(roster);
        });
        config.AddMethodHookAfter(typeof(GameEntryUI), nameof(GameEntryUI.UpdateLobby), context =>
        {
            if (context.Arguments[0] is not List<LobbyInfo.PlayerInfo> players) return;
            var previous = displayed;
            displayed = players.Select(p => p?.Id ?? "").ToArray();
            if (displayed.Length == 0 || displayed.Length >= previous.Length) return;
            var removed = previous.FirstOrDefault(id => AiSlot.IsGuest(id) && !displayed.Contains(id));
            if (removed == null) return;

            // UpdateLobby reuses the previous sprite for shifted players and
            // skips vacant slots. ReplayLobbyCareers follows this hook.
            var lobby = (GameEntryUI)context.Target;
            for (int i = 1; i < previous.Length; i++)
            {
                string id = i < displayed.Length ? displayed[i] : "";
                if (id == previous[i]) continue;
                var slot = lobby.transform.Find($"Content/{i + 1}P");
                var role = slot.Find("RoleParent/role").GetComponent<AnimatorRole>();
                role.InitSprite(emptyRole, id);
                if (id.Length != 0) continue;
                string invite = NetworkServer.activeHost ? "Invite Player".Localize("GameEntryUI") : "";
                slot.Find("Bottom/Name/text").GetComponent<TMP_Text>().text = invite;
                slot.GetComponent<SelectMessage>().msg = invite;
            }
            // SetReady counts all four role IDs, including unused slots. The
            // remaining AI clients re-announce their own readiness in Seat.
            lobby.SetReady(false, removed);
        });

        // Covers both a new selection and ReplayLobbyCareers after a guest joins.
        // Calling UpdateLobby here would reset everyone's ready flag.
        config.AddMethodHookAfter(typeof(GameEntryUI), "ChangeLobbyRole", context =>
        {
            if (context.Arguments[1] is not string id || !AiSlot.IsGuest(id) ||
                context.Arguments[0] is not DataConfig career) return;

            string name = AiSlot.DisplayName(career.data.Localize("Name"));
            var local = PlayerManager.Instance;
            if (local != null && local.PlayerId == id)
                Singleton<GameConfigManager>.Instance.PlayerName = name;

            int index = System.Array.IndexOf(displayed, id);
            if (index >= 0)
            {
                var lobby = (GameEntryUI)context.Target;
                var label = lobby.transform.Find($"Content/{index + 1}P/Bottom/Name/text")?.GetComponent<TMP_Text>();
                if (label != null)
                {
                    // A previous long name may have temporarily shrunk fontSize.
                    if (!label.enableAutoSizing) label.fontSizeMax = label.fontSize;
                    label.fontSizeMin = 8;
                    label.enableAutoSizing = true;
                    label.textWrappingMode = TextWrappingModes.NoWrap;
                    label.text = name;
                }
            }
            if (NetworkServer.activeHost) PublishName(id, name);
        });
    }

    private static void PublishName(string id, string name)
    {
        // Map announcements use the server's PlayerInfo. Battle nameplates
        // read the local player's LobbyInfos, which Mirror syncs by reference.
        var roster = GameServer.Instance.LobbyInfo.AddedPlayers;
        var guest = roster.FirstOrDefault(p => p?.Id == id);
        if (guest == null || guest.Name == name) return;
        guest.Name = name;
        PublishRoster(roster);
    }

    private static void PublishRoster(List<LobbyInfo.PlayerInfo> roster)
    {
        var updated = new LobbyInfo();
        updated.AddedPlayers.AddRange(roster);
        foreach (var member in roster)
        {
            if (member?.Connection?.identity != null)
                member.Connection.identity.GetComponent<PlayerManager>().NetworkLobbyInfos = updated;
        }
    }
}
