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
        RoomDlc.UnlockBaseProgression(offline);
        Check(Commands.Unlocked.SetEquals(["base"]), "Room DLC changed permanent progression");
        config.Load(false);
        Check(RoomDlc.Receive(session, host, 1, 7777) == null && config.Dlc.IsBlocked("career"),
            "A consumed DLC offer survived a restart");
        Console.WriteLine("Room DLC and isolated progression passed");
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

internal enum DataType { BuyItems }
internal class GameConfigData;

internal class GameConfigManager
{
    private readonly Dictionary<DataType, GameConfigData> _tables = new() { [DataType.BuyItems] = new() };
    public DlcContent Dlc { get; private set; } = null!;
    public string[] LockedIds => ["base", "skill", "alternate"];
    public GameConfigManager() => Load(false);
    public void Load(bool installed) => Dlc = new DlcContent(installed, _tables);
}

internal class DlcContent(bool installed, IReadOnlyDictionary<DataType, GameConfigData> tables)
{
    public const uint AppId = 1;
    public IReadOnlyCollection<string> GrantedIds { get; } =
        installed && tables.ContainsKey(DataType.BuyItems) ? ["career", "pack"] : [];
    public bool IsBlocked(string id) => id != "base" && GrantedIds.Count == 0;
}

internal static class Commands
{
    internal static readonly HashSet<string> Unlocked = [];
    public static void unlock(string id) => Unlocked.Add(id);
    public static void unlockall()
    {
        var config = Singleton<GameConfigManager>.Instance;
        foreach (var id in config.LockedIds)
            if (!config.Dlc.IsBlocked(id)) unlock(id);
    }
}
