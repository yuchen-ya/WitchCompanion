using System;
using System.Collections.ObjectModel;
using System.Linq;

namespace WitchCompanion;

internal static class CampRules
{
    // FoodItem heals first. RoleTable.MaxSan then adds the increase to current HP too.
    internal static (int hpGain, int maxHpGain) Food(int hp, int maxHp, bool dead, int healPercent, int growth)
    {
        int start = dead ? 1 : hp;
        int healed = Math.Min(maxHp, start + (int)(healPercent * start / 100f) + 5);
        return (healed - hp + growth * 2, growth * 2);
    }

    // RpcGetItem always puts a shared card in reserve. PutItBack tries the deck first.
    internal static string? CardDestination(RoleTable role, bool shared)
    {
        if (!shared && role.cardList.Count < role.CardTopCount) return "deck";
        return role.UnCardList.Count < role.MaxAlCardCount ? "reserve" : null;
    }

    // DecisionWindow has already verified a full permutation. Move preserves the
    // original instances and avoids the acquisition scripts attached to Add.
    internal static void Reorder(ObservableCollection<DataConfig> relics, string[] order)
    {
        var items = relics.ToDictionary(item => item.InstanceID);
        for (int i = 0; i < order.Length; i++)
        {
            int index = relics.IndexOf(items[order[i]]);
            if (index != i) relics.Move(index, i);
        }
    }
}
