using System;
using System.Collections.Generic;
using System.Linq;
using Data.Save;
using Fight.ActionCommand;
using MemoryPack;
using Newtonsoft.Json.Linq;
using UnityEngine;
using Witch.Mod;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class Battle
{
    private JArray events = new();
    internal JArray? Previous { get; set; }
    internal JArray History => new JArray(events);
    internal int Generation { get; private set; }
    internal string? Result { get; private set; }
    internal bool FinalEncounter { get; private set; }
    internal int HealthInterruption { get; private set; }
    private FightManager? joining;
    private int round;
    private double started;
    private bool ended;
    private bool ending;
    private bool canAct;
    private bool refreshRequested;
    private bool waitingForHand;
    private CardItem? played;
    private (CardItem Card, string RequestId)? requestedPlay;
    private (SkillItem Skill, string RequestId)? requestedSkill;
    private ((DataConfig relic, int count)[] protocols, int power, int hp)? attempt;
    private DeckUI? deckSelection;
    private readonly BattleDeckSelection deckRequest = new();
    internal int DeckOpenedFrame { get; private set; }
    private List<IDataConfig>? deckPicks;
    private int deckCount;

    private sealed class Submission
    {
        internal int Seq;
        internal int Power = FightPlayer.Instance.CurPowerCount;
        internal Dictionary<string, (int Hp, int Shield)> Before =
            VisibleUnits().ToDictionary(s => s.InstanceId, s => (s.CurHp, s.Defend));
    }

    private readonly Dictionary<IDataConfig, Submission> pending = new();
    private readonly DamageEvidence damage = new();
    private Dictionary<string, JObject> previousEnemies = new();

    internal void ClearRun()
    {
        joining = null;
        restartVote = null;
        Previous = null;
        Result = null;
        FinalEncounter = false;
        Singleton<EventCenter>.Instance.Clear(this);
        round = 0;
        HealthInterruption = 0;
        events = new JArray();
        pending.Clear();
        damage.Clear();
        previousEnemies.Clear();
        ended = ending = canAct = false;
        refreshRequested = waitingForHand = false;
        animatingScreen = null;
        played = null;
        requestedPlay = null;
        requestedSkill = null;
        attempt = null;
        deckSelection = null;
        deckRequest.Clear();
        deckPicks = null;
    }

    private void BeginBattle()
    {
        if (!ReferenceEquals(restartVote, null)) RecordResult("restarted");
        var last = events;
        ClearRun();
        // A unanimous restart can run Init without a single idle frame.
        Previous = last;
        Generation++;
        started = Time.realtimeSinceStartupAsDouble;
    }

    internal void Install(ModConfig config)
    {
        InstallRestart(config);
        // Escape also triggers the native Win event. Only the resolving fight
        // unit distinguishes an actual victory from the escape sequence.
        config.AddMethodHookAfter(typeof(Fight_Win), "WinLogic", _ => RecordResult("win"));
        config.AddMethodHookAfter(typeof(Fight_Escape), "WinLogic", _ => RecordResult("escaped"));
        config.AddMethodHookBefore(typeof(Fight_Loss), nameof(Fight_Loss.Init), _ =>
        {
            // Scripted fights can route a defeat to Escape without entering the loss screen.
            var fight = FightManager.Instance;
            if (!fight.IsFake && fight.fightType is not (FightType.None or FightType.Win))
                RecordResult("loss");
        });
        config.AddMethodHookBefore(typeof(FightManager), nameof(FightManager.ReadyToInit), context =>
        {
            joining = (FightManager)context.Target;
        });
        // Different event exits can cancel a pending fight. The map RPC is
        // delivered to both clients, while ResetWaitCount runs only on the host.
        config.AddMethodHookBefore(typeof(MapManager), "UserCode_RpcTryChange", _ => joining = null);
        config.AddMethodHookBefore(typeof(FightInit), nameof(FightInit.Init), _ =>
        {
            // Only Init confirms the fight, including a voted restart.
            BeginBattle();
        });
        config.AddMethodHookBefore(typeof(FightManager), "OnDisable", _ => joining = null);
        config.AddMethodHookBefore(typeof(Fight_PlayerTurn), nameof(Fight_PlayerTurn.Init), _ =>
        {
            started = Time.realtimeSinceStartupAsDouble;
            round++;
            deckRequest.Clear();
            ended = ending = canAct = false;
            var local = FightPlayer.Instance;
            if (local == null) return;
            var hub = Singleton<EventCenter>.Instance;
            hub.Clear(this);
            // The player turn also runs for skipped turns. For a playable turn, use the native start signal.
            hub.AddEventListener("StartRound" + local.InstanceId, () => started = Time.realtimeSinceStartupAsDouble, this);
            hub.AddEventListener("StartRoundEnd" + local.InstanceId, () => canAct = refreshRequested = true, this);
            hub.AddEventListener("HpChange" + local.InstanceId, () =>
            {
                if (FightManager.Instance?.fightType == FightType.Player && local != null &&
                    (local.Status.CurHp <= 0 || local.Status.MaxHp <= 0))
                    RecordHealthInterruption("health_critical");
            }, this);
            hub.AddEventListener<ActionData>("Action" + local.InstanceId, Submit, this);
            hub.AddEventListener<ActionData>("ActionAfter" + local.InstanceId, Observe, this);
            hub.AddEventListener<BurnData>("BurnCard" + local.InstanceId, burn =>
            {
                if (burn.Id != local.InstanceId || burn.data == null) return;
                // Pile burns and hand burns share this signal. Only the card's
                // stable identity is known, never its position or a new hand ID.
                var entry = Log("burned");
                entry["card_id"] = burn.data.InstanceID;
                entry["definition_id"] = burn.data.data["Id"].Replace("*", "");
            }, this);
        });
        config.AddMethodHookBefore(typeof(FightUI), nameof(FightUI.onChangeTurnBtn), _ => ending = true);
        // The turn coroutine can open a forced choice well after the button receipt.
        config.AddMethodHookAfter(typeof(FightUI), nameof(FightUI.SelectInit), _ => refreshRequested = true);
        config.AddMethodHookBefore(typeof(StatusManager), nameof(StatusManager.Resurrection), context =>
        {
            var status = (StatusManager)context.Target;
            if (FightManager.Instance?.fightType == FightType.Player && ReferenceEquals(status, FightPlayer.Instance?.Status) &&
                status.state == IStatusManager.State.Dead && !status.isResurrecting)
                RecordHealthInterruption("resurrecting");
        });
        config.AddMethodHookAfter(typeof(DeckUI), nameof(DeckUI.CreateDeckMenuForSelect), context =>
        {
            deckRequest.Clear();
            deckSelection = (DeckUI)context.Target;
            DeckOpenedFrame = Time.frameCount;
            deckCount = (int)context.Arguments[0];
            // The native callback appends in click order. It is not the source pile.
            deckPicks = (List<IDataConfig>)context.Arguments[1];
            refreshRequested = true;
        });
        config.AddMethodHookBefore(typeof(DeckUI), nameof(DeckUI.OnDisable), context =>
        {
            if (deckSelection != (DeckUI)context.Target) return;
            deckSelection = null;
            deckPicks = null;
            refreshRequested = true;
        });
        foreach (var type in new[] { typeof(CommonCardItem), typeof(AttackCardItem) })
        {
            config.AddMethodHookBefore(type, nameof(CommonCardItem.TrueUse), context =>
            {
                played = (CardItem)context.Target;
                var local = FightPlayer.Instance;
                if (local != null && local.Status != null && ReferenceEquals(played.status, local.Status) &&
                    Cost(played) is { } cost && cost.required > local.CurPowerCount && Protocols() is { Length: > 0 } protocols)
                    attempt = (protocols, local.CurPowerCount, local.Status.CurHp);
            });
            config.AddMethodHookAfter(type, nameof(CommonCardItem.TrueUse), _ => FinishAttempt());
        }
        config.AddMethodHookBefore(typeof(SkillItem), nameof(SkillItem.RunScript), context =>
        {
            if ((string)context.Arguments[0] != "UseScript") return;
            var skill = (SkillItem)context.Target;
            var entry = Log("submitted", skill.dataConfig);
            entry["kind"] = "use_skill";
            if (requestedSkill is { } request && ReferenceEquals(request.Skill, skill))
            {
                entry["request_id"] = request.RequestId;
                requestedSkill = null;
            }
            if (skill.scriptExecutor.Target is StatusManager target && target != null)
                entry["targets"] = new JArray(target.InstanceId);
            pending[skill.dataConfig] = new Submission { Seq = events.Count };
        });
        config.AddMethodHookAfter(typeof(SkillItem), nameof(SkillItem.RunScript), context =>
        {
            if ((string)context.Arguments[0] == "UseScript")
                RecordChanges(((SkillItem)context.Target).dataConfig, "UseScript");
        });
        config.AddMethodHookAfter(typeof(FightManager), nameof(FightManager.CmdAnnounceDone), context =>
        {
            if (FightPlayer.Instance != null && (string)context.Arguments[0] == FightPlayer.Instance.InstanceId)
                ended = refreshRequested = true;
        });
        InstallDamageHooks(config);
    }

    private void InstallDamageHooks(ModConfig config)
    {
        config.AddMethodHookBefore(typeof(CustomDamageType), nameof(CustomDamageType.ApplyDamage), context =>
        {
            if (!ObservingDamage()) return;
            var args = context.Arguments;
            var target = (StatusManager)args[0];
            var source = (StatusManager)args[3];
            // The original hit path also turns hits against the first dead player into healing.
            damage.Begin(args, target, source, FightManager.Instance.CanTriggerFirstDeadRevive(target, source));
        });
        config.AddMethodHookAfter(typeof(CustomDamageType), nameof(CustomDamageType.ShowDamage), context =>
        {
            damage.Show(context.Arguments[0], context.Arguments[3], (int)context.Arguments[1]);
        });
        config.AddMethodHookAfter(typeof(CustomDamageType), nameof(CustomDamageType.ApplyDamage), context =>
        {
            var args = context.Arguments;
            int amount = damage.Finish(args);
            if (amount > 0 && ObservingDamage() && PublicDamageUnit((StatusManager)args[0]) is { } target)
                RecordDamage(DamageEvidence.Applied(target, PublicDamageUnit((StatusManager)args[3]),
                    (string?)args[6], (string)args[5], amount));
        });
        config.AddMethodHookAfter(typeof(DamageText), "InternalExecute", context =>
        {
            if (!ObservingDamage()) return;
            // The game skips the sender's copy of this replay. It has no effect definition ID.
            var hit = MemoryPackSerializer.Deserialize<DamageText.DamageTextData>(((DamageText)context.Target).Value);
            // Heal also sends DamageText, with an empty source.
            if (hit.hit <= 0 || string.IsNullOrEmpty(hit.from) || string.IsNullOrEmpty(hit.to) ||
                string.IsNullOrEmpty(hit.damageType)) return;
            var units = FightManager.Instance.statuses;
            if (!units.TryGetValue(hit.to, out var target) || PublicDamageUnit(target) is not { } targetId) return;
            units.TryGetValue(hit.from, out var source);
            RecordDamage(DamageEvidence.Replayed(targetId, PublicDamageUnit(source), hit.damageType, hit.hit));
        });
    }

    private bool ObservingDamage() => Generation > 0 && Result == null && FightManager.Instance != null &&
        FightManager.Instance.fightType is not (FightType.None or FightType.Win or FightType.Loss or FightType.Escape);

    private static string? PublicDamageUnit(StatusManager? unit) =>
        unit != null && unit.fatherObject != null && unit.gameObject.activeInHierarchy ? unit.InstanceId : null;

    private void RecordDamage(JObject hit) => Log((string)hit["event"]!).Merge(hit);

    private void FinishAttempt()
    {
        var card = played;
        var before = attempt;
        played = null;
        attempt = null;
        if (card == null || before is not { } prior) return;
        // TrueUse returns no receipt for a failed payment. Only an increment
        // on the same equipped relic confirms that its native script ran.
        var counts = prior.protocols.Select(p => int.Parse(p.relic.Vars["ThisCount"])).ToArray();
        if (!prior.protocols.Where((p, i) => counts[i] > p.count).Any()) return;
        var entry = Log("overclock", card.dataConfig);
        entry["instance_id"] = HandId(card);
        entry["card_id"] = card.dataConfig.InstanceID;
        entry["relic_id"] = "relic_35";
        if (counts.Length == 1) entry["overclock_count"] = counts[0];
        else entry["overclock_counts"] = new JArray(counts);
        entry["power_delta"] = FightPlayer.Instance.CurPowerCount - prior.power;
        entry["hp_delta"] = FightPlayer.Instance.Status.CurHp - prior.hp;
    }

    private void RecordResult(string result)
    {
        if (Result != null || FightManager.Instance == null) return;
        Result = result;
        // The four encounters for which Fight_Win.ResetStates skips the normal chest.
        FinalEncounter = FightManager.Instance.level is "level_*0" or "level_10046" or "level_10048" or "level_10051";
        var entry = Log("battle_result");
        entry["stage"] = "settlement";
        entry["outcome"] = result;
    }

    private void RecordHealthInterruption(string reason)
    {
        var entry = Log("health_interrupted");
        entry["reason"] = reason;
        HealthInterruption = events.Count;
        refreshRequested = true;
    }

    private JObject Log(string kind, IDataConfig? data = null)
    {
        var entry = new JObject
        {
            ["seq"] = events.Count + 1, ["round"] = round, ["event"] = kind,
            ["stage"] = FightManager.Instance.fightType.ToString().ToLowerInvariant(),
            ["elapsed_ms"] = (long)((Time.realtimeSinceStartupAsDouble - started) * 1000)
        };
        if (data != null)
        {
            entry["instance_id"] = data.InstanceID;
            entry["definition_id"] = data.data["Id"].Replace("*", "");
        }
        events.Add(entry);
        return entry;
    }

    // ActionAfter can precede the replicated hit. Compare consecutive public host snapshots
    // independently of submissions, since several effects can resolve between samples.
    private void ObserveEnemies(JArray enemies)
    {
        var current = new Dictionary<string, JObject>();
        var changes = new JArray();
        foreach (var enemy in enemies)
        {
            string id = (string)enemy["instance_id"]!;
            var sample = new JObject
            {
                ["hp"] = enemy["hp"],
                ["shield"] = enemy["shield"],
                ["statuses"] = enemy["statuses"] is JArray buffs ? new JArray(buffs
                    .OrderBy(b => (string?)b["definition_id"], StringComparer.Ordinal)
                    .ThenBy(b => (int)b["stacks"]!)
                    .Select(b => new JObject
                    {
                        ["definition_id"] = b["definition_id"], ["stacks"] = b["stacks"]
                    })) : null
            };
            current.Add(id, sample);
            if (!previousEnemies.TryGetValue(id, out var before) || JToken.DeepEquals(before, sample)) continue;
            changes.Add(new JObject
            {
                ["instance_id"] = id,
                ["hp_before"] = before["hp"], ["hp"] = sample["hp"],
                ["hp_delta"] = (int)sample["hp"]! - (int)before["hp"]!,
                ["shield_before"] = before["shield"], ["shield"] = sample["shield"],
                ["shield_delta"] = (int)sample["shield"]! - (int)before["shield"]!,
                ["statuses_before"] = before["statuses"], ["statuses"] = sample["statuses"]
            });
        }
        previousEnemies = current;
        if (changes.Count == 0) return;
        var entry = Log("visible_change");
        entry["evidence"] = "host_snapshot";
        entry["change_source"] = "unknown";
        entry["changes"] = changes;
    }

    private void Submit(ActionData action)
    {
        if (action.data == null || action.Id != RoleTable.Instance?.Id) return;
        var entry = Log("submitted", action.data);
        entry["kind"] = "play_card";
        // A redraw creates a new hand object for the same underlying card.
        entry["card_id"] = action.data.InstanceID;
        var card = played;
        if (card != null && ReferenceEquals(card.dataConfig, action.data))
        {
            entry["instance_id"] = HandId(card);
            if (requestedPlay is { } request && ReferenceEquals(request.Card, card))
            {
                entry["request_id"] = request.RequestId;
                requestedPlay = null;
            }
        }
        if (card is AttackCardItem && action.data.scriptExecutor.Target is StatusManager target && target != null)
            entry["targets"] = new JArray(target.InstanceId);
        if (card != null && card.Tags.Contains("Instant")) entry["deferred"] = true;
        pending[action.data] = new Submission { Seq = events.Count };
    }

    private void Observe(ActionData action)
    {
        if (action.data == null || action.Id != RoleTable.Instance?.Id) return;
        RecordChanges(action.data, "ActionAfter");
    }

    private void RecordChanges(IDataConfig data, string evidence)
    {
        var entry = Log("observed", data);
        entry["evidence"] = evidence;
        if (!pending.Remove(data, out var prior)) return;
        refreshRequested = true;
        var submission = events[prior.Seq - 1];
        // Instant only queues its UseScript in buff_timelock at ActionAfter.
        if (submission["deferred"] == null) deckRequest.Observe(data.data, Time.frameCount);
        entry["instance_id"] = submission["instance_id"];
        entry["kind"] = submission["kind"];
        if (submission["card_id"] != null) entry["card_id"] = submission["card_id"];
        if (submission["targets"] != null) entry["targets"] = submission["targets"];
        if (submission["deferred"] != null) entry["deferred"] = true;
        entry["submission_seq"] = prior.Seq;
        entry["power_delta"] = FightPlayer.Instance.CurPowerCount - prior.Power;
        var changes = new JArray();
        foreach (var unit in VisibleUnits())
        {
            if (!prior.Before.TryGetValue(unit.InstanceId, out var old)) continue;
            int hp = unit.CurHp - old.Hp;
            int shield = unit.Defend - old.Shield;
            if (hp != 0 || shield != 0)
                changes.Add(new JObject { ["instance_id"] = unit.InstanceId, ["hp_delta"] = hp, ["shield_delta"] = shield });
        }
        entry["change_source"] = "unknown";
        entry["changes"] = changes;
    }
}
