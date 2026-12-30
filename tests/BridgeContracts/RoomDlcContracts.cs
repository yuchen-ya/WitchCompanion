using WitchCompanion;

internal static class RoomDlcContracts
{
    internal static void Run()
    {
        var session = Guid.NewGuid().ToString("N");
        const string host = "42";
        var config = Singleton<GameConfigManager>.Instance;
        SteamManager.Installed = true;
        Check(RoomDlc.Offer(session, host, 1, 7777) == null, "Shared DLC the host hasn't loaded");
        config.Load(true);
        SteamManager.Installed = false;
        Check(RoomDlc.Offer(session, host, 1, 7777) == null, "Reused a stale Steam grant");
        SteamManager.Installed = true;
        Check(RoomDlc.Offer(session, "43", 1, 7777) == null, "Shared another account's DLC");

        using var offer = RoomDlc.Offer(session, host, 1, 7777);
        var cancelled = RoomDlc.Offer(session, host, 2, 7777);
        cancelled!.Dispose();
        config.Load(false);
        Check(RoomDlc.Receive(session, host, 2, 7777) == null &&
            RoomDlc.Receive(session, "43", 1, 7777) == null &&
            RoomDlc.Receive(session, host, 1, 7778) == null &&
            RoomDlc.Receive(Guid.NewGuid().ToString("N"), host, 1, 7777) == null &&
            config.Dlc.IsBlocked("pack"), "Wrong seat, host or room accepted a DLC offer");

        var offline = RoomDlc.Receive(session, host, 1, 7777);
        Check(offline != null && !config.Dlc.IsBlocked("career") && !config.Dlc.IsBlocked("pack"),
            "The authorized seat missed the host's career or card pack");
        CheckProgression(offline);
        config.Load(false);
        Check(RoomDlc.Receive(session, host, 1, 7777) == null && config.Dlc.IsBlocked("career"),
            "A consumed DLC offer survived a restart");
        CheckProgression(null);
        Console.WriteLine("Room DLC and isolated progression passed");
    }

    private static void CheckProgression(DlcContent? offline)
    {
        var config = Singleton<GameConfigManager>.Instance;
        string[] preparation = ["career_3", "cardpack_18", "Partner_10002", "Hard_13"];
        config.BoughtTimepiece = false;
        Commands.Unlocked.Clear();
        RoomDlc.UnlockBaseProgression(offline);
        Check(Commands.Unlocked.SetEquals(preparation),
            "AI progression unlocked random drops or persisted room DLC");

        // Older AI profiles saved unlockall grants alongside unrelated unlocks.
        foreach (var type in new[] { DataType.Card, DataType.Relic, DataType.Bless })
            Commands.Unlocked.UnionWith(config.GetTable(type).LockedIds);
        RoomDlc.UnlockBaseProgression(offline);
        Check(Commands.Unlocked.SetEquals([.. preparation, "mod_card"]),
            "Legacy drop grants survived, or another mod's unlock was removed");

        config.BoughtTimepiece = true;
        Commands.Unlocked.Add("relic_24");
        RoomDlc.UnlockBaseProgression(offline);
        Check(Commands.Unlocked.SetEquals([.. preparation, "mod_card", "relic_24"]),
            "A legitimate outside-shop relic unlock was lost");
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}

internal static class SteamManager
{
    internal static bool Installed;
    public static bool HasInstalledDlc(uint appId) => Installed && appId == DlcContent.AppId;
}

namespace Steamworks
{
    internal static class SteamUser
    {
        public static ulong GetSteamID() => 42;
    }
}

internal enum DataType { BuyItems, Card, Relic, Bless, Career, CardPack, Partner, Hard }
internal class GameConfigData
{
    public HashSet<string> LockedIds = [];
}

internal class GameConfigManager
{
    private readonly Dictionary<DataType, GameConfigData> _tables = new()
    {
        [DataType.BuyItems] = new(),
        [DataType.Card] = new() { LockedIds = ["careercard_9", "SpellCard_18", "SpellCard_16", "SpellCard_19", "nocard_1", "mod_card"] },
        [DataType.Relic] = new() { LockedIds = ["relic_24", "relic_77", "CrowdFundingRelic_13"] },
        [DataType.Bless] = new() { LockedIds = ["blessing_37", "blessing_101", "CrowdfundingBlessing_8"] },
        [DataType.Career] = new() { LockedIds = ["career_3", "alternate"] },
        [DataType.CardPack] = new() { LockedIds = ["cardpack_18", "pack"] },
        [DataType.Partner] = new() { LockedIds = ["Partner_10002"] },
        [DataType.Hard] = new() { LockedIds = ["Hard_13"] }
    };
    public DlcContent Dlc { get; private set; } = null!;
    public HashSet<string> NativeIds { get; }
    public bool BoughtTimepiece;
    public GameConfigData GetTable(DataType type) => _tables[type];
    public GameConfigManager()
    {
        NativeIds = _tables.Values.SelectMany(table => table.LockedIds).ToHashSet();
        NativeIds.Remove("mod_card");
        Load(false);
    }
    public void BuySave()
    {
        if (BoughtTimepiece) Commands.unlock("relic_24");
    }
    public void Load(bool installed) => Dlc = new DlcContent(installed, _tables);
}

internal class DlcContent(bool installed, IReadOnlyDictionary<DataType, GameConfigData> tables)
{
    public const uint AppId = 1;
    public IReadOnlyCollection<string> GrantedIds { get; } =
        installed && tables.ContainsKey(DataType.BuyItems) ? ["career", "pack"] : [];
    public bool IsBlocked(string id) => GrantedIds.Count == 0 && id is "career" or "pack" or "skill" or "alternate";
}

internal static class Commands
{
    internal static readonly HashSet<string> Unlocked = [];
    public static void unlock(string id) => Unlocked.Add(id);
    public static void lockitem(string id) => Unlocked.Remove(id);
}
