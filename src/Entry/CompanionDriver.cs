using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using UnityEngine;
using Witch.Mod;

namespace WitchCompanion;

internal sealed partial class CompanionDriver : MonoBehaviour
{
    private SessionFiles files = null!;
    private Seat seat = null!;
    private readonly Battle battle = new();
    private readonly BuildSnapshot build = new();
    private readonly Adventure adventure = new();
    private readonly Emotes emotes = new();
    private readonly JArray recentEmotes = new();
    private int emoteSequence;
    private readonly DecisionWindow decision = new();
    private readonly HashSet<string> requests = new();
    private readonly JArray messages = new();
    private string session = "";
    private string run = "";
    private string? owner;
    private string? pendingChat;
    private string? settlementRun;
    private long chatExpires;
    private string? lastChat;
    private string? lastPublished;
    private string draft = "";
    private bool companion;
    private bool authorizeFirstRoom;
    private bool connected;
    private bool inBattle;
    private bool chatOpen;
    private bool manual;
    private bool chatAllowed;
    private int battleNumber;
    private int? activeGeneration;
    private long peerUntil;
    private long leaseUntil;
    private bool receivedHeartbeat;
    private bool outdatedMcp;
    private bool commandWakeBlocked;
    private float pollAt;
    private float publishAt;
    private JObject? peer;
    private AiParty? party;
    private string Inbox => companion ? "command" : "host.request";

    internal void StartSession(ModConfig config, string root, string sessionId, bool isCompanion, bool debugPair = false,
        Seat? nativeSeat = null, AiParty? hostParty = null)
    {
        files = new SessionFiles(root);
        companion = isCompanion;
        manual = !companion;
        authorizeFirstRoom = debugPair && !companion;
        session = sessionId;
        run = session;
        party = hostParty;
        seat = nativeSeat ?? new Seat(companion, debugPair);
        seat.Install(config);
        build.Install(config);
        adventure.Install(config, nativeAi: isCompanion && nativeSeat != null);
        battle.Install(config);
        emotes.Install(config, OnEmoteShown);
    }

    private void Update()
    {
        if (party != null && party.Slots.Count == 0 && !connected) return;
        seat.Tick(peer?.Value<bool>("room_open") == true);
        float now = Time.realtimeSinceStartup;
        bool scheduled = now >= pollAt;
        if (scheduled) commandWakeBlocked = false;
        bool commandWaiting = !scheduled && !commandWakeBlocked && connected && !manual &&
            files.CommandPending(Inbox);
        if (!scheduled && !commandWaiting && !(owner != null && battle.NeedsRefresh)) return;
        pollAt = now + 0.12f;
        try
        {
            Poll(commandWaiting);
        }
        catch (IOException error)
        {
            // A busy filesystem must never cause an operation to be retried.
            Release();
            Debug.LogWarning($"[WitchCompanion] Local IPC interrupted: {error.Message}");
        }
    }

    private void Poll(bool commandWaiting)
    {
        // The first native ReturnAsync disconnects both seats. Keep the two
        // final receipts separate from snapshots, which change on disconnect.
        if (settlementRun != null && !adventure.SettlementOpen) settlementRun = null;
        if (settlementRun != null)
        {
            var other = files.Read(companion ? "host.finish" : "companion.finish", fresh: false);
            if ((string?)other?["run_id"] == settlementRun ||
                ((string?)peer?["run_id"] == settlementRun && peer!.Value<bool>("manual")))
            {
                settlementRun = null;
                adventure.CompleteSettlement();
                return;
            }
        }
        if (party == null)
        {
            peer = files.Read(companion ? "host" : "companion", out var peerExpiry);
            if (peerExpiry.HasValue) peerUntil = peerExpiry.Value;
            if (peer != null && (string?)peer["session_id"] != session)
            {
                peer = null;
                peerUntil = 0;
            }
        }
        string nextRun = run;
        bool live = seat.Connected && (party == null || party.Slots.Count != 0);
        if (!companion && live != connected)
            nextRun = Guid.NewGuid().ToString("N");
        if (companion && peer?["run_id"]?.Type == JTokenType.String)
            nextRun = (string)peer["run_id"]!;
        if (nextRun != run || (connected && !live))
        {
            Release();
            if (connected) battle.ClearRun();
            if (!companion)
            {
                manual = !authorizeFirstRoom;
                authorizeFirstRoom = false;
            }
            build.Clear();
            adventure.ClearWait();
            adventure.MapReady.Clear();
            requests.Clear();
            messages.Clear();
            recentEmotes.Clear();
            emoteSequence = 0;
            draft = "";
            chatOpen = false;
            battleNumber = 0;
            activeGeneration = null;
            ResetJournal();
            inBattle = false;
            run = nextRun;
        }
        connected = live;
        bool paired = connected && peer?.Value<bool>("connected") == true && (string?)peer["run_id"] == run;
        if (connected)
        {
            build.RememberStart(files, Side);
            OpenJournal();
        }
        bool fighting = battle.Active;
        if (activeGeneration != null && connected && (!fighting || activeGeneration != battle.Generation))
        {
            pendingBattles.Enqueue(activeGeneration == battle.Generation ? battle.History : battle.Previous!);
            activeGeneration = null;
        }
        battle.Previous = null;
        bool started = fighting && !battle.Joining && activeGeneration != battle.Generation;
        if (started)
        {
            battleNumber++;
            restoredEvents = null;
            restoredOutcome = null;
            activeGeneration = battle.Generation;
        }
        if (fighting && (!inBattle || started))
        {
            chatOpen = false;
            draft = "";
            decision.Clear();
        }
        inBattle = fighting;
        // A locked file can preserve ownership until its last verified deadline,
        // but never authorizes an action or chat from a previous snapshot.
        if (owner != null && !paired && (peer != null || !connected || SessionFiles.Now >= peerUntil))
            Release();
        bool ready = CheckLease() && paired;
        chatAllowed = ready && !JournalPending && !inBattle && peer?.Value<bool>("in_battle") == false &&
            peer.Value<int>("battle_number") == battleNumber;

        if (party != null)
        {
            // One read-only host snapshot, separate inboxes, leases and delivery receipts.
            chatAllowed = false;
            foreach (var slot in party.Slots)
            {
                slot.Refresh(run);
                var guest = slot.State;
                bool allowed = connected && !JournalPending && !inBattle && guest != null &&
                    !guest.Value<bool>("in_battle") && guest.Value<int>("battle_number") == battleNumber;
                chatAllowed |= allowed;
                ReceiveChat(slot.Files, guest, allowed, ref slot.LastChat);
            }
        }
        var state = Capture(ready);
        JObject? ack = null;
        if (party == null)
        {
            if (files.TakeCommand(Inbox) is { } command)
            {
                // A late status-panel callback must not overwrite the next command's receipt.
                pendingInspection = null;
                ack = Handle(command, state, ready);
                string? submitted = (string?)ack?["status"] == "submitted" ? (string?)command["kind"] : null;
                bool afterSkill = submitted == "use_skill";
                state = Capture(ready, afterSkill);
                // Food is destroyed at frame end. Recheck the menu on the next update.
                if ((afterSkill || submitted == "eat_food") && decision.Id == null)
                    pollAt = Time.realtimeSinceStartup;
            }
            else if (pendingInspection != null)
                ack = pendingInspection(ready);
            else if (commandWaiting)
            {
                // A contended inbox cannot turn the cheap wake check into a full poll every frame.
                commandWakeBlocked = true;
            }
        }

        SaveJournal();
        // Compare only the state that the AI seats receive.
        if (party != null) AiParty.RemovePrivateHostState(state);
        string encoded = state.ToString(Formatting.None);
        if (encoded != lastPublished || Time.realtimeSinceStartup >= publishAt || ack != null)
        {
            // Republish a fresh snapshot next poll. Never repeat the consumed command
            // or acknowledge it before its state is visible.
            if (party != null) party.Publish(state);
            if (party != null || files.Publish(companion ? "companion" : "host", encoded))
            {
                lastPublished = encoded;
                publishAt = Time.realtimeSinceStartup + 0.8f;
            }
            else ack = null;
        }
        if (ack != null) files.Publish(companion ? "ack" : "host.response", ack);
        if (party == null)
        {
            if (!companion) ReceiveChat(files, peer, chatAllowed, ref lastChat);
            PollSideChannel("send_emote", state, ready);
            PollSideChannel("send_message", state, ready);
            if (companion) PollSideChannel("get_screenshot", state, ready);
        }
    }

    // The game action and its receipt are already complete. A slow host can
    // delay the next text, never an emote, a card or handing back control.
    private void PollSideChannel(string kind, JObject state, bool ready)
    {
        try
        {
            if (kind == "send_message" && pendingChat != null)
            {
                if (chatAllowed && SessionFiles.Now < chatExpires &&
                    (string?)files.Read("delivered")?["request_id"] != pendingChat) return;
                pendingChat = null;
            }
            if (files.TakeCommand(Inbox + "." + kind) is { } request)
                Handle(request, state, ready, kind);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            Debug.LogWarning($"[WitchCompanion] {kind} unavailable: {error.Message}");
        }
    }

    private IEnumerator CaptureScreen(string id, string client, string requestedRun, long expires)
    {
        yield return new WaitForEndOfFrame();
        long now = SessionFiles.Now;
        if (manual || !seat.Connected || owner != client || run != requestedRun ||
            now >= expires || now >= leaseUntil || now >= peerUntil) yield break;

        // A screenshot may be requested while an action is being verified.
        // Its short-lived reply must never replace ack.json or change the decision.
        string name = "screenshot-" + id;
        var encoding = CaptureFrame(id);
        while (!encoding.IsCompleted) yield return null;
        try
        {
            var reply = encoding.GetAwaiter().GetResult();
            if (!manual && seat.Connected && owner == client && run == requestedRun && SessionFiles.Now < expires)
                files.Publish(name, reply);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException or UnityException)
        {
            Debug.LogWarning($"[WitchCompanion] Cannot write screenshot: {error.Message}");
        }
        // The reader normally removes the image immediately. Clean up if it quit.
        yield return new WaitForSecondsRealtime(SessionFiles.LifetimeMs / 1000f);
        files.RemoveScreenshot(name);
    }

    private JObject Capture(bool ready, bool afterSkill = false)
    {
        var actions = new JArray();
        var player = new JObject();
        var state = new JObject
        {
            ["seat"] = Side,
            ["session_id"] = session, ["run_id"] = run, ["connected"] = connected,
            ["status"] = seat.Status, ["in_battle"] = inBattle,
            ["battle_number"] = battleNumber,
            ["battle_id"] = battleNumber == 0 ? null : BattleId,
            ["phase"] = inBattle ? "battle" : "lobby",
            ["player"] = player
        };
        seat.Capture(state, player, actions);
        if (connected)
        {
            build.Capture(state, player);
            if (adventureId != null)
            {
                state["adventure_id"] = adventureId;
                state["resumed_battles"] = resumedBattles;
            }
            if (battleNumber > 0 && !inBattle) state["events"] = restoredEvents ?? battle.History;
            if ((battle.Result ?? restoredOutcome) is { } outcome) state["battle_outcome"] = outcome;
            if (adventure.MapReady.Waiting)
            {
                // The ready mark clears on both success and failure, before RpcNextMap.
                actions.Clear();
                state["phase"] = "map";
                state["waiting_for_team"] = true;
            }
            else if (inBattle)
            {
                actions.Clear();
                battle.Capture(state, player, actions);
                battle.CaptureRestart(state, peer, actions);
                if (battle.Joining && restoredEvents != null) state["events"] = restoredEvents;
            }
            else if (!seat.InLobby && RoleTable.Instance?.IsStarted == true)
            {
                actions.Clear();
                if (companion || !manual || adventure.SettlementVisible) adventure.Capture(state, actions, host: !companion);
                else state["phase"] = "adventure";
                if ((string?)state["phase"] == "settlement")
                {
                    if (battle.Result == "loss" || (companion && (string?)peer?["run_id"] == run &&
                        (string?)peer?["outcome"] == "loss"))
                        state["outcome"] = "loss";
                    else if ((string?)state["outcome"] == "unknown" && battle.FinalEncounter)
                        state["outcome"] = battle.Result;
                }
            }
        }
        // A late save binding changes the offset, never the native turn.
        // Keep control available without publishing events under a guessed ID.
        if (JournalPending && battleNumber > 0)
        {
            state["battle_number"] = 0;
            state["battle_id"] = null;
            state.Remove("events");
            state.Remove("battle_outcome");
        }
        if (!companion)
        {
            if (chatAllowed) state["messages"] = messages;
            state["debug_control"] = !manual;
        }
        // A native skill can queue its selection for the next frame. Do not offer the old hand
        // in the submission snapshot while the window is still being opened.
        if (owner == null || !ready || (afterSkill && (string?)state["selection"] == null)) actions.Clear();
        // Emotes have their own native cooldown. They never open or spend a card decision.
        if (connected)
        {
            state["recent_emotes"] = recentEmotes;
            if (ready && owner != null)
            {
                var available = new JArray();
                emotes.Capture(available);
                state["emotes"] = available;
            }
        }
        if (ready)
        {
            // Invalidate a conditional end-turn if another draw or animation began in transit.
            bool settling = inBattle && actions.Count == 1 && (string?)actions[0]["kind"] == "end_turn" &&
                (state.Value<bool>("animating") || !player.Value<bool>("hand_ready") || player.Value<int>("pending_cards") != 0);
            decision.Refresh($"{run}/{battleNumber}/{state["phase"]}/{state["round"]}/{state["stage"]}/{battle.HealthInterruption}/{battle.DeckOpenedFrame}/" +
                (settling ? "settling" : (state["after_blessing_cards"] ?? state["after_card_reward_cards"])?.ToString(Formatting.None)), actions);
        }
        state["actions"] = actions;
        state["decision_id"] = ready ? decision.Id : null;
        state["owner"] = owner;
        if (outdatedMcp) state["outdated_mcp"] = true;
        state["manual"] = manual;
        if (settlementRun == run) state["settlement_ready"] = true;
        return state;
    }

    private bool CheckLease()
    {
        if (owner == null) return true;
        var beat = files.Read(companion ? "heartbeat" : "host.heartbeat", out var expires);
        if ((string?)beat?["run_id"] == run && (string?)beat?["client_id"] == owner)
        {
            receivedHeartbeat = true;
            leaseUntil = expires!.Value;
            return true;
        }
        // Claim grants the initial lease while the observer starts its heartbeat.
        if (SessionFiles.Now >= leaseUntil || (receivedHeartbeat && expires.HasValue))
        {
            Release();
            return false;
        }
        return !receivedHeartbeat;
    }

    private void Release()
    {
        decision.Clear();
        owner = null;
        outdatedMcp = false;
        pendingChat = null;
    }

    private void ToggleControl()
    {
        if (party != null) return;
        manual = !manual;
        Release();
    }

    private static JObject Receipt(string? id, string status, string? reason = null)
    {
        var receipt = new JObject { ["request_id"] = id, ["status"] = status };
        if (reason != null) receipt["reason"] = reason;
        return receipt;
    }

    private JObject? Handle(JObject cmd, JObject state, bool ready, string? sideKind = null)
    {
        string? id = cmd["request_id"]?.Type == JTokenType.String ? (string?)cmd["request_id"] : null;
        if (id == null || cmd["client_id"]?.Type != JTokenType.String || cmd["kind"]?.Type != JTokenType.String ||
            cmd["expires_ms"]?.Type != JTokenType.Integer || cmd["run_id"]?.Type != JTokenType.String ||
            cmd.Properties().Any(p => p.Name is not ("request_id" or "client_id" or "kind" or "run_id" or
                "expires_ms" or "decision_id" or "instance_id" or "instance_ids" or "price" or "target_id" or "text")
                && !(p.Name == "mcp_protocol" && (string?)cmd["kind"] == "claim_seat")
                && !(sideKind == "send_emote" && p.Name == "round")
                && !(sideKind != null && p.Name is "in_battle" or "battle_number")))
            return Receipt(id, "rejected");

        string client = (string)cmd["client_id"]!;
        string kind = (string)cmd["kind"]!;
        if (sideKind != null)
        {
            if (kind != sideKind || cmd["decision_id"]?.Type is not (null or JTokenType.Null) ||
                cmd["target_id"] != null || cmd["instance_ids"] != null || cmd["price"] != null ||
                (kind != "send_emote" && cmd["instance_id"] != null) ||
                !JToken.DeepEquals(cmd["battle_number"], battleNumber) || !JToken.DeepEquals(cmd["in_battle"], inBattle))
                return Receipt(id, "stale");
        }
        else if (kind is "send_message" or "send_emote" or "get_screenshot")
            return Receipt(id, "rejected");
        if ((string?)cmd["run_id"] != run) return Receipt(id, "stale", "run_changed");
        if (!requests.Add(id)) return Receipt(id, "stale", "duplicate_request");
        if (!long.TryParse(cmd["expires_ms"]!.ToString(), out var expires))
            return Receipt(id, "stale", "invalid_expiry");
        if (manual || client.Length == 0 || (cmd["text"] != null && kind != "send_message"))
            return Receipt(id, "rejected", manual ? "manual_control" : "invalid_command");

        bool expired = expires <= SessionFiles.Now;
        if (!expired && kind == "release_seat" && owner == client)
        {
            Release();
            return Receipt(id, "ok");
        }
        if (!ready || expired)
        {
            // The sender spends a decision when it publishes a command, even on a stale receipt.
            if (owner == client && cmd["decision_id"]?.Type == JTokenType.String &&
                (string?)cmd["decision_id"] == decision.Id) decision.Clear();
            return Receipt(id, "stale", expired ? "expired" : "seat_unavailable");
        }
        if (kind == "claim_seat" && owner == null)
        {
            // A stdio process can outlive an update to the scripts on disk.
            outdatedMcp = !JToken.DeepEquals(cmd["mcp_protocol"], "act/2");
            if (outdatedMcp) return Receipt(id, "rejected", "restart_mcp_and_refresh_tools");
            owner = client;
            receivedHeartbeat = false;
            leaseUntil = SessionFiles.Now + SessionFiles.LifetimeMs;
            return Receipt(id, "ok");
        }
        if (owner != client) return Receipt(id, "rejected", "seat_not_claimed");
        if (kind == "get_screenshot")
        {
            if (companion && Guid.TryParseExact(id, "N", out _) && expires <= SessionFiles.Now + SessionFiles.LifetimeMs)
                StartCoroutine(CaptureScreen(id, client, run, expires));
            return null;
        }
        if (kind is "get_piles" or "get_teammates")
        {
            if (cmd["decision_id"]?.Type is not (null or JTokenType.Null) || cmd["instance_id"] != null ||
                cmd["instance_ids"] != null || cmd["target_id"] != null || cmd["price"] != null)
                return Receipt(id, "rejected");
            return Inspect(cmd);
        }
        if (kind == "send_emote")
        {
            if (cmd["round"] is { } round && (!inBattle || round.Type != JTokenType.Integer ||
                !JToken.DeepEquals(round, state["round"]))) return Receipt(id, "stale");
            if (cmd["instance_id"]?.Type != JTokenType.String)
                return Receipt(id, "rejected");
            string emote = (string)cmd["instance_id"]!;
            if (state["emotes"] is not JArray offered || !offered.Any(a => (string?)a["instance_id"] == emote))
                return Receipt(id, "stale");
            return Receipt(id, emotes.Send(emote) ? "submitted" : "stale");
        }
        if (kind == "send_message")
        {
            if (!chatAllowed || battle.Active || !ValidText(cmd["text"])) return Receipt(id, "rejected");
            if (!companion)
            {
                Append("host", (string)cmd["text"]!);
                return Receipt(id, "ok");
            }
            if (!files.Publish("chat", new JObject
            {
                ["run_id"] = run, ["request_id"] = id, ["battle_number"] = battleNumber,
                ["expires_ms"] = expires, ["text"] = cmd["text"], ["client_id"] = client
            })) return Receipt(id, "unconfirmed");
            pendingChat = id;
            chatExpires = expires;
            return null;
        }

        if (cmd["decision_id"]?.Type != JTokenType.String ||
            (cmd["instance_id"] != null && cmd["instance_id"]!.Type != JTokenType.String))
            return Receipt(id, "rejected");
        string? failure = decision.Check(cmd, (JArray)state["actions"]!, out string reason);
        if (failure != null)
        {
            if ((string?)cmd["decision_id"] == decision.Id) decision.Clear();
            return Receipt(id, failure, reason);
        }

        // Consume before entering native code, including synchronous event callbacks.
        decision.Clear();
        string result = inBattle ? battle.Execute(cmd) :
            !seat.InLobby && RoleTable.Instance?.IsStarted == true ? adventure.Execute(cmd, host: !companion) : seat.Execute(cmd);
        if (kind == "finish_run" && result == "submitted")
        {
            if (!files.Publish(companion ? "companion.finish" : "host.finish", new JObject
                { ["run_id"] = run, ["request_id"] = id }))
            {
                adventure.CancelSettlement();
                return Receipt(id, "unconfirmed");
            }
            // Like a submitted card, confirmation is final even after releasing
            // control. It belongs only to the originating GameExitUI instance.
            settlementRun = run;
        }
        return Receipt(id, result, result switch
        {
            "stale" => "native_state_changed",
            "rejected" => "native_rejected",
            "unconfirmed" => "native_unconfirmed",
            _ => null
        });
    }

    private static bool ValidText(JToken? value) =>
        value?.Type == JTokenType.String && (string?)value is { Length: > 0 and <= 240 } s &&
        !string.IsNullOrWhiteSpace(s) && !s.Any(char.IsControl);

    private void ReceiveChat(SessionFiles channel, JObject? sender, bool available, ref string? previous)
    {
        try
        {
            DeliverChat(channel, sender, available, ref previous);
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            // Preserve the seat and never replay a line already appended to the transcript.
            Debug.LogWarning($"[WitchCompanion] Chat delivery interrupted: {error.Message}");
        }
    }

    private void DeliverChat(SessionFiles channel, JObject? sender, bool available, ref string? previous)
    {
        JObject? chat = channel.Read("chat");
        if (chat == null || (string?)chat["run_id"] != run ||
            chat["request_id"]?.Type != JTokenType.String || (string?)chat["request_id"] == previous) return;
        previous = (string?)chat["request_id"];
        bool allow = available && !battle.Active && (int?)chat["battle_number"] == battleNumber &&
            (long?)chat["expires_ms"] > SessionFiles.Now && ValidText(chat["text"]) &&
            (string?)sender?["owner"] == (string?)chat["client_id"] && chat["client_id"]?.Type == JTokenType.String;
        if (allow)
        {
            string? name = (string?)sender?["player"]?["character_name"];
            Append("companion", (string)chat["text"]!, speaker: party == null ? name : AiSlot.DisplayName(name));
        }
        channel.Publish("delivered", Receipt(previous, allow ? "ok" : "rejected"));
    }

    private void Append(string from, string text, bool manualInput = false, string? speaker = null)
    {
        messages.Add(new JObject
        {
            ["source"] = from, ["seq"] = messages.Count + 1, ["text"] = text, ["manual_input"] = manualInput,
            ["character_name"] = from == "host" ? BuildSnapshot.CharacterName : speaker
        });
    }

    private string? PeerName => party != null ? "AI 队友" : (string?)peer?["player"]?["character_name"];

    private void OnEmoteShown(string playerId, string name)
    {
        if (!connected) return;
        bool other = playerId == (string?)peer?["player"]?["id"];
        if (!other && playerId != RoleTable.Instance?.Id) return;
        recentEmotes.Add(new JObject
        {
            ["seq"] = ++emoteSequence, ["source"] = companion == other ? "host" : "companion",
            ["character_name"] = other ? PeerName : BuildSnapshot.CharacterName,
            ["name"] = name, ["battle_number"] = battleNumber, ["in_battle"] = inBattle
        });
        if (recentEmotes.Count > 12) recentEmotes.RemoveAt(0);
    }
}
