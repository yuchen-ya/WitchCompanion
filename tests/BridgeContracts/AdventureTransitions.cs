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
        Console.WriteLine("Adventure transitions, queued items, dialogue and money estimates passed");
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
