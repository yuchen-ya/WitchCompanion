using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

// A saved adventure can span several rooms. Leases and commands always belong to
// the new room. Only delivered messages and finished battles follow the save.
internal sealed partial class CompanionDriver
{
    private string Side => companion ? "companion" : "host";
    private string BattleId => $"{adventureId ?? run}-{battleNumber}";
    private string? adventureId;
    private bool JournalPending => adventureId == null && build.SaveKey != null;
    private int resumedBattles, restoredMessages;
    private int completedBattles, savedBattles, savedMessages;
    private JArray? restoredEvents;
    private string? restoredOutcome;
    private readonly Queue<JArray> pendingBattles = new();

    private void ResetJournal()
    {
        adventureId = null;
        restoredEvents = null;
        restoredOutcome = null;
        pendingBattles.Clear();
        resumedBattles = restoredMessages = completedBattles = 0;
        savedBattles = savedMessages = -1;
    }

    private void OpenJournal()
    {
        if (adventureId != null) return;
        string id = run;
        int completed = 0;
        JArray? history = null;
        if (companion)
        {
            // Only the host loaded the map. Never infer progress from the peer's floor.
            if ((string?)peer?["run_id"] != run || peer?["adventure_id"]?.Type != JTokenType.String ||
                !peer.Value<bool>("connected") || peer["resumed_battles"]?.Type != JTokenType.Integer) return;
            id = (string)peer["adventure_id"]!;
            completed = (int)peer["resumed_battles"]!;
        }
        else
        {
            if (build.SaveKey == null || !files.TryReadArchive("journal", out var saved)) return;
            if ((string?)saved?["save_key"] == build.SaveKey &&
                saved?["adventure_id"]?.Type == JTokenType.String &&
                saved["completed"]?.Type == JTokenType.Integer &&
                saved["messages"] is JArray lines &&
                lines.All(line => line is JObject && (string?)line["source"] is ("host" or "companion")
                    && ValidText(line["text"])))
            {
                id = (string)saved["adventure_id"]!;
                completed = (int)saved["completed"]!;
                history = lines;
            }
        }

        // Bind once all required reads succeeded. A fight already started here supersedes the old log.
        if (completed > 0 && battleNumber == 0)
        {
            if (!files.TryReadArchive($"battle-{completed}-{Side}", out var previous)) return;
            if ((string?)previous?["battle_id"] == $"{id}-{completed}" && (string?)previous?["seat"] == Side)
            {
                restoredEvents = previous?["events"] as JArray;
                var result = restoredEvents?.OfType<JObject>().LastOrDefault(e => (string?)e["event"] == "battle_result");
                var outcome = (string?)result?["outcome"];
                if (outcome is "win" or "escaped" or "loss" or "restarted") restoredOutcome = outcome;
            }
        }
        adventureId = id;
        resumedBattles = completed;
        battleNumber += completed;
        completedBattles += completed;
        if (history != null)
        {
            savedBattles = completed;
            restoredMessages = savedMessages = history.Count;
            foreach (var message in messages) message["seq"] = (int)message["seq"]! + restoredMessages;
            history.Merge(messages);
            messages.Clear();
            messages.Merge(history);
        }
    }

    private void SaveJournal()
    {
        if (JournalPending) return;
        // Each seat advances its count after writing its own archive. A locked
        // target retries the file write on the next poll, never a game action.
        while (pendingBattles.Count > 0)
        {
            int number = completedBattles + 1;
            string id = adventureId ?? run;
            if (!files.Publish($"battle-{number}-{Side}", new JObject
            {
                ["run_id"] = run, ["adventure_id"] = id, ["battle_id"] = $"{id}-{number}",
                ["seat"] = Side, ["events"] = pendingBattles.Peek()
            })) break;
            pendingBattles.Dequeue();
            completedBattles = number;
        }
        if (companion || adventureId == null ||
            (savedMessages == messages.Count && savedBattles == completedBattles)) return;
        if (!files.Publish("journal", new JObject
        {
            ["save_key"] = build.SaveKey, ["adventure_id"] = adventureId,
            ["completed"] = completedBattles, ["messages"] = messages
        })) return;
        savedMessages = messages.Count;
        savedBattles = completedBattles;
    }
}
