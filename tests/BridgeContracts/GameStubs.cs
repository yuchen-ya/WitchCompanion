// Only replace the game and Unity. Commands, snapshots, decisions and receipts
// pass through the shipping driver and its real file transport.
using System.ComponentModel;
using Newtonsoft.Json.Linq;
using Witch.Mod;

internal class Singleton<T> where T : new()
{
    public static T Instance { get; } = new();
}

internal class GameRuntimeData
{
    public int Money;
}

namespace WitchCompanion
{
    internal sealed partial class CompanionDriver
    {
        internal void PressControlButton() => ToggleControl();
        private Func<bool, JObject?>? pendingInspection;
        private JObject Inspect(JObject command) => Receipt((string?)command["request_id"], "ok");
        internal Battle Fight => battle;
        internal Adventure Journey => adventure;
        internal bool ChatVisible => chatOpen && chatAllowed;
        internal string Draft { get => draft; set => draft = value; }
    }

    internal sealed class Seat
    {
        private readonly string? playerId;
        internal Seat(bool companion, bool debugPair, string? id = null) { playerId = id; }
        internal bool Connected { get; set; } = true;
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

    internal sealed record DataConfig(string InstanceID)
    {
        internal Dictionary<string, string> Vars { get; } = new();
        internal Dictionary<string, string> data { get; } = new();
    }

    internal sealed class RoleTable
    {
        internal static RoleTable Instance { get; } = new();
        internal event PropertyChangedEventHandler? PropertyChanged;
        internal void NotifyMoney() => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(Money)));
        internal int Money { get; set; }
        internal int MoneyMultiplier { get; set; } = 100;
        internal int SafeBoxGetMoneyCount { get; set; }
        internal float MoneyCal { get; set; } = 1.08f;
        public int GetSaleProceeds(int price) => Math.Min(price, int.MaxValue - 1 - Money);
        internal List<DataConfig> relicList { get; } = new();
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
        internal int DeckOpenedFrame { get; set; }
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
            state["round"] = 2;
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
        internal MapReadiness MapReady { get; } = new();
        internal object? Map;
        internal Action ClickNext = null!;
        internal void Install(ModConfig config, bool nativeAi) { }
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
            if (Map != null)
            {
                state["phase"] = "map";
                actions.Add(new JObject { ["kind"] = "map_ready" });
                return;
            }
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
            if (Map != null) return MapReady.Submit(Map, ClickNext);
            if (AtSettlement) approved = true;
            else Purchases++;
            return "submitted";
        }
    }
}

namespace Witch.UI.Window
{
    internal sealed class SafeBoxUI(WitchCompanion.RoleTable role)
    {
        public int DisplayedBalance { get; private set; }
        public void ChangeMoney()
        {
            var profile = Singleton<GameRuntimeData>.Instance;
            int debit = Math.Clamp(profile.Money / 10, 0, 200);
            role.SafeBoxGetMoneyCount--;
            profile.Money -= debit;
            role.Money = (int)Math.Min(int.MaxValue - 1L, role.Money + (long)(debit / 2) * role.MoneyMultiplier / 100);
            ChangeMoneyShow();
        }

        public void ChangeMoneyShow() => DisplayedBalance = Singleton<GameRuntimeData>.Instance.Money;
    }

    internal sealed class RelicItemConfig(WitchCompanion.DataConfig data)
    {
        internal WitchCompanion.DataConfig dataConfig => data;
        internal string Rarity { get; init; } = "2";
        internal bool IsSelf { get; init; } = true;
        internal bool canClick { get; init; } = true;
        internal bool ifEquipped { get; init; } = true;
        internal bool isActiveAndEnabled { get; init; } = true;
    }

    internal sealed class ShopUI
    {
        internal int Updates { get; private set; }
        internal void OnRoleTableChanged(object? sender, PropertyChangedEventArgs args) => Updates++;
    }

    internal static class ShopCardSale
    {
        public static int BasePrice(WitchCompanion.DataConfig card) => 27;
        public static bool IsBlocked(WitchCompanion.DataConfig card) => card.data.GetValueOrDefault("Tag") == "Eternal";
    }
}

namespace Witch.Mod
{
    internal sealed class ModConfig;
}

namespace UnityEngine
{
    internal sealed class UnityException : Exception;
    internal sealed class WaitForEndOfFrame;
    internal sealed class WaitForSecondsRealtime
    {
        public WaitForSecondsRealtime(float seconds) { }
    }
    internal class MonoBehaviour
    {
        protected static void Destroy(Texture2D frame) => frame.Destroy();
        internal System.Collections.IEnumerator? Coroutine;
        protected void StartCoroutine(System.Collections.IEnumerator routine)
        {
            Coroutine = routine;
            routine.MoveNext();
        }
    }
    internal static class Time { internal static float realtimeSinceStartup; }
    internal static class Debug
    {
        internal static void LogWarning(string message) => throw new InvalidOperationException(message);
    }
}
