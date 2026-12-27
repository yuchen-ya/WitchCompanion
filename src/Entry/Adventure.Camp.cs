using System;
using System.Linq;
using System.Reflection;
using Michsky.MUIP;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.UI;
using Witch;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class Adventure
{
    private int foodChangeFrame = -1;

    private void Rest(BreaksUI camp)
    {
        var role = RoleTable.Instance;
        foreach (var food in camp.GetComponentsInChildren<FoodItem>())
        {
            var button = food.button;
            if (food.dataConfig == null || !button.isActiveAndEnabled || !button.IsInteractable()) continue;
            var data = food.dataConfig.data;
            var gain = CampRules.Food(role.San, role.MaxSan, role.isDead, int.Parse(data["Hp"]), int.Parse(data["HPPercent"]));
            var option = Option(food, System.IO.Path.GetFileName(data["Icon"]));
            option["hp_gain"] = gain.hpGain;
            option["max_hp_gain"] = gain.maxHpGain;
            option["revives"] = role.isDead;
            Offer("eat_food", () =>
            {
                button.onClick.Invoke();
                // EatFood destroys the object at the end of the frame.
                foodChangeFrame = Time.frameCount;
            }, option);
        }

        var box = camp.transform.Find("Break-Night/com/Box").GetComponent<Button>();
        if (box.isActiveAndEnabled && box.IsInteractable())
            Offer("open_relics", box.onClick.Invoke, new JObject { ["text"] = "打开私人仓库和背包" });
        var shared = camp.transform.Find("Break-Night/com/LeftBox").GetComponent<Button>();
        if (shared.isActiveAndEnabled && shared.IsInteractable())
            Offer("open_warehouse", shared.onClick.Invoke, new JObject { ["text"] = "打开共享仓库" });
        var leave = camp.transform.Find("Content/CloseRole").GetComponent<Button>();
        if (leave.isActiveAndEnabled && leave.IsInteractable())
            Offer("leave_rest", leave.onClick.Invoke, accepted: () => camp == null || camp.IsClosing);
    }

    // MoveCheck spends the allowance even before the RPC is acknowledged.
    private const BindingFlags CounterFlags = BindingFlags.NonPublic | BindingFlags.Static;
    private static readonly FieldInfo SendCard = typeof(WarehouseUI).GetField("SendCard", CounterFlags)!;
    private static readonly FieldInfo SendRelic = typeof(WarehouseUI).GetField("SendRelic", CounterFlags)!;
    private static readonly FieldInfo GetCard = typeof(WarehouseUI).GetField("GetCard", CounterFlags)!;
    private static readonly FieldInfo GetRelic = typeof(WarehouseUI).GetField("GetRelic", CounterFlags)!;

    // During a tab fade both panels may still be active in the hierarchy.
    private static bool CardsTab(Transform root)
    {
        var tabs = root.Find("Content/Backpack").GetComponent<WindowManager>();
        return tabs.windows[tabs.currentWindowIndex].windowObject.name == "卡牌";
    }

    private void Warehouse(WarehouseUI box, JObject state)
    {
        ButtonAt(box.transform, "Content/ExitButton", "close_warehouse", accepted: () => Open<WarehouseUI>() != box);
        if (GameObject.Find("Breaks")?.GetComponent<BreaksUI>() is not { IsClosing: false }) return;
        bool cards = CardsTab(box.transform);
        if (cards) ButtonAt(box.transform, "Content/Backpack/Buttons/遗物", "warehouse_relics");
        else ButtonAt(box.transform, "Content/Backpack/Buttons/卡牌", "warehouse_cards");

        var role = RoleTable.Instance;
        var player = PlayerManager.Instance;
        int sendCards = 2 - (int)SendCard.GetValue(null)!;
        int sendRelics = 1 - (int)SendRelic.GetValue(null)!;
        int takeCards = 1 - (int)GetCard.GetValue(null)!;
        int takeRelics = 1 - (int)GetRelic.GetValue(null)!;
        var contents = new JArray();
        state["warehouse"] = new JObject
        {
            ["tab"] = cards ? "cards" : "relics", ["items"] = contents,
            ["send_cards_left"] = sendCards, ["send_relics_left"] = sendRelics,
            ["take_cards_left"] = takeCards, ["take_relics_left"] = takeRelics
        };
        foreach (var item in box.GetComponentsInChildren<WarehouseItem>())
        {
            var data = item.dataConfig;
            if (item.warehouseUI != box || data == null || string.IsNullOrEmpty(data.InstanceID) ||
                item.ItemType is not ("Card" or "Relic") || Singleton<GameConfigManager>.Instance.Dlc.IsBlockedItem(data)) continue;
            bool card = item.ItemType == "Card";
            bool take = item.Inwarehouse;
            var option = BuildSnapshot.Definition(data);
            option["name"] = item.itemName;
            if (take)
            {
                // TryMove flips Inwarehouse immediately. The pooled row may still
                // be under its old parent until Mirror refreshes the list.
                if (item.transform.parent != box.warehouseParent ||
                    !(card ? player.ShareCards : player.ShareRelics).Contains(data)) continue;
                option["type"] = item.ItemType;
                contents.Add(option.DeepClone());
                if ((card ? takeCards : takeRelics) <= 0) continue;
                string? destination = card ? CampRules.CardDestination(role, shared: true) : RelicDestination;
                if (destination == null) continue;
                option["destination"] = destination;
            }
            else
            {
                if (cards != card || item.transform.parent != (card ? box.withCardParent : box.withRelicParent) ||
                    (card ? sendCards : sendRelics) <= 0) continue;
                if (card)
                {
                    if (item.ifEquipped ? !role.cardList.Contains(data) || role.cardList.Count <= role.CardBottomCount
                                        : !role.UnCardList.Contains(data)) continue;
                    option["zone"] = item.ifEquipped ? "deck" : "reserve";
                }
                else
                {
                    if (!(item.ifEquipped ? role.relicList : role.WithoutArmedRelicList).Contains(data)) continue;
                    option["zone"] = item.ifEquipped ? "relics" : "unequipped";
                }
                option["destination"] = "warehouse";
            }
            if (card && (!data.Vars.TryGetValue("Tag", out var tags) || tags.Contains("Eternal"))) continue;
            string kind = take ? (card ? "take_shared_card" : "take_shared_relic") : (card ? "share_card" : "share_relic");
            Offer(kind, item.TryMove, option);
        }
    }

    private void PrivateStorage(SafeBoxUI box, JObject state, bool cards)
    {
        var role = RoleTable.Instance;
        state["private_storage"] = new JObject
        {
            ["tab"] = cards ? "cards" : "relics",
            ["card_taken"] = role.GetCardInBack, ["relic_taken"] = role.GetRelic
        };
        if (cards ? role.GetCardInBack : role.GetRelic) return;
        // PutItBack marks the card as taken before checking space.
        string? destination = cards ? CampRules.CardDestination(role, shared: false) : RelicDestination;
        if (destination == null) return;
        var storage = cards ? box.cardBox : box.relicBox;
        foreach (var item in storage.GetComponentsInChildren<SafeBoxItem>())
        {
            var data = item.dataConfig;
            if (item.safeBoxUI != box || item.transform.parent != storage || item.InBackPack || !item.hasInBack ||
                item.isDrag || item.ItemType != (cards ? "Card" : "Relic") || data == null ||
                string.IsNullOrEmpty(data.InstanceID) || Singleton<GameConfigManager>.Instance.Dlc.IsBlockedItem(data)) continue;
            var option = BuildSnapshot.Definition(data);
            option["name"] = item.itemName;
            option["destination"] = destination;
            Bind(cards ? "take_private_card" : "take_private_relic", option, _ =>
            {
                box.PutItBack(item.gameObject);
                relicChangeFrame = Time.frameCount;
                return cards ? role.cardList.Contains(data) || role.UnCardList.Contains(data)
                             : role.relicList.Contains(data) || role.WithoutArmedRelicList.Contains(data);
            });
        }
    }

    private void RelicOrder(Transform equipped)
    {
        var relics = RoleTable.Instance.relicList;
        if (relics.Count < 2) return;
        var items = equipped.GetComponentsInChildren<SafeBoxItem>()
            .Where(item => item.transform.parent == equipped && item.InBackPack && !item.isDrag &&
                item.ItemType == "Relic" && item.dataConfig != null).ToArray();
        var ids = relics.Select(data => data.InstanceID).ToArray();
        if (items.Length != ids.Length || ids.Any(string.IsNullOrEmpty) || ids.Distinct().Count() != ids.Length ||
            !relics.All(data => items.Any(item => item.dataConfig == data))) return;
        Bind("reorder_relics", new JObject { ["instance_ids"] = new JArray(ids) }, command =>
        {
            var order = command["instance_ids"]!.ToObject<string[]>()!;
            CampRules.Reorder(relics, order);
            int first = items.Min(item => item.transform.GetSiblingIndex());
            for (int i = 0; i < order.Length; i++)
                items.Single(item => item.dataConfig == relics[i]).transform.SetSiblingIndex(first + i);
            return relics.Select(data => data.InstanceID).SequenceEqual(order);
        });
    }
}
