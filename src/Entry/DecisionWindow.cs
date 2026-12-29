using System;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

// A revision reports what changed. A decision authorizes one operation by this player.
internal sealed class DecisionWindow
{
    internal string? Id { get; private set; }
    private string? context;
    private JArray offers = new();

    internal void Clear()
    {
        Id = null;
        context = null;
        offers = new JArray();
    }

    internal void Refresh(string current, JArray actions)
    {
        if (actions.Count == 0)
        {
            Clear();
            return;
        }

        // An exit button becoming clickable does not change the deck's card identities.
        // Check the actual count and target against the live offer at submission.
        var next = new JArray(actions.OfType<JObject>().Select(action =>
        {
            var offer = new JObject(action.Properties().Where(p => p.Name != "targets"));
            if ((string?)offer["selection_type"] == "Deck" && (string?)offer["kind"] == "choose_cards")
            {
                offer.Remove("min");
                offer.Remove("early_finish");
            }
            return offer;
        }));
        if (context != current || !JToken.DeepEquals(offers, next))
        {
            Id = Guid.NewGuid().ToString("N");
            context = current;
            offers = next;
        }
    }

    internal string? Check(JObject command, JArray actions) => Check(command, actions, out _);

    internal string? Check(JObject command, JArray actions, out string reason)
    {
        reason = "decision_closed";
        if (Id == null || (string?)command["decision_id"] != Id) return "stale";
        reason = "action_not_offered";
        string? kind = (string?)command["kind"];
        var match = actions.OfType<JObject>().FirstOrDefault(action =>
            (string?)action["kind"] == kind &&
            (string?)action["instance_id"] == (string?)command["instance_id"]);
        if (match == null) return "rejected";
        reason = "price_changed";
        if (!JToken.DeepEquals(match["price"], command["price"])) return "stale";

        reason = "invalid_target";
        if (match["targets"] is JArray targets)
        {
            if (command["target_id"]?.Type != JTokenType.String) return "rejected";
            reason = "target_unavailable";
            if (!targets.Any(id => JToken.DeepEquals(id, command["target_id"]))) return "stale";
        }
        else if (command["target_id"] != null) return "rejected";

        reason = "invalid_selection";
        if (kind is "choose_cards" or "reorder_relics")
        {
            var available = (JArray)match["instance_ids"]!;
            if (command["instance_ids"] is not JArray chosen ||
                chosen.Any(id => id.Type != JTokenType.String || !available.Any(x => JToken.DeepEquals(x, id))) ||
                chosen.Distinct(JToken.EqualityComparer).Count() != chosen.Count) return "rejected";
            if (kind == "reorder_relics")
            {
                if (chosen.Count != available.Count || JToken.DeepEquals(chosen, available)) return "rejected";
            }
            else if (chosen.Count < (int)match["min"]! || chosen.Count > (int)match["max"]!) return "rejected";
        }
        else if (command["instance_ids"] != null) return "rejected";
        return null;
    }
}
