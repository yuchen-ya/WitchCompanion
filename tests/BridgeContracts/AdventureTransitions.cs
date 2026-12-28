using Newtonsoft.Json.Linq;
using WitchCompanion;

internal static class AdventureTransitionContracts
{
    internal static void Run()
    {
        var transitions = new AdventureTransitions();
        var state = new JObject();
        transitions.SubmitEvent();
        Check(transitions.CanPrepare(state, readyMark: false) && state.Value<bool>("waiting_for_team"),
            "Personal event wait blocked deck preparation");
        transitions.TryChange(fromRewards: false);
        Check(!transitions.CanPrepare(new JObject(), readyMark: true),
            "Offered a new deck after the team started changing maps");
        transitions.Clear();
        Check(transitions.CanPrepare(new JObject(), readyMark: false), "Curtain left preparation locked");
        transitions.TryChange(fromRewards: true);
        state = new JObject();
        Check(!transitions.CanPrepare(state, readyMark: false) && state.Value<bool>("waiting_for_team"),
            "Offered a deck between closing rewards and receiving the ready mark");

        state = new JObject { ["phase"] = "adventure" };
        Check(AdventureTransitions.CanvasReady(state, curtainVisible: false, blocksRaycasts: false, modalOpen: true) &&
            state.Value<string>("phase") == "modal" && !state.Value<bool>("animating"),
            "A full-slot relic purchase on Upper Canvas was mistaken for a map transition");
        state = new JObject();
        Check(!AdventureTransitions.CanvasReady(state, curtainVisible: true, blocksRaycasts: false, modalOpen: true) &&
            state.Value<bool>("animating"), "A dialog bypassed a visible curtain");
        state = new JObject();
        Check(!AdventureTransitions.CanvasReady(state, curtainVisible: false, blocksRaycasts: false, modalOpen: false) &&
            state.Value<bool>("animating"), "Exposed the underlying window before the curtain released the canvas");

        var popupQueue = new Queue<string>(["1", "2"]);
        var queues = new Dictionary<string, Queue<string>> { ["ItemShowUI"] = popupQueue };
        state = new JObject();
        Check(AdventureTransitions.WaitingForItem(state, queues) && state.Value<bool>("animating") &&
            state.Value<string>("phase") == "item", "Exposed finish_rewards before the first queued item");
        popupQueue.Dequeue();
        Check(AdventureTransitions.WaitingForItem(new JObject(), queues), "Missed a chained item");
        popupQueue.Dequeue();
        Check(!AdventureTransitions.WaitingForItem(new JObject(), queues), "Blocked an empty item queue");

        state = new JObject();
        Check(!AdventureTransitions.DialogueReady(state, typing: true, now: 1, ignoreUntil: 0) &&
            state.Value<bool>("animating"), "Offered a dialogue prefix");
        Check(!AdventureTransitions.DialogueReady(new JObject(), typing: false, now: 1, ignoreUntil: 1.25f) &&
            AdventureTransitions.DialogueReady(new JObject(), typing: false, now: 1.25f, ignoreUntil: 1.25f),
            "Did not follow the native dialogue trigger lock");

        Check(AdventureTransitions.ExpectedGain(85, 100, 200) == 85 &&
            AdventureTransitions.ExpectedGain(85, 110, 200) == 93 &&
            AdventureTransitions.ExpectedGain(85, 100, int.MaxValue - 3) == 2,
            "Money estimate did not follow the native multiplier, rounding and cap");
        Check(AdventureTransitions.ExpectedBattleGain(98, null, 110, 200) == 98 &&
            AdventureTransitions.ExpectedBattleGain(98, null, 110, int.MaxValue - 3) == 2 &&
            AdventureTransitions.ExpectedBattleGain(98, 85, 110, 200) == 93,
            "Battle rewards must credit the displayed row once on new panels and the adjusted base on older panels");
        SaleQuotes();
        ClosedShopDoesNotObserveRewards();
        Console.WriteLine("Adventure transitions, queued items, dialogue and money estimates passed");
    }

    private static void SaleQuotes()
    {
        var role = new RoleTable { Money = 366 };
        var offer = new JObject();
        TradeRules.QuoteRelic(offer, role, rarity: 1, safeBox: false);
        Check((int)offer["price"]! == 70 && (int)offer["expected_gain"]! == 70,
            "Top bar relic sale would search for the Lucky-adjusted label instead of the native 70");
        TradeRules.QuoteRelic(offer, role, rarity: 1, safeBox: true);
        Check((int)offer["price"]! == 75 && (int)offer["expected_gain"]! == 70,
            "Camp bag quote no longer matches its separate menu");

        var card = new DataConfig("sale");
        TradeRules.QuoteCard(offer, role, card);
        Check((int)offer["price"]! == 27 && (int)offer["expected_gain"]! == 27,
            "Card sales must follow the game's base price and proceeds");
        card.data["Type"] = "攻击";
        Check(TradeRules.CanRemoveCard(card, slotMode: false, selling: true) &&
            !TradeRules.CanRemoveCard(card, slotMode: false, selling: false),
            "A missing runtime tag is safe for the native sale check but not for decomposition");
        role.Money = int.MaxValue - 4;
        TradeRules.QuoteCard(offer, role, card);
        Check((int)offer["price"]! == 3 && (int)offer["expected_gain"]! == 3,
            "Card sale price ignored the remaining balance cap");
        card.data["Tag"] = "Eternal";
        Check(!TradeRules.CanRemoveCard(card, slotMode: false, selling: true), "Offered a protected card");
    }

    private static void ClosedShopDoesNotObserveRewards()
    {
        var role = new RoleTable();
        var closed = new Witch.UI.Window.ShopUI();
        var live = new Witch.UI.Window.ShopUI();
        role.PropertyChanged += closed.OnRoleTableChanged; // ShopUI.Awake
        role.PropertyChanged += closed.OnRoleTableChanged; // DestinyTreeUI.Start
        role.PropertyChanged += live.OnRoleTableChanged;
        TradeRules.DetachClosingShop(role, closed);
        role.PropertyChanged -= closed.OnRoleTableChanged; // native OnDestroy
        role.NotifyMoney();
        Check(closed.Updates == 0 && live.Updates == 1,
            "A reward notified a destroyed shop or failed to notify a live listener");
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
