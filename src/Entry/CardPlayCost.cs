using System.Collections.Generic;

namespace WitchCompanion;

internal static class CardPlayCost
{
    internal static bool TryReadBase(IDictionary<string, string> data, out int cost) =>
        int.TryParse(data.TryGetValue("Expend", out var raw) ? raw : null, out cost);

    // ICard renders a missing Expend as 0. CommonCardItem requires a numeric Expend,
    // while SkillItem uses the career's own cooldown and activation rules.
    internal static string? BlockedReason(IDictionary<string, string> data) =>
        data.TryGetValue("Type", out var type) && type == "消耗技能牌" && !TryReadBase(data, out _)
            ? "skill_only" : null;
}
