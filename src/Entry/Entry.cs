using System;
using System.IO;
using UnityEngine;
using Witch.Mod;

namespace WitchCompanion;

public static class Entry
{
    [ModInitialize]
    public static void Initialize(ModConfig config)
    {
        Debug.Log($"[{config.ModName}] v{config.ModVersion} loaded from {config.DirectoryName}");
        AiNames.Install(config);
        string[] args = Environment.GetCommandLineArgs();
        string? Argument(string name)
        {
            int index = Array.IndexOf(args, name);
            return index >= 0 && index + 1 < args.Length ? args[index + 1] : null;
        }

        string? seat = Argument("-witch-seat");
        string? session = Argument("-witch-session");
        if (seat == null && session == null)
        {
            string path = Path.Combine(config.DirectoryName, "ai-root.txt");
            bool workshop = !File.Exists(path);
            if (workshop && !File.Exists(Path.Combine(config.DirectoryName, "Setup", "scripts", "start-local.ps1"))) return;
            string root = workshop
                ? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                    "WitchCompanion", "build", "native")
                : File.ReadAllText(path).Trim();
            if (!Path.IsPathFullyQualified(root) || (!workshop && !Directory.Exists(Path.Combine(root, "session"))))
            {
                Debug.LogError("[WitchCompanion] AI clients not prepared.");
                return;
            }
            var room = new GameObject("WitchCompanion");
            UnityEngine.Object.DontDestroyOnLoad(room);
            room.AddComponent<NativeRoom>().Initialize(config, root, workshop);
            return;
        }
        int ai = seat switch { "ai1" => 1, "ai2" => 2, "ai3" => 3, _ => 0 };
        if ((ai == 0 && seat is not ("host" or "companion")) || !Guid.TryParseExact(session, "N", out _))
            return;

        var client = Directory.GetParent(Application.dataPath);
        bool debugPair = Array.IndexOf(args, "-witch-debug-pair") >= 0;
        if (client.Name != seat || client.Parent.Name != "clients" || (ai != 0 && client.Parent.Parent.Name != "native") ||
            debugPair != (client.Parent.Parent.Name == "debug") ||
            !string.Equals(Globals.SavePath, Path.Combine(client.FullName, "SaveData"), StringComparison.OrdinalIgnoreCase))
        {
            Debug.LogError("[WitchCompanion] Refusing to join without an isolated save.");
            return;
        }

        Debug.Log($"[WitchCompanion] {seat} save={Globals.SavePath}, persistent={Application.persistentDataPath}, Steam={SteamManager.Initialized}");
        Application.runInBackground = true;
        var driver = new GameObject("WitchCompanion");
        UnityEngine.Object.DontDestroyOnLoad(driver);
        var sessionDirectory = Path.Combine(client.Parent.Parent.FullName, "session");
        if (ai != 0)
        {
            string? host = Argument("-witch-host");
            if (!ulong.TryParse(host, out _) || !ushort.TryParse(Argument("-witch-port"), out var port) ||
                port == 0 || SteamManager.Initialized || GameApp.STEAMBUILD || !GameApp.OFFLINE)
            {
                Debug.LogError("[WitchCompanion] AI requires an offline client and a valid host.");
                Application.Quit();
                return;
            }
            var offlineDlc = RoomDlc.Receive(session!, host!, ai, port);
            sessionDirectory = Path.Combine(sessionDirectory, client.Name);
            driver.AddComponent<PeerWindow>().Initialize(sessionDirectory, Path.Combine(sessionDirectory, $"host-{session}.quit"));
            driver.AddComponent<CompanionDriver>().StartSession(config, sessionDirectory, session!, true,
                nativeSeat: new Seat(true, false, ai: ai, humanId: host, port: port, offlineDlc: offlineDlc));
            return;
        }
        string quitMarker = Path.Combine(sessionDirectory, $"host-{session}.quit");
        if (seat == "host")
            Application.quitting += () => File.WriteAllText(quitMarker, "");
        if (seat == "companion" || debugPair)
            driver.AddComponent<PeerWindow>().Initialize(sessionDirectory, seat == "companion" ? quitMarker : null);
        driver.AddComponent<CompanionDriver>().StartSession(config, sessionDirectory, session!, seat == "companion", debugPair);
    }
}
