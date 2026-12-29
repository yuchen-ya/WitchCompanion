using System;
using System.Collections.ObjectModel;
using System.Linq;
using Witch.UI.Window;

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

    // ChangeMoney debits up to 200 (one tenth of the vault) and credits half
    // through the native Money setter. Stop before spending a zero-gain use.
    private const int MaxDebit = 200;

    internal static (int uses, long gain) Withdrawal(RoleTable role)
    {
        int start = role.Money;
        int balance = start;
        int uses = 0;
        const int credit = MaxDebit / 2;
        while (uses < role.SafeBoxGetMoneyCount && balance < int.MaxValue - 1)
        {
            // The native Money setter clamps a wrapped integer addition before scaling it.
            long gain = balance > int.MaxValue - credit ? int.MaxValue - 1 - balance
                : AdventureTransitions.ExpectedGain(credit, role.MoneyMultiplier, balance);
            if (gain <= 0) break;
            balance += (int)gain;
            uses++;
        }
        return (uses, balance - start);
    }

    internal static bool Withdraw(SafeBoxUI box, RoleTable role, int uses, long gain)
    {
        var profile = Singleton<GameRuntimeData>.Instance;
        int saved = profile.Money;
        int before = role.Money;
        try
        {
            for (int i = 0; i < uses; i++)
            {
                int left = role.SafeBoxGetMoneyCount;
                int balance = role.Money;
                if (left <= 0 || balance == int.MaxValue - 1) return false;
                // Only this synchronous native click sees the virtual balance.
                profile.Money = MaxDebit * 10;
                box.ChangeMoney();
                if (role.SafeBoxGetMoneyCount != left - 1 || (int)role.Money <= balance) return false;
            }
        }
        finally
        {
            profile.Money = saved;
            box.ChangeMoneyShow();
        }
        return (int)role.Money - before == gain;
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
