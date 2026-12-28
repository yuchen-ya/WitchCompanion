using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using Witch.UI.Window;

namespace WitchCompanion;

internal static class TradeRules
{
    // Build 27728236 added these read-only price and protection checks. Bind once
    // so the same mod can still run with the older game assemblies.
    private static readonly Func<RoleTable, int, int>? SaleProceeds =
        (Func<RoleTable, int, int>?)typeof(RoleTable).GetMethod("GetSaleProceeds", new[] { typeof(int) })
            ?.CreateDelegate(typeof(Func<RoleTable, int, int>));
    private static readonly Type? CardSale = typeof(RoleTable).Assembly.GetType("Witch.UI.Window.ShopCardSale");
    private static readonly Func<DataConfig, int>? CardPrice =
        (Func<DataConfig, int>?)CardSale?.GetMethod("BasePrice", new[] { typeof(DataConfig) })
            ?.CreateDelegate(typeof(Func<DataConfig, int>));
    private static readonly Func<DataConfig, bool>? CardBlocked =
        (Func<DataConfig, bool>?)CardSale?.GetMethod("IsBlocked", new[] { typeof(DataConfig) })
            ?.CreateDelegate(typeof(Func<DataConfig, bool>));

    internal static void DetachClosingShop(RoleTable? role, ShopUI shop)
    {
        // ShopUI.Awake and DestinyTreeUI.Start both subscribe the same instance.
        // Native OnDestroy removes one copy. A leftover handler accesses the
        // destroyed transform on the next Money notification, even in battle.
        if (role != null) role.PropertyChanged -= shop.OnRoleTableChanged;
    }

    internal static bool CanRemoveCard(DataConfig card, bool slotMode, bool selling)
    {
        if (selling && CardBlocked != null) return !CardBlocked(card);
        // Decomposition and older deck callbacks index both fields directly.
        if (!card.Vars.TryGetValue("Tag", out var tags) || tags == null ||
            !card.data.TryGetValue("Type", out var type)) return false;
        return !tags.Contains("Eternal") &&
            (!slotMode || !tags.Contains("Curse") && type != "诅咒");
    }

    internal static void QuoteCard(JObject offer, RoleTable role, DataConfig card)
    {
        int basePrice = CardPrice?.Invoke(card) ?? 20 * int.Parse(card.data.GetValueOrDefault("Rarity", "1"));
        Quote(offer, role, basePrice, safeBox: false);
    }

    internal static IEnumerable<(RelicItemConfig Item, int Rarity)> EquippedRelics(RoleTable role,
        RelicItemConfig[] backpack, RelicItemConfig[] topBar)
    {
        // Both rows use the same native menu. Prefer the shop's own clickable copy.
        var seen = new HashSet<string>();
        foreach (var item in backpack.Concat(topBar))
        {
            var data = item.dataConfig;
            // ShowFloatingWindow parses Rarity before creating either menu button.
            if (!item.isActiveAndEnabled || !item.IsSelf || !item.canClick || !item.ifEquipped ||
                data == null || !role.relicList.Contains(data) || !int.TryParse(item.Rarity, out int rarity)) continue;
            string id = data.InstanceID;
            if (!string.IsNullOrEmpty(id) && seen.Add(id)) yield return (item, rarity);
        }
    }

    internal static void QuoteRelic(JObject offer, RoleTable role, int rarity, bool safeBox) =>
        Quote(offer, role, 70 * rarity, safeBox);

    private static void Quote(JObject offer, RoleTable role, int basePrice, bool safeBox)
    {
        // SafeBoxUI displays a Lucky-adjusted price but credits the base through Money.
        // Shop and top-bar RelicItemConfig menus both display GetSaleProceeds.
        int? proceeds = SaleProceeds?.Invoke(role, basePrice);
        offer["price"] = !safeBox && proceeds.HasValue ? proceeds.Value : (int)(basePrice * role.MoneyCal);
        offer["expected_gain"] = proceeds ?? AdventureTransitions.ExpectedGain(basePrice, role.MoneyMultiplier, role.Money);
    }
}
