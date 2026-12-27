using System;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using UnityEngine;

namespace WitchCompanion;

// This file is compiled ONLY by tests/presets/build.ps1, never into the playable mod.
internal sealed partial class CompanionDriver
{
    private bool presetApplied;
    private float nextCheck;

    private void FixedUpdate()
    {
        if (presetApplied || !connected || inBattle || Time.unscaledTime < nextCheck) return;
        nextCheck = Time.unscaledTime + 0.4f;
        string side = companion ? "companion" : "host";
        var snapshot = files.Read(side);
        if ((string?)snapshot?["session_id"] != session || (string?)snapshot?["phase"] != "map") return;
        presetApplied = true;
        var client = Directory.GetParent(Application.dataPath);
        var debug = client.Parent.Parent;
        if (!Environment.GetCommandLineArgs().Contains("-witch-debug-pair") ||
            debug.Name != "debug" || !debug.Parent.Parent.Name.StartsWith("qa-", StringComparison.Ordinal) ||
            debug.Parent.Parent.Parent.Name != "inspect") return;

        var setup = files.Read("preset", fresh: false)!;
        string[] ids = setup[side]!.ToObject<string[]>()!;
        var role = RoleTable.Instance;
        var config = Singleton<GameConfigManager>.Instance;
        if (ids.Length != 15 || ids.Length < role.CardBottomCount || ids.Length > role.CardTopCount ||
            ids.Any(id => config.Dlc.IsBlocked(id) || config.GetOne(DataType.Card, id) == null))
        {
            Debug.LogError("[Preset] Invalid or unavailable deck. No changes applied.");
            return;
        }
        // Use only the original game's test commands for a starting deck.
        // The native fight owns shuffling, draw, selection, effects and settlement.
        Commands.remove("card", "all");
        foreach (string id in ids) Commands.give("card", id);
        var actual = role.cardList.Select(c => c.data["Id"].Replace("*", "")).ToArray();
        files.Publish("preset-" + side, new JObject
        {
            ["run_id"] = run, ["match"] = setup["match"], ["seat"] = side,
            ["applied"] = actual.OrderBy(id => id).SequenceEqual(ids.OrderBy(id => id)),
            ["deck"] = new JArray(actual)
        });
    }
}
