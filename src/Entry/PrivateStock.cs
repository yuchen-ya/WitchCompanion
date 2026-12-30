using System;
using System.Collections.Generic;

namespace WitchCompanion;

internal static class PrivateStock
{
    // These definitions have permanent sources outside the native random pool.
    private static readonly HashSet<string> FixedAcquisitions = new(StringComparer.OrdinalIgnoreCase)
    {
        "card_1", "card_2", "card_3", // NormalMapManager.InitRoleTable
        "relic_24", // Outsideshop product 2 directly deposits it in the vault.
        "relic_77", "relic_78", "relic_79", "relic_80", // Events 8 and 19.
        "Crowdfundingcard_13", "CrowdFundingRelic_13", // Relic 12 grants both in its acquisition script.
        "Crowdfundingcard_50", // Relic 61 acquisition script.
        "CrowdFundingRelic_69" // Relics 64, 66 and 67 combine into it.
    };

    internal static HashSet<string> PermanentEvolutionTargets(IEnumerable<IReadOnlyDictionary<string, string>> cards)
    {
        var targets = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var card in cards)
        {
            if (card.TryGetValue("Evolve", out var target) && !string.IsNullOrWhiteSpace(target) &&
                card.TryGetValue("EvolveValue", out var value) && int.TryParse(value, out int threshold) && threshold > 0)
                targets.Add(target.Trim().Replace("*", ""));
        }
        return targets;
    }

    internal static bool CanKeep(string id, bool cards, bool lockedByDefault, bool permanentEvolution)
    {
        if (cards && (id.StartsWith("careercard_", StringComparison.OrdinalIgnoreCase) ||
            id.StartsWith("nocard_", StringComparison.OrdinalIgnoreCase))) return false;
        return !lockedByDefault || FixedAcquisitions.Contains(id) || (cards && permanentEvolution);
    }

    internal static bool Eligible(IReadOnlyDictionary<string, string> row, bool cards, bool lockedByDefault,
        bool permanentEvolution)
    {
        if (!row.TryGetValue("Id", out var id) || string.IsNullOrWhiteSpace(id) ||
            !row.TryGetValue("Rarity", out var rarity) || rarity is not ("1" or "2" or "3" or "4") ||
            !row.TryGetValue("Name", out var name) || string.IsNullOrWhiteSpace(name) ||
            !row.TryGetValue("Icon", out var icon) || string.IsNullOrWhiteSpace(icon) ||
            row.TryGetValue("Tag", out var tags) && tags.Contains("Eternal")) return false;

        if (!CanKeep(id, cards, lockedByDefault, permanentEvolution)) return false;
        return !cards || row.TryGetValue("Expend", out var spend) && int.TryParse(spend, out int cost) && cost >= 0;
    }
}
