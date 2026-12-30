using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Data.Save;
using Michsky.MUIP;
using UIManager = Witch.UI.UIManager;
using Newtonsoft.Json.Linq;
using TMPro;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using Witch;
using Witch.Mod;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

// Rebuild bindings on the Unity thread before dispatch. Never accept a UI path from IPC.
internal sealed partial class Adventure
{
    private const int RelicSlots = 6;
    private readonly Dictionary<(string, string?), Func<JObject, string>> bindings = new();
    private JArray offers = null!;
    private (GameObject Window, RoleTable Buyer)? purchaseDialog;
    private DeckUI? enchantSelector;
    private ShopItem? pendingPurchase;
    private DataConfig? pendingItem;
    private int pendingPrice;
    private int deckOpenedFrame = -1;
    private int relicChangeFrame = -1;
    private readonly HashSet<Transform> claimed = new();
    private BattleRewardsUI? rewardsPanel;
    private CardChoiceUI? openedCardGroup;
    private readonly JArray cardGroups = new();
    private GameExitUI? settlement;
    private readonly AdventureTransitions transitions = new();
    internal MapReadiness MapReady { get; } = new();
    private static readonly FieldInfo Evaluated = typeof(GameExitUI).GetField("hasEvaluated", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo Closed = typeof(GameExitUI).GetField("hasClosed", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo ChoiceData = typeof(CardChoiceItem).GetField("dataConfig", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo ChoiceReady = typeof(CardChoiceItem).GetField("canClick", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo IgnoreTriggerUntil = typeof(DialogueUI).GetField("ignoreTriggerUntil", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo DialogueTyping = typeof(DialogueUI).GetField("typingSoundCoroutine", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo WaitingQueue = typeof(UIManager).GetField("waitingQueue", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo? LegacyRewardMoney = typeof(BattleRewardsUI).GetField("Money", BindingFlags.NonPublic | BindingFlags.Instance);
    private static readonly FieldInfo MapClosing = typeof(MapSelectUI).GetField("isCloseing", BindingFlags.NonPublic | BindingFlags.Instance)!;
    private static readonly FieldInfo ScriptSelecting = typeof(ScriptExecutor).GetField("deckUiSelectBusy", BindingFlags.NonPublic | BindingFlags.Static)!;
    private static readonly FieldInfo FirstRelicWarning = typeof(ShopItem).GetField("firstBuy", BindingFlags.NonPublic | BindingFlags.Static)!;

    private static string RelicDestination => RoleTable.Instance.relicList.Count >= RelicSlots ? "unequipped" : "relics";

    internal void Install(ModConfig config, bool nativeAi)
    {
        this.nativeAi = nativeAi;
        // The last client can receive RpcTryChange during the same call.
        config.AddMethodHookBefore(typeof(EventUI), nameof(EventUI.TryChangeMap), _ => transitions.SubmitEvent());
        // BattleRewardsUI.Entry calls TryChange before closing its window.
        config.AddMethodHookBefore(typeof(MapManager), nameof(MapManager.TryChange), _ =>
            transitions.TryChange(Open<BattleRewardsUI>() != null));
        config.AddMethodHookAfter(typeof(MapManager), nameof(MapManager.RequestNextMap), _ => MapReady.Requested());
        config.AddMethodHookAfter(typeof(MapSelectUI), "ConfirmNextMap", context => MapReady.Confirm(context.Target));
        config.AddMethodHookBefore(typeof(CurtainTurnUI), nameof(CurtainTurnUI.Play), _ => ClearWait());
        config.AddMethodHookBefore(typeof(ShopUI), nameof(ShopUI.OnDestroy), context =>
            TradeRules.DetachClosingShop(RoleTable.Instance, (ShopUI)context.Target));
    }

    internal void ClearWait() => transitions.Clear();

    private static bool ReadyMarkVisible()
    {
        var bar = Open<TopBarUI>();
        return bar != null && bar.IdToStatusItem.TryGetValue(RoleTable.Instance.Id, out var item) &&
            item != null && item.transform.Find("Done").gameObject.activeInHierarchy;
    }

    private static T? Open<T>() where T : UIBase
    {
        var ui = UIManager.Instance.GetUI<T>(typeof(T).Name);
        return ui != null && ui.isActiveAndEnabled ? ui : null;
    }

    private void Offer(string kind, Action perform, JObject? details = null, Func<bool>? accepted = null)
        => BindResult(kind, details ?? new JObject(), _ =>
        {
            perform();
            return accepted == null || accepted() ? "submitted" : "unconfirmed";
        });

    private void Bind(string kind, JObject details, Func<JObject, bool> perform)
        => BindResult(kind, details, command => perform(command) ? "submitted" : "unconfirmed");

    private void BindResult(string kind, JObject details, Func<JObject, string> perform)
    {
        details["kind"] = kind;
        var key = (kind, (string?)details["instance_id"]);
        if (bindings.TryAdd(key, perform)) offers.Add(details);
    }

    private static bool Enabled(ButtonManager button) =>
        button != null && button.isActiveAndEnabled && button.isInteractable;

    private void ButtonAt(Transform root, string path, string kind, JObject? details = null, Func<bool>? accepted = null)
    {
        var button = root.Find(path)?.GetComponent<ButtonManager>();
        if (button != null && Enabled(button)) Offer(kind, button.onClick.Invoke, details, accepted);
    }

    private static JObject Option(UnityEngine.Component component, string text) =>
        new() { ["instance_id"] = component.GetInstanceID().ToString(), ["text"] = text };

    private static string Label(Transform root, string path) =>
        root.Find(path)?.GetComponent<TMP_Text>()?.text ?? "";

    internal void Capture(JObject state, JArray actions, bool host = false)
    {
        bindings.Clear();
        claimed.RemoveWhere(item => item == null);
        offers = actions;
        state["phase"] = "adventure";
        // A reward can briefly add a seventh relic. RoleTable moves the excess
        // to the backpack after two frames. Don't bind any clicks to that state.
        if (RoleTable.Instance.relicList.Count > RelicSlots)
        {
            state["animating"] = true;
            return;
        }
        if (PlayerManager.Instance == null || PlayerManager.Instance.isServer != host) return;
        var window = UIManager.Instance.WindowObj;
        if (!AdventureTransitions.CanvasReady(state, Open<CurtainTurnUI>() != null,
            UIManager.Instance.canvasTf.GetComponent<CanvasGroup>().blocksRaycasts, window != null)) return;
        if (UIManager.Instance.InputObj != null || Open<SettingUI>() != null ||
            Open<BackpackUI>() != null || Open<DictionaryUI>() != null) return;
        if (window != null)
        {
            ConfirmPurchase(state, window);
            return;
        }
        purchaseDialog = null;
        if (Open<GameExitUI>() is { } exit)
        {
            state["phase"] = "settlement";
            state["outcome"] = GameExitUI.loss ? "loss" :
                MapManager.Instance.WinTheGame() ? "unknown" : "early_exit";
            if ((bool)Evaluated.GetValue(exit)! && !(bool)Closed.GetValue(exit)! && settlement != exit)
                Offer("finish_run", () => settlement = exit, Option(exit, "确认结算并返回主菜单"));
            return;
        }
        if (Open<ItemShowUI>() is { } popup)
        {
            state["phase"] = "item";
            string text = Label(popup.transform, "Content/Item/Name") + "\n" + Label(popup.transform, "Content/Item/Description");
            state["confirmation"] = text;
            ButtonAt(popup.transform, "Content/Confirm", "acknowledge_item", new JObject { ["text"] = text },
                () => Open<ItemShowUI>() != popup);
            return;
        }
        if (AdventureTransitions.WaitingForItem(state,
            (Dictionary<string, Queue<string>>)WaitingQueue.GetValue(UIManager.Instance)!)) return;
        if (Open<DeckUI>() is { } selector)
        {
            state["phase"] = "card_selection";
            if (selector == enchantSelector) SelectCard(selector, state, enchant: true);
            else if (Open<EventUI>() != null && (bool)ScriptSelecting.GetValue(null)!)
                SelectCard(selector, state, enchant: false);
            return;
        }
        // Close removes the selector from UIManager before OnDisable commits the charge.
        if (enchantSelector != null && enchantSelector.isActiveAndEnabled)
        {
            state["phase"] = "card_selection";
            state["animating"] = true;
            var selected = enchantSelector.GetComponentsInChildren<DisplayCard>().FirstOrDefault(card => card.isSelect);
            state["enchantment"] = Enchantment(selected?.dataConfig.InstanceID);
            return;
        }
        enchantSelector = null;
        if (Open<DialogueUI>() is { } dialogue)
        {
            state["phase"] = "dialogue";
            if (dialogue.transform.Find("History").gameObject.activeInHierarchy) return;
            // ShowChoice follows DOText. Never bind the trigger to a partial line
            // or to the old option buttons pending destruction after a click.
            if (!AdventureTransitions.DialogueReady(state, DialogueTyping.GetValue(dialogue) != null,
                Time.unscaledTime, (float)IgnoreTriggerUntil.GetValue(dialogue)!)) return;
            state["dialogue"] = dialogue.transform.Find("Content/text")?.GetComponent<TMP_Text>()?.text;
            foreach (var button in dialogue.transform.Find("Options").GetComponentsInChildren<ButtonManager>())
                if (Enabled(button) && button.name.StartsWith("Item_", StringComparison.Ordinal))
                    Offer("choose_option", button.onClick.Invoke, Option(button, button.buttonText));
            var trigger = dialogue.transform.Find("Content/trigger").GetComponent<Button>();
            if (offers.Count == 0 && trigger.isActiveAndEnabled && trigger.IsInteractable())
                Offer("advance_dialogue", trigger.onClick.Invoke, new JObject { ["text"] = state["dialogue"] });
            return;
        }
        if (Open<OutDeckUI>() is { } deck)
        {
            state["phase"] = "deck";
            if (!transitions.CanPrepare(state, ReadyMarkVisible())) return;
            // ShowMsg repopulates pooled slots at frame end. Hide disables input before fading out.
            if (deckOpenedFrame == Time.frameCount || !deck.GetComponent<CanvasGroup>().blocksRaycasts ||
                Open<MapSelectUI>() is { } underlyingMap && MapBusy(underlyingMap))
                state["animating"] = true;
            else Deck(deck, state);
            return;
        }
        if (Open<CardChoiceUI>() is { } choice)
        {
            state["phase"] = "card_reward";
            // Select adds the card immediately, but closes this panel after its exit animation.
            if (claimed.Contains(choice.transform))
            {
                state["animating"] = true;
                return;
            }
            CardReward(choice, state);
            if (choice == openedCardGroup && rewardsPanel != null && cardGroups.Count != 0 && state["card_reward"] != null)
                state["after_card_reward_cards"] = cardGroups.DeepClone();
            return;
        }
        if (Open<BattleRewardsUI>() is { } rewards)
        {
            state["phase"] = "rewards";
            // Start builds the reward list.
            if (!rewards.didStart)
            {
                state["animating"] = true;
                return;
            }
            if (Blessing(rewards.transform, state))
            {
                // Only previously visible groups on this panel can be named for a
                // later step. They are not clickable during the blessing choice.
                if (rewardsPanel == rewards && cardGroups.Count != 0)
                    state["after_blessing_cards"] = cardGroups.DeepClone();
                return;
            }
            rewardsPanel = rewards;
            openedCardGroup = null;
            cardGroups.Clear();
            if (rewards.itemList == null) return;
            state["card_rewards_remaining"] = rewards.CardCount;
            foreach (var item in rewards.itemList.GetComponentsInChildren<PointUse>())
            {
                var button = item.GetComponent<ButtonManager>();
                if (!Enabled(button) || claimed.Contains(item.transform)) continue;
                var reward = Option(item, Label(item.transform, "Normal/texts/title"));
                reward["description"] = Label(item.transform, "Normal/texts/description");
                // RandomSetCard and RandomAddBless both set RewardType to "Bless".
                bool card = item.RewardType == "Bless" &&
                    item.transform.Find("Normal/texts/Icon").GetComponent<Image>().sprite == rewards.cardIcon;
                reward["reward_type"] = card ? "Card" : item.RewardType;
                var group = card ? Option(item, (string)reward["text"]!) : null;
                if (group != null) cardGroups.Add(group);
                if (item.dataConfig != null) reward["definition_id"] = item.dataConfig.data["Id"];
                if (item.RewardType == "Relic") reward["destination"] = RelicDestination;
                if (item.RewardType == "Money" && int.TryParse(item.itemDescription, out int displayed))
                {
                    // Build 27728236 credits the displayed row. pendingMoney sums all unclaimed rows.
                    var role = RoleTable.Instance;
                    reward["display_gain"] = displayed;
                    reward["expected_gain"] = AdventureTransitions.ExpectedBattleGain(
                        displayed, (int?)LegacyRewardMoney?.GetValue(rewards), role.MoneyMultiplier, role.Money);
                }
                Offer("choose_reward", () =>
                {
                    claimed.Add(item.transform);
                    button.onClick.Invoke();
                    if (group != null)
                    {
                        // Only the other groups seen on this same reward panel can follow a pick.
                        group.Remove();
                        openedCardGroup = Open<CardChoiceUI>();
                    }
                }, reward, () => !card || Open<CardChoiceUI>() != null);
            }
            if (rewards.CardCount == 0)
                ButtonAt(rewards.transform, "Window Manager/Close", "finish_rewards", accepted: () => Open<BattleRewardsUI>() != rewards);
            return;
        }
        if (Open<FightUI>() is { } fight && fight.chest != null && fight.chest.activeInHierarchy)
        {
            state["phase"] = "chest";
            var button = fight.chest.GetComponent<Button>();
            if (button.isActiveAndEnabled && button.IsInteractable() && FightManager.Instance != null &&
                FightManager.Instance.fightType != FightType.Loss && fight.chest.transform.Find("body/Close").gameObject.activeSelf)
                Offer("choose_reward", button.onClick.Invoke, Option(button, "打开宝箱"),
                    () => Open<BattleRewardsUI>() != null);
            return;
        }
        if (Open<WarehouseUI>() is { } warehouse)
        {
            state["phase"] = "warehouse";
            Warehouse(warehouse, state);
            return;
        }
        if (Open<SafeBoxUI>() is { } box)
        {
            state["phase"] = "relics";
            // Item.RemoveFromParent restores the vacant slot at the end of this frame.
            if (relicChangeFrame == Time.frameCount) state["animating"] = true;
            else Relics(box, state);
            return;
        }
        if (GameObject.Find("Breaks")?.GetComponent<BreaksUI>() is { IsClosing: false } camp)
        {
            state["phase"] = "rest";
            if (foodChangeFrame == Time.frameCount) state["animating"] = true;
            else Rest(camp);
            return;
        }
        ShopUI? shop = Open<ShopUI>() ?? (ShopUI?)Open<DestinyTreeUI>() ?? Open<CardEnchUI>();
        if (shop != null)
        {
            state["phase"] = "shop";
            // RoleTable schedules automatic equipping for the next frame.
            if (relicChangeFrame == Time.frameCount)
            {
                state["animating"] = true;
                return;
            }
            if (shop is DestinyTreeUI && Blessing(shop.transform, state)) return;
            Shop(shop, state);
            EquippedRelics(shop);
        }
        else if (Open<EventUI>() is { } encounter)
        {
            state["phase"] = "event";
            var content = encounter.transform.Find("Windows/Map0/Content");
            var scroll = content.Find("Description/Main/Scroll View");
            state["dialogue"] = scroll.Find("Viewport/Content").GetComponent<TMP_Text>().text;
            foreach (var button in content.Find("Selector").GetComponentsInChildren<ButtonManager>())
            {
                if (!Enabled(button) || !button.name.StartsWith("option", StringComparison.Ordinal)) continue;
                string label = button.normalCG.transform.Find("Description").GetComponent<TMP_Text>().text;
                var option = Option(button, label);
                // EndEvent clones the selected button, including the previous choice's tooltip.
                if (label != "exitevent".Localize("EventUI") &&
                    button.GetComponent<KeywordDisplay>()?.text is { } tip && !string.IsNullOrWhiteSpace(tip))
                    option["tooltip"] = tip;
                Offer("choose_option", button.onClick.Invoke, option);
            }
            var next = scroll.parent.Find("Next") ?? scroll.Find("Next");
            if (offers.Count == 0 && next != null && next.gameObject.activeInHierarchy)
                Offer("advance_dialogue", () => ExecuteEvents.Execute(scroll.gameObject,
                    new PointerEventData(EventSystem.current), ExecuteEvents.pointerClickHandler),
                    new JObject { ["text"] = state["dialogue"] }, () => !next.gameObject.activeInHierarchy);
            return;
        }
        else if (Open<MapSelectUI>() is { } map)
        {
            state["phase"] = "map";
            if (ReadyMarkVisible()) state["waiting_for_team"] = true;
            if (MapBusy(map))
            {
                state["animating"] = true;
                return;
            }
            var route = new JArray();
            foreach (Transform node in map.transform.Find("Map/NodeContent"))
            {
                var card = node.GetComponentInChildren<MapItem>();
                route.Add(new JObject { ["slot"] = node.name, ["text"] = card == null ? null : MapTitle(card) });
            }
            state["options"] = route;
            Map(map, host);
            EquippedRelics();
        }
        else if (!transitions.CanPrepare(state, ReadyMarkVisible())) return;
        OpenDeck();
    }

    private static bool MapBusy(MapSelectUI map) =>
        map.cardContainer == null || map.IsAnimating || (bool)MapClosing.GetValue(map)!;

    private void OpenDeck()
    {
        if (Open<TopBarUI>() is { } bar && ReferenceEquals(bar.roleTable, RoleTable.Instance))
            ButtonAt(bar.transform, "Content/Buttons/CardBack", "open_deck", accepted: () =>
            {
                deckOpenedFrame = Time.frameCount;
                return Open<OutDeckUI>() != null;
            });
    }

    private void CardReward(CardChoiceUI choice, JObject state)
    {
        var cards = choice.GetComponentsInChildren<CardChoiceItem>();
        // FadeIn sets canClick before DORotate(Vector3.zero) finishes. The text can
        // already be opaque on that frame, so check the face orientation as well.
        if (!choice.didStart || cards.Length == 0 || cards.Any(item => !(bool)ChoiceReady.GetValue(item)! ||
            item.transform.rotation != Quaternion.identity ||
            item.transform.Find("Front/字体/msgTxt").GetComponent<TMP_Text>().alpha < 1f))
        {
            state["animating"] = true;
            return;
        }

        var role = RoleTable.Instance;
        int count = role.UnCardList.Count;
        bool full = count >= role.MaxAlCardCount;
        var candidates = new JArray();
        var reward = new JObject
        {
            ["candidates"] = candidates, ["reserve_count"] = count, ["reserve_max"] = role.MaxAlCardCount
        };
        if (full) reward["blocked_reason"] = "reserve_full";
        state["card_reward"] = reward;
        foreach (var item in cards)
        {
            var data = (DataConfig)ChoiceData.GetValue(item)!;
            var face = BuildSnapshot.CardFace(item.transform, data);
            candidates.Add(face);
            var button = item.GetComponent<Button>();
            // The child Trigger's Image receives UI clicks independently of ObjectGroup's colliders.
            if (!button.isActiveAndEnabled || !button.IsInteractable())
                face["blocked_reason"] = "button_disabled";
            else if (!full)
                Bind("choose_reward", BuildSnapshot.Definition(data), _ =>
                {
                    button.onClick.Invoke();
                    if (role.UnCardList.Count != count + 1 || !role.UnCardList.Contains(data)) return false;
                    claimed.Add(choice.transform);
                    return true;
                });
        }
        ButtonAt(choice.transform, "Button", "skip_reward", accepted: () => Open<CardChoiceUI>() != choice);
        OpenDeck();
    }

    private void Map(MapSelectUI map, bool host)
    {
        var manager = MapManager.Instance;
        if (host)
        {
            var nodes = map.GetNodes();
            if (nodes.Any(node => node.data == null))
            {
                if (manager.CurrentMode == "Normal" && manager.Level < 30 && manager.Level % 6 == 0 && nodes.Length == 6)
                    Encounters(map, nodes);
                return;
            }
        }
        else if (manager.Level < 25 && (manager.mapList.Length != 6 || manager.mapList.Any(id => id == null) ||
                 manager.mapData.Length != 6 || manager.mapData.Any(id => id == null))) return;
        var next = map.transform.Find("Next")?.GetComponent<ButtonManager>();
        if (next != null && Enabled(next))
            BindResult("map_ready", new JObject(), _ => MapReady.Submit(map, next.onClick.Invoke));
    }

    private static string MapTitle(MapItem card)
    {
        var title = card.transform.Find("Front/Attribute/Name") ?? card.transform.Find("Front/字体/nameTxt");
        return title != null && title.gameObject.activeInHierarchy ? title.GetComponent<TMP_Text>().text : "?";
    }

    // Only the host can drag a visible card from the map hand to an empty, unlocked node.
    private void Encounters(MapSelectUI map, MapTree.Node[] nodes)
    {
        var row = map.transform.Find("Map/NodeContent");
        if (row.childCount != nodes.Length) return;
        var slots = new Dictionary<string, SwapContentIdentity>();
        for (int i = 1; i < nodes.Length - 1; i++)
        {
            var slot = row.GetChild(i).GetComponent<SwapContentIdentity>();
            if (slot == null || nodes[i].data != null || slot.Content != slot.transform.Find("Content") ||
                slot.Content.Find("Null")?.gameObject.activeInHierarchy != true ||
                slot.Content.GetComponentInChildren<MapItem>() != null || (slot.CheckType && slot.ItemName != "Map")) continue;
            slots.Add(slot.name, slot);
        }
        if (slots.Count == 0) return;
        var hand = map.transform.Find("MapSelect");
        foreach (var card in hand.GetComponentsInChildren<MapItem>())
        {
            if (card.transform.parent != hand || card.node?.data == null || card.ItemType != "Map" ||
                card.hasSelected || card.isDrag || !card.GetComponent<ObjectGroup>().blocksRaycasts) continue;
            var option = Option(card, MapTitle(card));
            option["type"] = card.node.data["Type"];
            option["targets"] = new JArray(slots.Keys);
            Bind("choose_encounter", option, command =>
            {
                if ((string?)command["target_id"] is not string target || !slots.TryGetValue(target, out var slot)) return false;
                card.AddToList(slot);
                if (card.transform.parent != slot.Content) return false;
                // Mirror MapItem.RayCheck's successful drop. SetNodes performs the network sync.
                map.SetNodes();
                card.hasSelected = true;
                card.initAngle = Vector3.zero;
                card.transform.localScale = Vector3.one;
                map.UpdateCardItemPos();
                return nodes[slot.transform.GetSiblingIndex()].data == card.node.data;
            });
        }
    }

    private bool Blessing(Transform root, JObject state)
    {
        // The previous choice stays alive for its exit animation. Only bind the latest panel.
        for (int i = root.childCount - 1; i >= 0; i--)
        {
            var panel = root.GetChild(i);
            if (panel.name != "BlessChoice(Clone)" || !panel.gameObject.activeInHierarchy) continue;
            if (claimed.Contains(panel)) return false;
            state["phase"] = "blessing";
            int count = RoleTable.Instance.blessingConfigs.Count;
            foreach (var item in panel.GetComponentsInChildren<PointUse>())
            {
                if (item.name is not ("Blessing1" or "Blessing2" or "Blessing3")) continue;
                var button = item.transform.Find("button").GetComponent<ButtonManager>();
                if (!Enabled(button)) continue;
                Offer("choose_reward", () =>
                {
                    claimed.Add(panel);
                    button.onClick.Invoke();
                }, Option(item, item.DesList), () => RoleTable.Instance.blessingConfigs.Count > count);
            }
            return true;
        }
        return false;
    }

    private bool Pending(ShopUI? shop) =>
        shop != null && pendingPurchase != null && pendingPurchase.shop == shop &&
        pendingPurchase.transform.IsChildOf(shop.ShopTran) && pendingPurchase.canClick &&
        ReferenceEquals(pendingItem, pendingPurchase.dataConfig) && pendingPurchase.itemPrice == pendingPrice &&
        RoleTable.Instance.Money >= pendingPrice && Enabled(pendingPurchase.transform.Find("val").GetComponent<ButtonManager>());

    private void ConfirmPurchase(JObject state, GameObject window)
    {
        // Reclaiming control can resume this native dialog, never a replacement or another buyer's.
        if (purchaseDialog is not { } purchase || !ReferenceEquals(window, purchase.Window) ||
            !ReferenceEquals(RoleTable.Instance, purchase.Buyer)) return;
        var dialog = window.GetComponent<ModalWindowManager>();
        // The native tween populates the warning text after creating the modal.
        if (!dialog.isActiveAndEnabled || !dialog.isOn || string.IsNullOrWhiteSpace(dialog.descriptionText)) return;
        state["confirmation"] = dialog.descriptionText;
        if (Pending(Open<ShopUI>()) && pendingPurchase!.isActiveAndEnabled && pendingPurchase.ItemType == "Relic" &&
            Enabled(dialog.confirmButton))
        {
            var details = Option(dialog, dialog.descriptionText);
            details["price"] = pendingPrice;
            details["item"] = BuildSnapshot.Definition(pendingItem!);
            details["destination"] = RelicDestination;
            Bind("confirm", details, _ =>
            {
                purchaseDialog = null;
                dialog.confirmButton.onClick.Invoke();
                return ReceivedRelic();
            });
        }
        if (Enabled(dialog.cancelButton))
            Offer("cancel", () =>
            {
                purchaseDialog = null;
                dialog.cancelButton.onClick.Invoke();
            }, Option(dialog, dialog.descriptionText), () => dialog == null || !dialog.isOn);
    }

    private bool ReceivedRelic()
    {
        var role = RoleTable.Instance;
        if (!role.WithoutArmedRelicList.Contains(pendingItem!) && !role.relicList.Contains(pendingItem!)) return false;
        relicChangeFrame = Time.frameCount;
        return true;
    }

    private JObject Enchantment(string? selected = null)
    {
        var seal = BuildSnapshot.Definition(pendingItem!);
        seal["name"] = pendingPurchase!.itemName;
        seal["effect"] = pendingPurchase.itemDescription;
        seal["price"] = pendingPrice;
        if (selected != null) seal["selected_instance_id"] = selected;
        return seal;
    }

    private void SelectCard(DeckUI selector, JObject state, bool enchant)
    {
        var content = selector.transform.Find("Window Manager/Windows/新牌堆/Content");
        if (!content.gameObject.activeInHierarchy) return;
        state["dialogue"] = Label(content, "Description");
        ButtonAt(selector.transform, "ExitButton", "cancel", Option(selector, enchant ? "取消铭刻" : "关闭选牌"),
            () => Open<DeckUI>() != selector);
        if (enchant)
        {
            if (!Pending(Open<CardEnchUI>())) return;
            state["enchantment"] = Enchantment();
        }
        var role = RoleTable.Instance;
        var list = content.Find("List View Custom/Scroll Area/List");
        foreach (var card in list.GetComponentsInChildren<DisplayCard>())
        {
            var data = card.dataConfig;
            if (data == null || (enchant && (card.isSelect || role.enchasedDict.ContainsKey(data.InstanceID))) ||
                (!role.cardList.Contains(data) && !role.UnCardList.Contains(data))) continue;
            var button = card.transform.parent.GetComponent<ButtonManager>();
            if (!Enabled(button)) continue;
            var option = BuildSnapshot.Definition(data);
            if (!enchant)
            {
                bool selected = card.isSelect;
                option["selected"] = selected;
                Offer("choose_option", button.onClick.Invoke, option, () => card == null || card.isSelect != selected);
                continue;
            }
            option["price"] = pendingPrice;
            option["seal"] = BuildSnapshot.Definition(pendingItem!);
            option["zone"] = role.cardList.Contains(data) ? "deck" : "reserve";
            Offer("choose_enchant_card", button.onClick.Invoke, option,
                () => (Open<DeckUI>() != selector && card != null && card.isSelect) ||
                    (role.enchasedDict.TryGetValue(data.InstanceID, out var seal) && seal == pendingItem));
        }
    }

    private void Shop(ShopUI shop, JObject state)
    {
        var role = RoleTable.Instance;
        var inventory = new JArray();
        foreach (var slot in shop.ShopTran.GetComponentsInChildren<ShopItem>())
        {
            if (slot.shop != shop || claimed.Contains(slot.transform) ||
                slot.ItemType is not ("Card" or "Relic" or "Bless" or "RandomBlessing" or "EnchTag")) continue;
            bool random = slot.ItemType == "RandomBlessing";
            if (random ? shop is not DestinyTreeUI tree || tree.Cost != slot.itemPrice : slot.dataConfig == null) continue;
            var button = slot.transform.Find("val").GetComponent<ButtonManager>();
            JObject item;
            if (slot.ItemType == "Card")
                item = BuildSnapshot.CardFace(slot.transform.Find("CardItem"), slot.dataConfig!);
            else
            {
                item = random ? Option(slot, slot.ItemType) : BuildSnapshot.Definition(slot.dataConfig!);
                item["name"] = Label(slot.transform, "Item/name/Title");
                item["effect"] = random ? slot.keywordDisplay.text : slot.itemDescription;
                if (!random) item["rarity"] = int.Parse(slot.dataConfig!.data["Rarity"]);
            }
            item["price"] = slot.itemPrice;
            item["type"] = slot.ItemType;
            if (slot.ItemType == "EnchTag") item["preview_only"] = true;
            bool requiresConfirmation = false;
            if (slot.ItemType == "Relic")
            {
                item["destination"] = RelicDestination;
                // ShopItem only asks the first time the six slots are full, even after a cancellation.
                requiresConfirmation = role.relicList.Count >= RelicSlots && (bool)FirstRelicWarning.GetValue(null)!;
                item["requires_confirmation"] = requiresConfirmation;
            }
            inventory.Add(item);
            if (!Enabled(button) || !slot.canClick || slot.itemPrice < 0 || role.Money < slot.itemPrice ||
                (slot.ItemType == "EnchTag" && !role.cardList.Concat(role.UnCardList).Any(card => !role.enchasedDict.ContainsKey(card.InstanceID))) ||
                (slot.ItemType == "Card" && role.UnCardList.Count >= role.MaxAlCardCount)) continue;
            Bind("buy", (JObject)item.DeepClone(), _ =>
            {
                pendingPurchase = slot;
                pendingItem = slot.dataConfig;
                pendingPrice = slot.itemPrice;
                int previousCount = role.BuyBlessCount;
                int money = role.Money;
                // EnchTag's native button calls EnchTryBuy. TryBuy would charge twice.
                button.onClick.Invoke();
                if (slot.ItemType == "EnchTag")
                {
                    enchantSelector = Open<DeckUI>();
                    return enchantSelector != null && (int)role.Money == money;
                }
                if (random) return role.BuyBlessCount > previousCount;
                // TryBuy consumes firstBuy synchronously when opening the capacity warning.
                if (requiresConfirmation && !(bool)FirstRelicWarning.GetValue(null)! && UIManager.Instance.WindowObj != null)
                {
                    purchaseDialog = (UIManager.Instance.WindowObj, role);
                    return true;
                }
                bool owned = slot.ItemType switch
                {
                    "Card" => role.UnCardList.Contains(pendingItem!),
                    "Relic" => ReceivedRelic(),
                    "Bless" => role.blessingConfigs.Contains(pendingItem!),
                    _ => false
                };
                if (owned) claimed.Add(slot.transform);
                return owned;
            });
        }
        var details = new JObject { ["items"] = inventory };
        state["shop"] = details;
        SellCards(shop, role);
        if (shop is not (CardEnchUI or DestinyTreeUI))
        {
            int count = shop.flushedCount;
            int cost = count * shop.flushmoneychange + 20;
            details["refresh_price"] = cost;
            details["refresh_left"] = shop.maxFlushedCount - count;
            if (count < shop.maxFlushedCount && role.Money >= cost)
                ButtonAt(shop.transform, "Content/Refresh", "refresh_shop", new JObject { ["price"] = cost },
                    () => shop.flushedCount > count);
        }
        ButtonAt(shop.transform, "ExitButton", "leave_shop",
            accepted: () => UIManager.Instance.GetUI<ShopUI>(shop.GetType().Name) != shop);
    }

    private void SellCards(ShopUI shop, RoleTable role)
    {
        if (shop.SellCardPrefab == null) return;
        bool slotMode = GameSaveManager.GetSaveType() == "Slot";
        foreach (var slot in shop.SellCardPrefab.transform.parent.GetComponentsInChildren<SellItem>())
        {
            var card = slot.dataConfig;
            if (slot.shop != shop || !slot.isActiveAndEnabled || !slot.canClick || slot.isDrag ||
                slot.ItemType != "Card" || card == null) continue;

            // CanSell writes ifEquipped. Read the actual zone without mutating it.
            bool active = role.cardList.Contains(card);
            if (active ? role.cardList.Count <= role.CardBottomCount : !role.UnCardList.Contains(card)) continue;
            if (TradeRules.CanRemoveCard(card, slotMode, selling: true))
                OfferCardSale(slot, role, card, active, slot.TrySell);
        }
    }

    private static JObject CardRemoval(RoleTable role, DataConfig card, bool equipped)
    {
        var item = BuildSnapshot.Definition(card);
        item["zone"] = equipped ? "deck" : "reserve";
        if (role.enchasedDict.TryGetValue(card.InstanceID, out var seal))
            item["seal"] = BuildSnapshot.Definition(seal);
        return item;
    }

    private static bool CardRemoved(RoleTable role, DataConfig card) =>
        !role.cardList.Contains(card) && !role.UnCardList.Contains(card);

    private void OfferCardSale(Item slot, RoleTable role, DataConfig card, bool equipped, Action sell)
    {
        var item = CardRemoval(role, card, equipped);
        TradeRules.QuoteCard(item, role, card);
        int balance = (int)role.Money + (int)item["expected_gain"]!;
        Offer("sell_card", () =>
        {
            sell();
            if (slot.floatingWindow.showItem == slot.transform) slot.HideFloatingWindow();
        }, item, () => CardRemoved(role, card) && (int)role.Money == balance);
    }

    private void Deck(OutDeckUI deck, JObject state)
    {
        var role = RoleTable.Instance;
        if (deck.OutDeckUIData.Id != role.Id ||
            !ReferenceEquals(deck.OutDeckUIData.cardList, role.cardList) ||
            !ReferenceEquals(deck.OutDeckUIData.UnCardList, role.UnCardList)) return;
        // Match ShowCard's menu when an open shop is underneath the deck panel.
        bool selling = UIManager.Instance.GetUI<ShopUI>(nameof(ShopUI)) != null ||
            UIManager.Instance.GetUI<DestinyTreeUI>(nameof(DestinyTreeUI)) != null ||
            UIManager.Instance.GetUI<CardEnchUI>(nameof(CardEnchUI)) != null;
        bool slotMode = GameSaveManager.GetSaveType() == "Slot";
        int money = role.Money;
        var blockers = new JArray();
        foreach (var card in deck.GetComponentsInChildren<ShowCard>())
        {
            if (card.cardShowUI != deck || card.dataConfig == null || !card.canClick || card.isDrag) continue;
            var data = card.dataConfig;
            bool equipped = role.cardList.Contains(data);
            if (equipped != card.ifEquipped || (!equipped && !role.UnCardList.Contains(data))) continue;
            bool minimum = equipped && role.cardList.Count <= role.CardBottomCount;
            string? moveBlock = null;
            if (minimum) moveBlock = "deck_min";
            else if (equipped && role.UnCardList.Count >= role.MaxAlCardCount) moveBlock = "reserve_full";
            else if (!equipped && !CanCarryItem(data, card: true)) moveBlock = "protected";
            else if (!equipped && role.cardList.Count >= role.CardTopCount) moveBlock = "deck_max";
            if (moveBlock == null)
            {
                var move = BuildSnapshot.Definition(data);
                move["destination"] = equipped ? "reserve" : "deck";
                Offer("move_card", card.MoveItem, move, () => role.cardList.Contains(data) == !equipped &&
                    role.UnCardList.Contains(data) == equipped && (int)role.Money == money);
            }

            int price = card.DestroyCost;
            string? removeBlock = null;
            if (minimum) removeBlock = "deck_min";
            else if (!TradeRules.CanRemoveCard(data, slotMode, selling)) removeBlock = "protected";
            else if (!selling && price < 0) removeBlock = "invalid_price";
            else if (!selling && money < price) removeBlock = "insufficient_money";
            else if (data.data.GetValueOrDefault("Type", "") == "诅咒" && role.VarsMap["Wisdom"] < (selling ? 20 : price))
                removeBlock = "insufficient_wisdom";

            if (moveBlock != null || removeBlock != null)
            {
                var blocked = new JObject { ["instance_id"] = data.InstanceID, ["zone"] = equipped ? "deck" : "reserve" };
                if (moveBlock != null) blocked["move"] = moveBlock;
                if (removeBlock != null) blocked["remove"] = removeBlock;
                if (removeBlock == "insufficient_money") blocked["price"] = price;
                blockers.Add(blocked);
            }
            if (removeBlock != null) continue;
            if (selling)
            {
                OfferCardSale(card, role, data, equipped, card.SellItem);
                continue;
            }
            var item = CardRemoval(role, data, equipped);
            item["price"] = price;
            Offer("decompose_card", card.DecomposeItem, item,
                () => CardRemoved(role, data) && (int)role.Money == money - price);
        }
        if (blockers.Count != 0) state["deck_blockers"] = blockers;
        Offer("close_deck", deck.Hide, accepted: () => Open<OutDeckUI>() != deck ||
            !deck.GetComponent<CanvasGroup>().blocksRaycasts);
    }

    // Opening a menu mutates UI state. Do so only for an explicit action and
    // match the exact localized button on the chosen instance.
    private static string SelectRelicOption(Item item, Action openMenu, string label, Func<bool> accepted)
    {
        var menu = item.floatingWindow;
        openMenu();
        var content = menu.transform.Find("content");
        var buttons = content?.GetComponentsInChildren<ButtonManager>()
            .Where(button => Enabled(button) && button.buttonText == label).ToArray();
        if (menu.showItem != item.transform || buttons is not { Length: 1 })
        {
            // No native click was sent. A fresh decision is safe even if the label changed.
            menu.Hide();
            return "stale";
        }
        buttons[0].onClick.Invoke();
        return accepted() ? "submitted" : "unconfirmed";
    }

    private void SellRelic(Item item, RoleTable role, string zone, int rarity, Action openMenu)
    {
        var data = item.dataConfig;
        var option = BuildSnapshot.Definition(data);
        option["zone"] = zone;
        TradeRules.QuoteRelic(option, role, rarity, safeBox: item is SafeBoxItem);
        BindResult("sell_relic", option, _ =>
        {
            string label = "sell".Localize("Button") + "(" + (int)option["price"]! + ")";
            return SelectRelicOption(item, openMenu, label, () =>
            {
                relicChangeFrame = Time.frameCount;
                return !role.relicList.Contains(data) && !role.WithoutArmedRelicList.Contains(data);
            });
        });
    }

    private void EquippedRelics(ShopUI? shop = null)
    {
        var role = RoleTable.Instance;
        if (role.relicList.Count == 0 || GameObject.Find("Breaks") != null) return;
        // ShopUI.UpdateSellRelic populates a separate row even when the top bar is hidden.
        var backpack = shop != null && shop.TopRelicPrefab != null
            ? shop.TopRelicPrefab.transform.parent.GetComponentsInChildren<RelicItemConfig>()
            : Array.Empty<RelicItemConfig>();
        var topBar = Open<TopBarUI>() is { } bar && ReferenceEquals(bar.roleTable, role) && bar.RelicList != null
            ? bar.RelicList.GetComponentsInChildren<RelicItemConfig>()
            : Array.Empty<RelicItemConfig>();
        foreach (var (item, rarity) in TradeRules.EquippedRelics(role, backpack, topBar))
        {
            if (item.floatingWindow.gameObject.activeSelf) continue;
            var data = item.dataConfig;
            SellRelic(item, role, "relics", rarity, item.ShowFloatingWindow);
            var option = BuildSnapshot.Definition(data);
            option["destination"] = "unequipped";
            option["text"] = "卸到个人备用区，重新装备需在营地操作";
            BindResult("unequip_relic", option, _ =>
                SelectRelicOption(item, item.ShowFloatingWindow, "Take off".Localize("Button"),
                    () => role.WithoutArmedRelicList.Contains(data) && !role.relicList.Contains(data)));
        }
    }

    private void Relics(SafeBoxUI box, JObject state)
    {
        ButtonAt(box.transform, "ExitButton", "close_relics", new JObject { ["text"] = "保留当前装备，关闭个人背包" },
            () => Open<SafeBoxUI>() != box);
        if (GameObject.Find("Breaks")?.GetComponent<BreaksUI>() is not { IsClosing: false }) return;
        bool cards = CardsTab(box.transform);
        PrivateStorage(box, state, cards);
        Transform equipped = box.TopRelicPrefab.transform.parent;
        Transform spare = box.BottomRelicPrefab.transform.parent;
        if (cards)
        {
            ButtonAt(box.transform, "Content/Backpack/Buttons/遗物", "open_relics",
                new JObject { ["text"] = "切换到遗物页" });
            return;
        }
        ButtonAt(box.transform, "Content/Backpack/Buttons/卡牌", "open_private_cards",
            new JObject { ["text"] = "切换到私人仓库卡牌页" });
        var role = RoleTable.Instance;
        RelicOrder(equipped);
        foreach (var item in box.GetComponentsInChildren<SafeBoxItem>())
        {
            if (item.safeBoxUI != box || !item.InBackPack || item.isDrag || item.ItemType != "Relic" || item.dataConfig == null) continue;
            bool remove = item.transform.parent == equipped;
            if (!remove && item.transform.parent != spare) continue;
            if (!(remove ? role.relicList : role.WithoutArmedRelicList).Contains(item.dataConfig)) continue;
            if (!item.floatingWindow.gameObject.activeSelf && int.TryParse(item.Rarity, out int rarity))
                SellRelic(item, role, remove ? "relics" : "unequipped", rarity, () => box.ShowFloatingWindow(item));
            if (!remove && (role.relicList.Count >= RelicSlots || !CanCarryItem(item.dataConfig, card: false))) continue;
            Transform target = remove ? spare : equipped;
            var slot = target.parent.GetComponent<SwapContentIdentity>();
            if (slot == null || slot.Content != target || target == item.lastParent || (slot.CheckType && slot.ItemName != "Relic") ||
                target.Find("Null")?.gameObject.activeInHierarchy != true ||
                target.parent.name != (remove ? "ButtonScroll Area" : "Scroll Area") ||
                item.transform.parent.parent.name != (remove ? "Scroll Area" : "ButtonScroll Area")) continue;
            var data = item.dataConfig;
            var option = BuildSnapshot.Definition(data);
            option["destination"] = remove ? "unequipped" : "relics";
            if (remove && role.relicList.Count == RelicSlots && role.WithoutArmedRelicList.Count != 0)
                option["text"] = "卸下这件后可从备用区另选一件装备";
            Bind(remove ? "unequip_relic" : "equip_relic", option, _ =>
            {
                item.AddToList(slot);
                relicChangeFrame = Time.frameCount;
                return item.transform.parent == target && role.relicList.Contains(data) == !remove &&
                    role.WithoutArmedRelicList.Contains(data) == remove;
            });
        }
    }

    internal bool SettlementVisible => Open<GameExitUI>() != null;
    internal bool SettlementOpen => settlement != null && Open<GameExitUI>() == settlement &&
        !(bool)Closed.GetValue(settlement)!;
    internal void CancelSettlement() => settlement = null;

    internal void CompleteSettlement()
    {
        var exit = settlement!;
        settlement = null;
        // Same handler as the final NextShow click. All scoring and saving is native.
        exit.ReturnAsync();
        Debug.Log("[WitchCompanion] Returned from settlement");
    }

    internal string Execute(JObject command, bool host = false)
    {
        if (PlayerManager.Instance == null || PlayerManager.Instance.isServer != host ||
            (!host && (string?)command["kind"] == "choose_encounter")) return "rejected";
        if (!bindings.TryGetValue(((string)command["kind"]!, (string?)command["instance_id"]), out var perform))
            return "stale";
        bindings.Clear();
        return perform(command);
    }
}
