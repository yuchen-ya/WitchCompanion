using System.Collections.Generic;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using Steamworks;

namespace WitchCompanion;

// Each native AI process gets its own one-shot signal in this Windows session.
internal static class RoomDlc
{
    private static string Name(string session, string host, int ai, ushort port) =>
        $@"Local\WitchCompanion.{DlcContent.AppId}.{session}.{host}.{ai}.{port}";

    internal static EventWaitHandle? Offer(string session, string host, int ai, ushort port)
    {
        if (!RuntimeInformation.IsOSPlatform(OSPlatform.Windows) ||
            !SteamManager.HasInstalledDlc(DlcContent.AppId) ||
            SteamUser.GetSteamID().ToString() != host ||
            Singleton<GameConfigManager>.Instance.Dlc.GrantedIds.Count == 0) return null;

        return new EventWaitHandle(true, EventResetMode.AutoReset, Name(session, host, ai, port));
    }

    // Mod initialization runs between loading the tables and the game's ApplyToLists /
    // LockedIds.ExceptWith(GrantedIds). Leave both steps and the native role checks intact.
    internal static DlcContent? Receive(string session, string host, int ai, ushort port)
    {
        if (!RuntimeInformation.IsOSPlatform(OSPlatform.Windows) ||
            !EventWaitHandle.TryOpenExisting(Name(session, host, ai, port), out var offer)) return null;
        bool installed;
        using (offer) installed = offer.WaitOne(0);
        if (!installed) return null;

        var config = Singleton<GameConfigManager>.Instance;
        var offline = config.Dlc;
        var tables = (IReadOnlyDictionary<DataType, GameConfigData>)typeof(GameConfigManager)
            .GetField("_tables", BindingFlags.Instance | BindingFlags.NonPublic)!.GetValue(config)!;
        var content = new DlcContent(installed, tables);
        typeof(GameConfigManager).GetProperty(nameof(GameConfigManager.Dlc))!.SetValue(config, content);
        return offline;
    }

    internal static void UnlockBaseProgression(DlcContent? offline)
    {
        var config = Singleton<GameConfigManager>.Instance;
        // Remove old unlockall grants from the native drop pools. BuySave restores
        // real purchase unlocks (relic_24) without running purchase scripts.
        foreach (var type in new[] { DataType.Card, DataType.Relic, DataType.Bless })
            foreach (string id in config.GetTable(type).LockedIds)
                if (config.NativeIds.Contains(id)) Commands.lockitem(id);
        config.BuySave();

        // Unlock preparation choices only. CardPackUI owns the enabled pack set.
        var baseDlc = offline ?? config.Dlc;
        foreach (var type in new[] { DataType.Career, DataType.Partner, DataType.CardPack, DataType.Hard })
            foreach (string id in config.GetTable(type).LockedIds)
                if (config.NativeIds.Contains(id) && !baseDlc.IsBlocked(id)) Commands.unlock(id);
    }
}
