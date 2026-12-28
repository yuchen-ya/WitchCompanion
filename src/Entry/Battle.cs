using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using Newtonsoft.Json.Linq;
using TMPro;
using UnityEngine;
using Witch.Mod;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class Battle
{
    private static FightUI? Screen => UIManager.Instance == null ? null : UIManager.Instance.GetUI<FightUI>("FightUI");
    private static readonly FieldInfo ArrowAnchor = typeof(FightLine).GetField("combineObject", PrivateInstance)!;
    private static readonly MethodInfo NextSpells = typeof(StatusManager).GetMethod(
        "GetAllDharmasNextCardIds", BindingFlags.Static | BindingFlags.NonPublic)!;
    internal bool Joining => joining != null && joining == FightManager.Instance;
    private FightUI? animatingScreen;
    internal bool NeedsRefresh => refreshRequested ||
        (animatingScreen != null && !animatingScreen.NowAnimation && animatingScreen.animationQueue.Count == 0 && Active) ||
        (waitingForHand && canAct && !ending && !ended && FightManager.Instance?.fightType == FightType.Player &&
            FightPlayer.Instance != null && Screen is { started: true } screen && HandReady(screen));

    // Victory resets fightType before waiting for the last animations. The chest opens after that wait.
    internal bool Active
    {
        get
        {
            if (Joining || FightManager.Instance != null && FightManager.Instance.fightType != FightType.None)
                return true;
            var ui = Screen;
            return ui != null && (ui.chest == null || !ui.chest.activeSelf);
        }
    }

    internal void Capture(JObject state, JObject player, JArray actions)
    {
        refreshRequested = waitingForHand = false;
        animatingScreen = null;
        var manager = FightManager.Instance;
        var screen = Screen;
        var local = FightPlayer.Instance;
        state["round"] = Joining ? 0 : round;
        state["stage"] = Joining ? "joining" : manager == null || manager.fightType == FightType.None
            ? "settlement" : manager.fightType.ToString().ToLowerInvariant();
        player["hand"] = null;
        if (Joining || manager == null)
        {
            state["events"] = History;
            return;
        }

        var enemies = new JArray();
        var allies = new JArray();
        foreach (var unit in VisibleUnits())
        {
            if (unit.fatherObject == local) continue;
            var item = new JObject();
            DescribeUnit(item, unit);
            if (unit.fatherObject is OtherObj actor)
            {
                item["definition_id"] = actor.dataConfig.data["Id"].Replace("*", "");
                item["visible_intents"] = VisibleIntents(unit, actor);
            }
            if (unit.fatherObject is Enemy) enemies.Add(item);
            else allies.Add(item);
        }
        state["enemies"] = enemies;
        state["allies"] = allies;
        if ((string?)state["seat"] == "host") ObserveEnemies(enemies);
        state["events"] = History;
        if (local == null || local.Status is not StatusManager self || self == null) return;

        DescribeUnit(player, self);
        player["power"] = local.CurPowerCount;
        player["max_power"] = local.MaxPowerCount;
        player["ended"] = ended;
        player["action_ready"] = CanPlay(self);
        player["resurrecting"] = self.isResurrecting;
        if (RoleTable.Instance == null || screen == null || !screen.started) return;
        var resources = new JObject();
        foreach (var key in new[] { "popularity", "Soul", "Sin", "DoomPower" })
            if (RoleTable.Instance.SpecialVarMap.TryGetValue(key, out var value)) resources[key] = value;
        player["resources"] = resources;
        bool animating = screen.NowAnimation || screen.animationQueue.Count != 0;
        state["animating"] = animating;
        if (animating) animatingScreen = screen;
        player["hand"] = new JArray(Hand().Select(DescribeCard));
        // DrawEffect adds the card to the hand before enabling its input.
        // Other cards are still playable while this animation runs.
        bool handReady = HandReady(screen);
        player["hand_ready"] = handReady;
        waitingForHand = !handReady;
        player["pending_cards"] = FightUI.WaitCard.Count;
        var skills = Skills(screen).Select(DescribeSkill).ToArray();
        if (skills.Length != 0) player["skills"] = new JArray(skills);
        if (FightUI.InIEn) state["selection"] = FightUI.SelectType;
        AddActions(screen, state, actions);
    }

    private static IEnumerable<StatusManager> VisibleUnits() =>
        FightManager.Instance.statuses.Values.Where(unit => unit != null && unit.fatherObject != null
            && unit.gameObject.activeInHierarchy);

    private static void DescribeUnit(JObject item, StatusManager unit)
    {
        item["instance_id"] = unit.InstanceId;
        item["name"] = unit.Name;
        item["relation"] = unit.fatherObject is FightPlayer ? "self" : unit.fatherObject is Enemy ? "enemy" : "ally";
        item["kind"] = unit.fatherObject is Enemy ? "enemy" : unit.fatherObject is Partner ? "partner" : "player";
        item["hp"] = unit.CurHp;
        item["max_hp"] = unit.MaxHp;
        item["shield"] = unit.Defend;
        item["status"] = unit.state.ToString();
        item["selectable"] = Selectable(unit);
        var buffs = unit.GetBuffs();
        item["statuses"] = buffs == null ? null : new JArray(buffs.OfType<BuffItem>()
            .Where(buff => buff != null && buff.isActiveAndEnabled && !buff.HasClear)
            .Select(DescribeBuff));
    }

    private static JObject DescribeBuff(BuffItem buff)
    {
        var config = buff.buffConfig;
        var item = new JObject
        {
            ["definition_id"] = config.BuffId.Replace("*", ""),
            ["name"] = config.BuffName,
            ["type"] = config.Type,
            ["stacks"] = config.Level,
            // Refreshing the native tooltip runs InitScript. Its cached text can outlive a hover.
            ["effect"] = buff.keywordDisplay is { isHover: true } tooltip ? tooltip.text : null
        };
        // Match the positive values shown by BuffItem.UpdateTooltip.
        if (config.UpperBound > 0) item["upper_bound"] = config.UpperBound;
        if (config.ReducePerTurn > 0) item["reduce_per_turn"] = config.ReducePerTurn;
        if (config.ReducePerUse > 0) item["reduce_per_use"] = config.ReducePerUse;
        if (config.ReducePerAttacked > 0) item["reduce_per_attacked"] = config.ReducePerAttacked;
        var data = config.dataConfig;
        // The four component icons and the fifth icon's preview share this public chain.
        if (config.BuffId == "buff_AllDharmas" && data.Vars.TryGetValue("SpellChain", out var chain))
        {
            item["spell_chain"] = chain;
            var next = (IEnumerable<string>)NextSpells.Invoke(null, new object[] { chain })!;
            item["next_spells"] = new JArray(next.Select(id => new JObject { ["definition_id"] = id }));
        }
        // Read the native ritual tooltip's progress without running InitScript.
        if (config.BuffId.StartsWith("buff_ritual", StringComparison.Ordinal) &&
            data.data.Localize("Description").Contains("{ThisCount}") &&
            data.Vars.TryGetValue("ThisCount", out var raw) && int.TryParse(raw, out int count))
            item["overmagic"] = count;
        return item;
    }

    private static JArray VisibleIntents(StatusManager unit, OtherObj actor)
    {
        var result = new JArray();
        for (int i = 0; i < unit.actionText.Length; ++i)
        {
            var text = unit.actionText[i];
            if (text == null || !text.isActiveAndEnabled || string.IsNullOrEmpty(text.text)) continue;
            var item = new JObject { ["name"] = text.title, ["effect"] = text.text };
            if (i < actor.ActionCards.Count && actor.ActionCards[i]?.dataConfig is { } intent)
                item["definition_id"] = intent.data["Id"].Replace("*", "");
            // Only the displayed arrow is evidence of a target. The script may hold additional targets.
            var arrow = text.transform.Find("LineUI")?.GetComponent<FightLine>();
            if (arrow != null && arrow.isActiveAndEnabled && arrow.show && ArrowAnchor.GetValue(arrow) is Transform anchor)
                item["target_id"] = VisibleUnits().FirstOrDefault(s => s.selfUI != null && s.selfUI.transform == anchor)?.InstanceId;
            result.Add(item);
        }
        return result;
    }

    private static IEnumerable<CardItem> Hand() => FightUI.cardItemList
        .Where(c => c != null && c.dataConfig != null && ReferenceEquals(c.status, FightPlayer.Instance.Status));

    private static bool HandReady(FightUI screen) => screen.createCardQueue.Count == 0 && Hand().All(c => c.isActiveAndEnabled);

    private static IEnumerable<SkillItem> Skills(FightUI screen) => screen.GetComponentsInChildren<SkillItem>()
        .Where(s => s.isActiveAndEnabled && s.status == FightPlayer.Instance.Status && s.dataConfig != null);

    // A transformation can give several hand objects the same DataConfig. Only the live UI object
    // pinpoints the requested copy. Never expose UI creation order for the deck selection dialog.
    private static string HandId(CardItem card) => $"{card.dataConfig.InstanceID}/{card.GetInstanceID()}";

    private static int Number(IDictionary<string, string> values, string key) =>
        values.TryGetValue(key, out var value) ? int.Parse(value) : 0;

    // The native payment gate uses the uncapped base cost. The actual debit caps the base at four.
    private static (int required, int debit, bool baseZero)? Cost(CardItem card)
    {
        if (!CardPlayCost.TryReadBase(card.data, out int cost)) return null;
        float multiplier = FightPlayer.Instance.Status.dynamicVariables.TryGetValue("CardCost", out float factor) ? factor : 1f;
        int scaled = (int)(cost * multiplier);
        int extra = Number(card.Vars, "TotalExCost") + Number(card.Vars, "ExCost") + Number(card.Vars, "OnceExCost");
        return (Math.Max(0, scaled + extra), Math.Max(0, Math.Min(4, scaled) + extra), cost == 0);
    }

    private static JObject DescribeCard(CardItem card)
    {
        var item = BuildSnapshot.Definition(card.dataConfig);
        if (card is not DisplayCard)
        {
            item["card_id"] = card.dataConfig.InstanceID;
            item["instance_id"] = HandId(card);
        }
        var cost = Cost(card);
        item["rarity"] = int.Parse(card.data["Rarity"]);
        item["cost"] = cost?.debit;
        item["required_power"] = cost?.required;
        item["name"] = card.transform.Find("Front/字体/nameTxt")?.GetComponent<TMP_Text>()?.text;
        item["effect"] = card.transform.Find("Front/字体/msgTxt")?.GetComponent<TMP_Text>()?.text;
        item["tags"] = new JArray(card.Tags.OrderBy(tag => tag));
        if (RoleTable.Instance.enchasedDict.TryGetValue(card.dataConfig.InstanceID, out var seal))
            item["seal"] = BuildSnapshot.Definition(seal);
        return item;
    }

    private static int? PopularityCost(SkillItem skill)
    {
        if (!skill.Vars.TryGetValue("IdolPopularityBaseCost", out var initial)
            || !skill.Vars.TryGetValue("IdolPopularityCostStep", out var step)) return null;
        return int.Parse(initial) + int.Parse(step) * Number(skill.Vars, "IdolPopularitySpendCount");
    }

    private static JObject DescribeSkill(SkillItem skill)
    {
        var text = skill.GetComponent<KeywordDisplay>();
        string id = skill.data["Id"];
        return new JObject
        {
            ["instance_id"] = skill.dataConfig.InstanceID,
            ["definition_id"] = id.Replace("*", ""),
            ["name"] = text?.title,
            ["effect"] = text?.text,
            ["cooldown"] = RoleTable.Instance.SkillTime.TryGetValue(id, out int cd) ? cd : null,
            ["popularity_cost"] = PopularityCost(skill)
        };
    }
}
