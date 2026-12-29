using System;
using System.Collections.Generic;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

// The button can return without requesting a map, or the last player can
// receive confirmation during the click. A curtain is not a confirmation.
internal sealed class MapReadiness
{
    private object? pendingMap;
    private bool sent;

    internal bool Waiting => pendingMap != null;

    internal string Submit(object map, Action click)
    {
        pendingMap = map;
        sent = false;
        click();
        if (sent) return "submitted";
        pendingMap = null;
        return "stale";
    }

    internal void Requested() => sent = true;

    internal void Confirm(object map)
    {
        if (ReferenceEquals(map, pendingMap)) pendingMap = null;
    }

    internal void Clear() => pendingMap = null;
}

internal sealed class AdventureTransitions
{
    private bool eventSubmitted;
    private bool returningToMap;

    internal void SubmitEvent() => eventSubmitted = true;

    internal void TryChange(bool fromRewards)
    {
        // TryChange follows a personal event only once the team has finished.
        returningToMap = fromRewards || eventSubmitted;
        eventSubmitted = false;
    }

    internal void Clear() => eventSubmitted = returningToMap = false;

    internal bool CanPrepare(JObject state, bool readyMark)
    {
        if (eventSubmitted || returningToMap || readyMark) state["waiting_for_team"] = true;
        return !returningToMap;
    }

    // ShowModalWindow disables the main canvas, but its buttons live on Upper Canvas.
    // The curtain also disables the main canvas until its OnDestroy callback.
    internal static bool CanvasReady(JObject state, bool curtainVisible, bool blocksRaycasts, bool modalOpen)
    {
        if (curtainVisible || (!blocksRaycasts && !modalOpen))
        {
            state["animating"] = true;
            return false;
        }
        if (modalOpen) state["phase"] = "modal";
        return true;
    }

    // ShowItemShowUI enqueues immediately, then creates the popup in Update.
    // An already visible popup must still be acknowledged to drain the queue.
    internal static bool WaitingForItem(JObject state, Dictionary<string, Queue<string>> queues)
    {
        if (!queues.TryGetValue("ItemShowUI", out var queue) || queue.Count == 0) return false;
        state["phase"] = "item";
        state["animating"] = true;
        return true;
    }

    internal static bool DialogueReady(JObject state, bool typing, float now, float ignoreUntil)
    {
        if (!typing && now >= ignoreUntil) return true;
        state["animating"] = true;
        return false;
    }

    // Older panels credited a base amount through the Money setter. Newer ones
    // pass the already adjusted row amount to CreditBattleMoney.
    internal static long ExpectedBattleGain(int displayed, int? legacyBase, int multiplier, int balance) =>
        legacyBase is int amount
            ? ExpectedGain(amount, multiplier, balance)
            : Math.Min(Math.Max(0, displayed), int.MaxValue - 1 - balance);

    // Sales still use the Money setter. Lucky affects the quoted amount only.
    internal static long ExpectedGain(int amount, int multiplier, int balance) =>
        Math.Min(int.MaxValue - 1 - balance, (long)amount * multiplier / 100);
}
