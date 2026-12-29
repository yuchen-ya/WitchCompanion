using System;
using System.Collections.Generic;
using System.Linq;
using System.Threading;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

// The number belongs to the AI profile, not the (reorderable) lobby position.
internal sealed class AiSlot(int number, SessionFiles files)
{
    internal int Number { get; } = number;
    internal SessionFiles Files { get; } = files;
    internal string Session { get; } = Guid.NewGuid().ToString("N");
    internal EventWaitHandle? DlcOffer { get; set; }
    internal string? LastChat;
    internal JObject? State;
    internal string Id => PlayerId(Number);
    internal static string PlayerId(int number) => $"9100000000000001{number}";
    internal static bool IsGuest(string id) =>
        id == PlayerId(1) || id == PlayerId(2) || id == PlayerId(3);

    internal static string DisplayName(string? character) =>
        string.IsNullOrWhiteSpace(character) ? "队友(AI)" : $"{character}(AI)";

    internal void CloseDlcOffer()
    {
        DlcOffer?.Dispose();
        DlcOffer = null;
    }

    internal void Refresh(string run)
    {
        var state = Files.Read("companion");
        State = (string?)state?["session_id"] == Session && (string?)state["run_id"] == run &&
            (string?)state["player"]?["id"] == Id && state.Value<bool>("connected") ? state : null;
        if (DlcOffer != null && State != null) CloseDlcOffer();
    }
}

internal sealed class AiParty
{
    internal readonly List<AiSlot> Slots = new();

    // Only one join in flight. Mirror also counts clients that have no player object yet.
    internal int NextSlot(IReadOnlyCollection<string> players, int connections, int limit,
        IEnumerable<string>? savedPlayers = null)
    {
        if (connections != players.Count || connections >= Math.Min(4, limit) ||
            Slots.Any(slot => !players.Contains(slot.Id))) return 0;
        int firstFree = 0;
        for (int i = 1; i <= 3; i++)
        {
            string id = AiSlot.PlayerId(i);
            if (players.Contains(id)) continue;
            if (savedPlayers?.Contains(id) == true) return i;
            if (firstFree == 0) firstFree = i;
        }
        return firstFree;
    }

    internal static bool Joined(IEnumerable<string> players, string host, string guest)
    {
        var ids = players.ToArray();
        return ids.Length is >= 2 and <= 4 && ids[0] == host && host != guest &&
            ids.Contains(guest) && ids.All(id => !string.IsNullOrEmpty(id)) && ids.Distinct().Count() == ids.Length;
    }

    internal static void RemovePrivateHostState(JObject host)
    {
        var player = (JObject)host["player"]!;
        player.Remove("hand");
        player.Remove("hand_ready");
        player.Remove("pending_cards");
        player.Remove("stats");
        host.Remove("selection");
        host.Remove("selection_cards");
        host.Remove("card_reward");
        host.Remove("card_rewards_remaining");
        host.Remove("after_blessing_cards");
        host.Remove("after_card_reward_cards");
        host.Remove("deck_blockers");
        host.Remove("enchantment");
        host.Remove("actions");
        host.Remove("decision_id");
        host.Remove("emotes");
    }

    internal void Publish(JObject host)
    {
        foreach (var slot in Slots)
        {
            host["session_id"] = slot.Session;
            slot.Files.Publish("host", host);
        }
    }
}
