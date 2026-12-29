using System;
using System.Linq;
using System.Reflection;
using Data.Save;
using ButtonManager = Michsky.MUIP.ButtonManager;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class Battle
{
    private const BindingFlags PrivateInstance = BindingFlags.Instance | BindingFlags.NonPublic;
    private static readonly FieldInfo CardTarget = typeof(AttackCardItem).GetField("hitEnemy", PrivateInstance)!;
    private static readonly FieldInfo SkillTarget = typeof(SkillItem).GetField("hitEnemy", PrivateInstance)!;
    private static readonly MethodInfo RefreshConfirm = typeof(FightUI).GetMethod("RefreshSelectConfirmButton", PrivateInstance)!;
    private static readonly FieldInfo SelectionConfirmed = typeof(FightUI).GetField("selectConfirmed", PrivateInstance)!;
    private static readonly FieldInfo DeckBusy = typeof(ScriptExecutor).GetField(
        "deckUiSelectBusy", BindingFlags.Static | BindingFlags.NonPublic)!;

    private static bool Selectable(StatusManager unit) => unit.isActiveAndEnabled &&
        (unit.fatherObject is FightPlayer or OtherPlayer || unit.fatherObject is OtherObj && unit.CurHp > 0);

    private static bool Allows(AttackCardItem card, StatusManager unit) =>
        (card.status != unit || card.Vars.TryGetValue("CanSelf", out var self) && self != "False")
        && (unit.fatherObject is not Enemy || !card.Vars.TryGetValue("CanEnemy", out var enemy) || enemy != "False");

    private static bool Blocked()
    {
        var ui = UIManager.Instance;
        return EventSystem.current == null || !EventSystem.current.enabled
            || ui.GetAllUI().Any(item => item != null && item.gameObject.activeInHierarchy
                && item is SettingUI or ConsoleUI or OutDeckUI or GameExitUI or CurtainTurnUI)
            || ui.WindowObj != null && ui.WindowObj.activeInHierarchy
            || ui.InputObj != null && ui.InputObj.activeInHierarchy;
    }

    private static DisplayCard[] DeckCards(DeckUI deck) => deck.transform
        .Find("Window Manager/Windows/新牌堆/Content/List View Custom/Scroll Area/List")
        .GetComponentsInChildren<DisplayCard>()
        .Where(card => card.dataConfig != null &&
            card.transform.parent.GetComponent<ButtonManager>() is { isActiveAndEnabled: true, isInteractable: true })
        .OrderBy(card => card.dataConfig.InstanceID, StringComparer.Ordinal).ToArray();

    internal JObject? Piles()
    {
        var screen = Screen;
        if (Joining || screen == null || !screen.started || !screen.isActiveAndEnabled || Blocked() ||
            FightPlayer.Instance == null || FightManager.Instance == null ||
            FightManager.Instance.fightType is FightType.None or FightType.Win or FightType.Loss or FightType.Escape ||
            deckSelection != null || UIManager.Instance.GetUI<DeckUI>("DeckUI") != null) return null;

        static bool Clickable(Transform pile) =>
            pile.GetComponent<ButtonManager>() is { isActiveAndEnabled: true, isInteractable: true } &&
            UIUtil.CheckClickable(pile);

        // Opening DeckUI would run InitScript on every DisplayCard and emit SelectCardEnd on close.
        static JObject Card(DataConfig card)
        {
            var item = BuildSnapshot.Definition(card);
            item["name"] = card.data.Localize(card.FaceKey("Name"));
            item["rarity"] = int.Parse(card.data["Rarity"]);
            if (RoleTable.Instance.enchasedDict.TryGetValue(card.InstanceID, out var seal))
                item["seal"] = BuildSnapshot.Definition(seal);
            return item;
        }

        var result = new JObject();
        var cards = FightCardManager.Instance;
        if (Clickable(screen.transform.Find("Left/Card")))
        {
            // DrawCard takes the last card in cardList. Never return that list's order.
            result["draw"] = new JArray(cards.cardList.OrderBy(c => c.InstanceID, StringComparer.Ordinal).Select(Card));
            result["draw_order"] = "hidden";
        }
        if (Clickable(screen.UsedCardList))
        {
            result["used"] = new JArray(cards.usedCardList.Select(Card));
            result["used_order"] = "display";
        }
        return result.HasValues ? result : null;
    }

    private static bool CanSelectHandCard(CardItem card) => card.isActiveAndEnabled && !card.hasUse &&
        (!(FightUI.SelectType is "Burn" or "Throw") || !card.Tags.Contains("Froze"));

    private static ButtonManager? DeckExit(DeckUI deck)
    {
        var button = deck.transform.Find("ExitButton")?.GetComponent<ButtonManager>();
        return button is { isActiveAndEnabled: true, isInteractable: true } && UIUtil.CheckClickable(button.transform)
            ? button : null;
    }

    private static JObject DeselectOffer(string type, string id, CardItem card) => new()
    {
        ["kind"] = "deselect_card", ["selection_type"] = type, ["instance_id"] = id,
        ["card_id"] = card.dataConfig.InstanceID
    };

    // Each equipped protocol listens to the same failed attempt. The native
    // counter belongs to its instance and is reset by StartRound.
    private static (DataConfig relic, int count)[] Protocols()
    {
        var protocols = RoleTable.Instance.relicList
            .Where(r => r.data["Id"].Replace("*", "") == "relic_35")
            .Select(r => (relic: r, count: r.Vars.TryGetValue("ThisCount", out var raw) ? int.Parse(raw) : -1))
            .ToArray();
        return protocols.Any(p => p.count < 0) ? Array.Empty<(DataConfig, int)>() : protocols;
    }

    private bool CanPlay(IStatusManager status) =>
        canAct && !ended && !ending && CardItem.canUse &&
        status is StatusManager { state: IStatusManager.State.Default, CurHp: > 0, MaxHp: > 0, isResurrecting: false };

    private void AddActions(FightUI screen, JObject state, JArray actions)
    {
        if (!screen.isActiveAndEnabled || Blocked() ||
            FightManager.Instance.fightType is FightType.None or FightType.Win or FightType.Loss or FightType.Escape) return;
        var deck = UIManager.Instance.GetUI<DeckUI>("DeckUI");
        // Close removes the window from UIManager before the fade finishes. SelectCardEnd runs in OnDisable.
        if (deckSelection != null && deck != deckSelection) return;
        if (deck != null && deck.isActiveAndEnabled)
        {
            // A normal pile viewer has no selection contract.
            if (deck != deckSelection) return;
            state["selection"] = "Deck";
            // In the creation frame Unity has not yet laid out the exit button.
            // Publishing a mandatory choice now would invalidate it on the next frame.
            if (Time.frameCount == DeckOpenedFrame)
            {
                refreshRequested = true;
                return;
            }
            var cards = DeckCards(deck);
            var groups = cards.GroupBy(card => card.dataConfig.InstanceID).ToArray();
            var selected = deckPicks!.Select(card => card.InstanceID).ToArray();
            int count = deckCount - selected.Length;
            // A matching card and seal can produce two buttons for the same physical card.
            state["selection_cards"] = new JArray(groups.Select(group => DescribeCard(group.First())));
            var ids = groups.Select(group => group.Key).Except(selected).ToArray();
            bool earlyFinish = DeckExit(deck) != null;
            if (count > 0 && (earlyFinish || count <= ids.Length) && selected.Distinct().Count() == selected.Length)
                actions.Add(new JObject
                {
                    ["kind"] = "choose_cards", ["selection_type"] = "Deck",
                    ["selected_ids"] = new JArray(selected),
                    ["min"] = earlyFinish ? 0 : count, ["max"] = Math.Min(count, ids.Length),
                    ["early_finish"] = earlyFinish, ["instance_ids"] = new JArray(ids)
                });
            foreach (var card in cards.Where(card => card.isSelect))
                actions.Add(DeselectOffer("Deck", HandId(card), card));
            return;
        }
        if (FightManager.Instance.fightType != FightType.Player) return;
        if (deckRequest.Pending)
        {
            bool busy = (bool)DeckBusy.GetValue(null)!;
            if (deckRequest.Waiting(Time.frameCount, busy))
            {
                // Recheck on the first Update. A delayed dialog wakes us via CreateDeckMenuForSelect.
                refreshRequested = !busy;
                return;
            }
        }
        if (FightUI.InIEn)
        {
            // A manual confirmation also closes this choice while the cards finish animating.
            if (!(bool)SelectionConfirmed.GetValue(screen)! && screen.ConfirmButton != null &&
                FightUI.SelectType is "Retain" or "Throw" or "Burn" or "CardToAction")
            {
                // Native clicks reduce SpecialCount as each card moves. A human may have
                // picked some or all of the cards before handing the seat back.
                var selected = FightUI.SelectedCard;
                if (selected.Any(c => c == null || !c.isActiveAndEnabled)) return;
                var options = Hand().Where(c => !selected.Contains(c) && c.selectContainer != null && CanSelectHandCard(c));
                var ids = new JArray(options.Select(HandId));
                int remaining = Math.Max(0, FightUI.SpecialCount);
                int min = FightUI.CanBeforeEnd || selected.Count == FightUI.cardItemList.Count ? 0 : remaining;
                int max = Math.Min(ids.Count, remaining);
                if (max >= min)
                    actions.Add(new JObject
                    {
                        ["kind"] = "choose_cards", ["selection_type"] = FightUI.SelectType,
                        ["selected_ids"] = new JArray(selected.Select(HandId)),
                        ["min"] = min, ["max"] = max, ["early_finish"] = FightUI.CanBeforeEnd,
                        ["instance_ids"] = ids
                    });
                foreach (var card in Hand().Where(card => selected.Contains(card) && CanSelectHandCard(card)))
                    actions.Add(DeselectOffer(FightUI.SelectType, HandId(card), card));
            }
            return;
        }

        var local = FightPlayer.Instance;
        if (!CanPlay(local.Status) ||
            screen.turnButton == null || !screen.turnButton.isActiveAndEnabled || !screen.turnButton.isInteractable ||
            screen.createCardQueue.Count > 0 || Hand().Any(c => c.draging || c is AttackCardItem { isLine: true })) return;

        var targets = VisibleUnits().Where(Selectable).ToArray();
        var protocols = Protocols();
        bool chaos = state["player"]!["statuses"] is JArray buffs &&
            buffs.Any(buff => (string?)buff["definition_id"] == "buff_chaos");
        foreach (var card in Hand().OfType<CommonCardItem>())
        {
            if (!card.isActiveAndEnabled || card.hasUse || card.hasDone || card.Tags.Contains("Unusable") ||
                card.Vars.TryGetValue("Usable", out string usable) && usable == "0" ||
                Cost(card) is not { } cost) continue;
            bool insufficient = cost.required > local.CurPowerCount;
            if (insufficient && protocols.Length == 0) continue;
            var action = new JObject
            {
                ["kind"] = insufficient ? "overclock" : "play_card", ["instance_id"] = HandId(card),
                ["definition_id"] = card.data["Id"].Replace("*", ""),
                ["face"] = card.Vars.TryGetValue("Face", out var face) ? face : "",
                ["cost"] = cost.debit, ["required_power"] = cost.required
            };
            if (chaos && !insufficient && cost.baseZero) action["base_zero"] = true;
            // ICard exposes the Joker seal on the disguised hand card.
            if (RoleTable.Instance.enchasedDict.TryGetValue(card.dataConfig.InstanceID, out var seal) &&
                seal.data["Id"].Replace("*", "") == "enchtag_16")
                action["seal"] = new JObject { ["definition_id"] = "enchtag_16", ["name"] = seal.data.Localize("Name") };
            if (insufficient)
            {
                action["source"] = "relic_35";
                action["power_gain"] = protocols.Length;
                action["base_hp_cost"] = protocols.Sum(p => (p.count + 1) * (p.count + 1));
                if (protocols.Length == 1) action["overclock_count"] = protocols[0].count;
                else action["overclock_counts"] = new JArray(protocols.Select(p => p.count));
            }
            if (card is AttackCardItem attack)
            {
                var ids = new JArray(targets.Where(t => Allows(attack, t)).Select(t => t.InstanceId));
                if (ids.Count == 0) continue;
                action["targets"] = ids;
            }
            actions.Add(action);
        }

        foreach (var skill in Skills(screen))
        {
            string id = skill.data["Id"];
            if (!RoleTable.Instance.SkillTime.TryGetValue(id, out int cooldown) || cooldown > 0 ||
                !skill.Vars.TryGetValue("BaseScript", out var script) || Time.time - skill.lasttime < 0.1f) continue;
            // SkillItem gates cooldown and popularity. These additional gates are inside the native skill scripts.
            if (!SkillRequirementsMet(id, local, screen)) continue;
            int? power = id == "careercard_27" ? local.CurPowerCount :
                int.TryParse(skill.data["Expend"], out int expend) ? expend : null;
            if (power > local.CurPowerCount) continue;
            var action = new JObject
            {
                ["kind"] = "use_skill", ["instance_id"] = skill.dataConfig.InstanceID,
                ["definition_id"] = id.Replace("*", ""), ["cost"] = power
            };
            if (PopularityCost(skill) is { } cost)
            {
                if (Number(RoleTable.Instance.SpecialVarMap, "popularity") < cost) continue;
                action["popularity_cost"] = cost;
            }
            if (script != "CommonCardItem")
            {
                var ids = new JArray(targets.Where(t => id switch
                {
                    "careercard_28" => t.fatherObject is FightPlayer or OtherPlayer && t.state != IStatusManager.State.Dead,
                    "careercard_31" => t.state != IStatusManager.State.Dead,
                    _ => true
                }).Select(t => t.InstanceId));
                if (ids.Count == 0) continue;
                action["targets"] = ids;
            }
            actions.Add(action);
        }
        actions.Add(new JObject { ["kind"] = "end_turn" });
    }

    private static bool SkillRequirementsMet(string id, FightPlayer local, FightUI screen)
    {
        if (id is "careercard_1" or "careercard_9" or "careercard_29" && FightCardManager.Instance.cardList.Count == 0)
            return false;
        return id switch
        {
            "careercard_1" or "careercard_30" => FightUI.cardItemList.Count < screen.CardTopCount,
            "careercard_20" => local.Status.GetBuff("buff_flow") != null,
            "careercard_21" => FightUI.cardItemList.Count > 0,
            "careercard_27" => local.CurPowerCount > 0 && Number(RoleTable.Instance.SpecialVarMap, "Sin") > 0,
            _ => true
        };
    }

    // DecisionWindow has already matched a fresh offer on this same Unity thread.
    internal string Execute(JObject command)
    {
        string? kind = (string?)command["kind"];
        if (kind == "consent_restart") return ConsentRestart();
        var ui = Screen;
        if (ui == null || FightManager.Instance == null) return "stale";
        string? id = (string?)command["instance_id"];
        if (deckSelection != null && deckSelection.isActiveAndEnabled)
        {
            if (kind == "choose_cards") return ChooseDeck(deckSelection, (JArray)command["instance_ids"]!);
            if (kind == "deselect_card") return DeselectDeck(deckSelection, id);
        }
        if (FightManager.Instance.fightType != FightType.Player)
            return "stale";
        string? targetId = (string?)command["target_id"];
        StatusManager? target = null;
        if (targetId != null && (!FightManager.Instance.statuses.TryGetValue(targetId, out target) ||
            target == null || !Selectable(target))) return "stale";

        switch (kind)
        {
            case "overclock":
            case "play_card":
                var card = Hand().OfType<CommonCardItem>().FirstOrDefault(c => HandId(c) == id);
                bool overclock = kind == "overclock";
                if (card == null || Cost(card) is not { } cost ||
                    overclock != (cost.required > FightPlayer.Instance.CurPowerCount)) return "stale";
                int before = events.Count;
                var attack = card as AttackCardItem;
                if (attack != null)
                {
                    if (target == null || !Allows(attack, target)) return "stale";
                    // Both paths are needed. TrueUse reads hitEnemy again after the native acceptance event.
                    CardTarget.SetValue(attack, target);
                    attack.scriptExecutor.Target = target;
                    attack.scriptExecutor.Object.Clear();
                    attack.scriptExecutor.Object.Add(target);
                }
                if (!overclock) requestedPlay = (card, (string)command["request_id"]!);
                try { card.TrueUse(); }
                finally
                {
                    requestedPlay = null;
                    if (attack != null)
                    {
                        CardTarget.SetValue(attack, null);
                        attack.scriptExecutor.Target = null;
                    }
                }
                string expected = overclock ? "overclock" : "submitted";
                return events.Skip(before).Any(e => (string?)e["event"] == expected &&
                    (string?)e["instance_id"] == id && (overclock || (string?)e["request_id"] == (string?)command["request_id"]))
                    ? "submitted" : "unconfirmed";

            case "use_skill":
                var skill = Skills(ui).FirstOrDefault(s => s.dataConfig.InstanceID == id);
                if (skill == null || skill.Vars["BaseScript"] != "CommonCardItem" && target == null) return "stale";
                int skillBefore = events.Count;
                SkillTarget.SetValue(skill, target);
                requestedSkill = (skill, (string)command["request_id"]!);
                try { skill.TrueUse(); }
                finally
                {
                    requestedSkill = null;
                    SkillTarget.SetValue(skill, null);
                    skill.scriptExecutor.Target = null;
                }
                return events.Skip(skillBefore).Any(e => (string?)e["event"] == "submitted" &&
                    (string?)e["instance_id"] == id && (string?)e["request_id"] == (string?)command["request_id"])
                    ? "submitted" : "unconfirmed";

            case "choose_cards":
                return Confirm(ui, (JArray)command["instance_ids"]!);

            case "deselect_card":
                return DeselectHand(ui, id);

            case "end_turn":
                ui.turnButton.onClick.Invoke();
                return ending || ended ? "submitted" : "unconfirmed";

            default:
                return "rejected";
        }
    }

    private string ChooseDeck(DeckUI deck, JArray chosen)
    {
        var picks = deckPicks!;
        int expected = picks.Count;
        int total = expected + chosen.Count;
        bool earlyFinish = total < deckCount;
        var options = DeckCards(deck).Where(card => !card.isSelect).ToArray();
        var cards = chosen.Select(id => options.FirstOrDefault(c => c.dataConfig.InstanceID == (string?)id)).ToArray();
        if (cards.Any(card => card == null) || total > deckCount || earlyFinish && DeckExit(deck) == null) return "stale";
        var expectedCards = picks.Select(card => card.InstanceID).Concat(chosen.Values<string>()).ToArray();
        foreach (var card in cards)
        {
            if (UIManager.Instance.GetUI<DeckUI>("DeckUI") != deck || card == null || card.isSelect ||
                card.transform.parent.GetComponent<ButtonManager>() is not
                    { isActiveAndEnabled: true, isInteractable: true } button) return "unconfirmed";
            button.onClick.Invoke();
            expected++;
            if (picks.Count != expected) return "unconfirmed";
        }
        if (!picks.Select(card => card.InstanceID).SequenceEqual(expectedCards)) return "unconfirmed";
        if (earlyFinish)
        {
            if (UIManager.Instance.GetUI<DeckUI>("DeckUI") != deck || DeckExit(deck) is not { } button)
                return "unconfirmed";
            button.onClick.Invoke();
        }
        return UIManager.Instance.GetUI<DeckUI>("DeckUI") != deck ? "submitted" : "unconfirmed";
    }

    private string DeselectDeck(DeckUI deck, string? id)
    {
        var card = DeckCards(deck).FirstOrDefault(card => card.isSelect && HandId(card) == id);
        if (card == null) return "stale";
        var picks = deckPicks!;
        int before = picks.Count;
        card.transform.parent.GetComponent<ButtonManager>().onClick.Invoke();
        return !card.isSelect && picks.Count == before - 1 ? "submitted" : "unconfirmed";
    }

    private static string DeselectHand(FightUI ui, string? id)
    {
        if (!FightUI.InIEn || (bool)SelectionConfirmed.GetValue(ui)!) return "stale";
        var card = Hand().FirstOrDefault(card => FightUI.SelectedCard.Contains(card) && CanSelectHandCard(card) && HandId(card) == id);
        if (card == null) return "stale";
        card.OnRightClick(new PointerEventData(EventSystem.current) { button = PointerEventData.InputButton.Left });
        return FightUI.SelectedCard.Contains(card) ? "unconfirmed" : "submitted";
    }

    private static string Confirm(FightUI ui, JArray chosen)
    {
        var cards = chosen.Select(id => Hand().FirstOrDefault(c => HandId(c) == (string?)id)).ToArray();
        if (cards.Any(c => c == null) || !FightUI.InIEn || (bool)SelectionConfirmed.GetValue(ui)!) return "stale";
        var expected = FightUI.SelectedCard.Concat(cards).ToArray();
        var click = new PointerEventData(EventSystem.current) { button = PointerEventData.InputButton.Left };
        foreach (var card in cards) card!.OnRightClick(click);
        if (!FightUI.SelectedCard.SequenceEqual(expected)) return "unconfirmed";
        // Normally refreshed on the next coroutine tick. Use the same native gate before clicking once.
        RefreshConfirm.Invoke(ui, null);
        var button = ui.ConfirmButton.GetComponent<ButtonManager>();
        if (!button.isActiveAndEnabled || !button.isInteractable) return "unconfirmed";
        button.onClick.Invoke();
        return (bool)SelectionConfirmed.GetValue(ui)! ? "submitted" : "unconfirmed";
    }
}
