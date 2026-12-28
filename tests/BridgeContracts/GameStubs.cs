// Only replace the game and Unity. Commands, snapshots, decisions and receipts
// pass through the shipping driver and its real file transport.
using Newtonsoft.Json.Linq;
using Witch.Mod;

namespace WitchCompanion
{
    internal sealed partial class CompanionDriver
    {
        internal void PressControlButton() => ToggleControl();
        private Func<bool, JObject?>? pendingInspection;
        private JObject Inspect(JObject command) => Receipt((string?)command["request_id"], "ok");
        internal Battle Fight => battle;
        internal bool ChatVisible => chatOpen && chatAllowed;
        internal string Draft { get => draft; set => draft = value; }
    }

    internal sealed class Seat
    {
        private readonly string? playerId;
        internal Seat(bool companion, bool debugPair, string? id = null) { playerId = id; }
        internal bool Connected => true;
        internal bool InLobby => false;
        internal string Status => "connected";
        internal void Install(ModConfig config) { }
        internal void Tick(bool open) { }
        internal void Draw() { }
        internal void Capture(JObject state, JObject player, JArray actions)
        {
            if (playerId != null) player["id"] = playerId;
        }
        internal string Execute(JObject command) => throw new InvalidOperationException("Unexpected lobby action");
    }

    internal sealed class BuildSnapshot
    {
        internal static string? SaveKeyForTest;
        internal string? SaveKey => SaveKeyForTest;
        internal static string CharacterName { get; set; } = "奈奈";
        internal void Install(ModConfig config) { }
        internal void Clear() { }
        internal void RememberStart(SessionFiles files, string side) { }
        internal void Capture(JObject state, JObject player) => player["character_name"] = CharacterName;
    }

    internal sealed record DataConfig(string InstanceID);

    internal sealed class RoleTable
    {
        internal static RoleTable Instance { get; } = new();
        internal List<DataConfig> cardList { get; } = new();
        internal List<DataConfig> UnCardList { get; } = new();
        internal int CardTopCount => 1;
        internal int MaxAlCardCount => 1;
        internal bool IsStarted => true;
        internal string Id => "local";
    }

    internal sealed class Emotes
    {
        private Action<string, string> shown = null!;
        internal void Install(ModConfig config, Action<string, string> callback) => shown = callback;
        internal void Capture(JArray offered) => offered.Add(new JObject { ["instance_id"] = "wave" });
        internal bool Send(string id)
        {
            if (id != "wave") throw new InvalidOperationException("Unknown emote reached native code");
            shown("local", "挥手");
            return true;
        }
    }

    internal sealed class Battle
    {
        internal static bool Fighting = true;
        internal static JArray Offers = new();
        internal static List<JObject> Plays = new();
        internal static bool Waiting;
        internal bool NeedsRefresh { get; set; }
        internal bool Animating { get; set; }
        internal string? Selection { get; set; }
        internal bool Joining => Waiting;
        internal bool Active => Fighting || Waiting;
        internal static int StartCount = 1;
        internal int Generation => StartCount;
        internal static int Interruptions;
        internal int HealthInterruption => Interruptions;
        internal string? Result { get; set; }
        internal bool FinalEncounter { get; set; }
        internal JArray? Previous { get; set; }
        internal JArray History { get; } = new();
        internal void ClearRun() => History.Clear();
        internal void CaptureRestart(JObject state, JObject? peer, JArray actions) { }
        internal void Install(ModConfig config) { }
        internal void Capture(JObject state, JObject player, JArray actions)
        {
            NeedsRefresh = false;
            state["animating"] = Animating;
            player["hand_ready"] = true;
            player["pending_cards"] = 0;
            if (Selection != null) state["selection"] = Selection;
            if (!Joining) actions.Merge(Offers);
        }
        internal string Execute(JObject command)
        {
            Plays.Add(command);
            return "submitted";
        }
    }

    internal sealed class Adventure
    {
        internal void Install(ModConfig config) { }
        internal void ClearWait() { }
        internal static int Price = 12;
        internal static int Purchases;
        internal static bool AtSettlement;
        internal static int Returns;
        private bool approved;
        internal bool SettlementVisible => AtSettlement;
        internal bool SettlementOpen => approved && AtSettlement;
        internal void CancelSettlement() => approved = false;
        internal void CompleteSettlement()
        {
            if (!approved) throw new InvalidOperationException("No settlement confirmation");
            approved = false;
            Returns++;
        }
        internal void Capture(JObject state, JArray actions, bool host)
        {
            if (AtSettlement)
            {
                state["phase"] = "settlement";
                state["outcome"] = "unknown";
                if (!approved) actions.Add(new JObject { ["kind"] = "finish_run", ["instance_id"] = "exit" });
                return;
            }
            state["phase"] = "shop";
            actions.Add(new JObject { ["kind"] = "buy", ["instance_id"] = "item", ["price"] = Price });
        }
        internal string Execute(JObject command, bool host)
        {
            if (AtSettlement) approved = true;
            else Purchases++;
            return "submitted";
        }
    }
}

namespace Witch.Mod
{
    internal sealed class ModConfig;
}

namespace UnityEngine
{
    internal class MonoBehaviour;
    internal static class Time { internal static float realtimeSinceStartup; }
    internal static class Debug
    {
        internal static void LogWarning(string message) => throw new InvalidOperationException(message);
    }
}
