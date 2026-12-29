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
        if (offline == null)
        {
            Commands.unlockall();
            return;
        }
        // The original unlockall also visits skills and alternate forms. Only persist
        // the unlocks that this isolated profile could earn without the room DLC.
        foreach (string id in Singleton<GameConfigManager>.Instance.LockedIds)
            if (!offline.IsBlocked(id)) Commands.unlock(id);
    }
}
