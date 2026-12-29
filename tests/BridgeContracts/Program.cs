// Run with: dotnet run --project tests/BridgeContracts
using System.Reflection;
using Newtonsoft.Json.Linq;
using Witch.UI.Window;
using WitchCompanion;

var directory = Directory.CreateTempSubdirectory("WitchCompanion-");
try
{
    Camp();
    PrivateWithdrawals();
    CardCosts();
    DeckSelection();
    ShopRelics();
    AdventureTransitionContracts.Run();
    DamageContracts.Run();
    RunTests(new SessionFiles(directory.FullName), directory.FullName);
    HostDebug(new SessionFiles(directory.FullName), directory.FullName);
    ResumeAdventure(new SessionFiles(directory.FullName), directory.FullName);
    LockedJournal(new SessionFiles(directory.FullName), directory.FullName);
    NativeParty(directory);
    if (OperatingSystem.IsWindows()) RoomDlcContracts.Run();
    PrivateStockContracts.Run();
    CopyMcpSetup(directory);
    WorkshopPreparation(directory);
}
finally
{
    directory.Delete(recursive: true);
}

static void ShopRelics()
{
    var role = new RoleTable { MoneyCal = 1.34f };
    for (int i = 0; i < 6; i++) role.relicList.Add(new DataConfig($"equipped-{i}"));
    var backpack = role.relicList.Select(data => new RelicItemConfig(data)).ToArray();
    var shop = TradeRules.EquippedRelics(role, backpack, []).ToArray();
    Require(shop.Select(row => row.Item).SequenceEqual(backpack),
        "A full shop backpack lost its sale candidates when the top bar was hidden");

    var topBar = role.relicList.Select(data => new RelicItemConfig(data)).ToArray();
    backpack[0] = new RelicItemConfig(role.relicList[0]) { canClick = false };
    var offered = TradeRules.EquippedRelics(role, backpack, topBar).Select(row => row.Item).ToArray();
    Require(offered.Length == 6 && offered.Contains(topBar[0]) && backpack.Skip(1).All(offered.Contains),
        "Duplicate relic menus or a disabled shop copy blocked the active local icon");
    Require(!TradeRules.EquippedRelics(role, [
        new RelicItemConfig(role.relicList[0]) { IsSelf = false },
        new RelicItemConfig(role.relicList[1]) { Rarity = "稀有" },
        new RelicItemConfig(new DataConfig("spare"))
    ], []).Any(), "Offered a teammate's icon, an unusable menu or a relic absent from the equipped list");

    var quote = new JObject();
    TradeRules.QuoteRelic(quote, role, shop[0].Rarity, safeBox: false);
    Require((int)quote["price"]! == 140 && (int)quote["expected_gain"]! == 140,
        "Shop relic sale must match the native 140 button");
    TradeRules.QuoteRelic(quote, role, rarity: 2, safeBox: true);
    Require((int)quote["price"]! == 187 && (int)quote["expected_gain"]! == 140,
        "Camp sale confused the Lucky-adjusted label with wallet proceeds");
}

static void DeckSelection()
{
    var request = new BattleDeckSelection();
    var card = new Dictionary<string, string> { ["UseScript"] = "DrawCount(\"1\");" };
    request.Observe(card, 10);
    Require(!request.Waiting(10, false), "An ordinary play lost its next decision");

    card["UseScript"] = "CopyCardWare(\"1\", HandCard.Select(x => x.dataConfig).ToList(), feedback);";
    request.Observe(card, 11);
    Require(request.Waiting(11, false), "Mirror reopened the hand before the native Update");
    Require(!request.Waiting(12, false), "An empty hand left the decision blocked");

    card["UseScript"] = "PackToDeckAction(\"1\", options, callback);";
    request.Observe(card, 13);
    Require(request.Waiting(14, true), "Reopened the hand while a delayed selector was still busy");
    Require(!request.Waiting(15, false), "A cancelled selection left the hand blocked");
}

static void CardCosts()
{
    var card = new Dictionary<string, string> { ["Type"] = "消耗技能牌", ["Expend"] = "" };
    Require(!CardPlayCost.TryReadBase(card, out _) && CardPlayCost.BlockedReason(card) == "skill_only",
        "Accepted a career skill with a blank Expend as a free hand card");
    card.Remove("Expend");
    Require(!CardPlayCost.TryReadBase(card, out _) && CardPlayCost.BlockedReason(card) == "skill_only",
        "Lost skill restriction when the game omits the blank field");
    card["Expend"] = "0";
    Require(CardPlayCost.TryReadBase(card, out var cost) && cost == 0 && CardPlayCost.BlockedReason(card) == null,
        "Blocked a card with a real zero cost");
    card.Remove("Expend");
    card["Type"] = "诅咒";
    Require(!CardPlayCost.TryReadBase(card, out _) && CardPlayCost.BlockedReason(card) == null,
        "Classified a card without a cost as a career skill");
}

static void CopyMcpSetup(DirectoryInfo directory)
{
    string project = Path.Combine(directory.FullName, "Steam 中文 目录");
    string root = Path.Combine(project, "build", "native");
    string prompt = McpLink.StartupPrompt(root, 3, 1);
    var servers = (JObject)JObject.Parse(prompt.Split(Environment.NewLine).Last())["mcpServers"]!;
    Require(servers.Count == 2 && servers["witch_ai2"] == null && prompt.Contains("独立智能体"),
        "Party startup must assign independent agents to the selected guests only");
    foreach (int number in new[] { 1, 3 })
    {
        var server = servers[$"witch_ai{number}"]!;
        string config = McpLink.StdioConfig(root, number);
        string startup = McpLink.StartupPrompt(root, number);
        Require(startup.Contains("get_state") && !startup.Contains("独立智能体") &&
            startup.EndsWith(Environment.NewLine + config, StringComparison.Ordinal),
            "Single-seat startup must assign the agent directly and include its importable stdio config");
        string play = McpLink.PlayPrompt(number);
        foreach (string instructions in new[] { startup, play, prompt })
            Require(instructions.Contains("send_message") && instructions.Contains("end_emote") &&
                instructions.Contains("战斗禁文字"), "A teammate missed the chat and turn-end emote instructions");
        Require(play.Contains($"ai{number}") && play.Contains("get_state") && !play.Contains("mcpServers"),
            "A manually connected agent needs its own play instructions without server configuration");
        var single = JObject.Parse(config)["mcpServers"]!;
        Require(JToken.DeepEquals(single[$"witch_ai{number}"], server) && single.Count() == 1 &&
            server.Value<string>("command") == "uv" && server["args"]!.Values<string>().SequenceEqual(
                new[] { "run", "--python", "3.12", "--script", Path.Combine(project, "scripts", "companion_mcp.py"),
                    "--session", Path.Combine(root, "session", $"ai{number}") }), "Wrong seat or MCP launch arguments");
    }
    Console.WriteLine("Per-seat and full-party MCP clipboard data passed");
}

static void WorkshopPreparation(DirectoryInfo directory)
{
    string project = directory.CreateSubdirectory("workshop").FullName;
    string root = Path.Combine(project, "build", "native");
    string scripts = Directory.CreateDirectory(Path.Combine(project, "scripts")).FullName;
    var setup = new WorkshopSetup(project, "test", project, root);
    for (int i = 1; i <= 3; i++)
    {
        Directory.CreateDirectory(Path.Combine(root, "session", $"ai{i}"));
        string client = Path.Combine(root, "clients", $"ai{i}");
        string mod = Path.Combine(client, WorkshopSetup.GameName + "_Data", "Mods", "WitchCompanion", "Scripts");
        Directory.CreateDirectory(mod);
        File.WriteAllText(Path.Combine(client, WorkshopSetup.GameName + ".exe"), "");
        File.WriteAllText(Path.Combine(mod, "Entry.dll"), "");
    }
    foreach (string module in new[] { "companion_mcp.py", "companion_bridge.py", "knowledge.py", "knowledge_mcp.py" })
        File.WriteAllText(Path.Combine(scripts, module), "");
    File.WriteAllText(Path.Combine(root, "workshop-ready.txt"), "test");
    Require(!setup.Prepared(), "Accepted a same-version workspace missing the decision view module");
    File.WriteAllText(Path.Combine(scripts, "companion_compact.py"), "");
    Require(setup.Prepared(), "Restoring the missing decision view module did not restore readiness");
    var managed = Directory.CreateDirectory(Path.Combine(project, WorkshopSetup.GameName + "_Data", "Managed"));
    File.WriteAllText(Path.Combine(managed.FullName, "Witch.dll"), "");
    File.SetLastWriteTimeUtc(Path.Combine(root, "workshop-ready.txt"), DateTime.UtcNow.AddMinutes(-1));
    Require(!setup.Prepared(), "Accepted AI copies predating the host's DLC implementation");
    Console.WriteLine("Workshop MCP workspace readiness passed");
}

static void Camp()
{
    Require(CampRules.Food(100, 100, false, 4, 4) == (8, 8), "Missed max HP growth at full health");
    Require(CampRules.Food(90, 100, false, 6, 6) == (22, 12), "Wrong heal or growth order");
    Require(CampRules.Food(0, 100, true, 5, 0) == (6, 0), "Food must revive before healing");
    var role = new RoleTable();
    role.UnCardList.Add(new("reserve"));
    Require(CampRules.CardDestination(role, shared: true) == null &&
        CampRules.CardDestination(role, shared: false) == "deck", "Shared cards must use reserve");
    role.cardList.Add(new("main"));
    Require(CampRules.CardDestination(role, shared: false) == null, "Would waste private withdrawal on a full deck");
    role.UnCardList.Clear();
    Require(CampRules.CardDestination(role, shared: false) == "reserve", "Private card could use reserve");

    var window = new DecisionWindow();
    var offer = new JObject { ["kind"] = "reorder_relics", ["instance_ids"] = new JArray("a", "b", "c") };
    var actions = new JArray(offer);
    window.Refresh("camp", actions);
    var command = new JObject { ["kind"] = "reorder_relics", ["decision_id"] = window.Id };
    foreach (var invalid in new[] { new JArray("a", "b"), new JArray("b", "a", "a"),
        new JArray("a", "c", "spare"), new JArray("a", "b", "c") })
    {
        command["instance_ids"] = invalid;
        Require(window.Check(command, actions) == "rejected", "Accepted invalid relic order");
    }
    string[] order = ["c", "b", "a"];
    command["instance_ids"] = new JArray(order);
    Require(window.Check(command, actions) == null, "Rejected an equipped permutation");
    var relics = new System.Collections.ObjectModel.ObservableCollection<DataConfig> { new("a"), new("b"), new("c") };
    var first = relics[0];
    relics.CollectionChanged += (_, change) => Require(
        change.Action == System.Collections.Specialized.NotifyCollectionChangedAction.Move, "Reacquired a relic");
    CampRules.Reorder(relics, order);
    Require(ReferenceEquals(first, relics[2]) && relics.Select(item => item.InstanceID).SequenceEqual(order),
        "Order did not preserve equipped instances");
    offer["instance_ids"] = new JArray("b", "a", "c");
    window.Refresh("camp", actions);
    Require(window.Check(command, actions) == "stale", "Reordered over a manual equipment change");
    Console.WriteLine("Camp food, card capacity and equipped relic order passed");
}

static void PrivateWithdrawals()
{
    var role = new RoleTable { Money = 30, MoneyMultiplier = 125, SafeBoxGetMoneyCount = 5 };
    var box = new SafeBoxUI(role);
    var profile = Singleton<GameRuntimeData>.Instance;
    profile.Money = 47;
    var quote = CampRules.Withdrawal(role);
    Require(quote == (5, 625) && CampRules.Withdraw(box, role, quote.uses, quote.gain)
        && role.Money == 655 && role.SafeBoxGetMoneyCount == 0 && profile.Money == 47 && box.DisplayedBalance == 47,
        "Private withdrawal lost the money multiplier, used real savings or changed the vault display");
    Require(CampRules.Withdrawal(role) == (0, 0), "Reopening the vault offered spent withdrawals");
    role.SafeBoxGetMoneyCount = 3;
    role.Money = int.MaxValue - 160;
    quote = CampRules.Withdrawal(role);
    Require(quote == (2, 159) && CampRules.Withdraw(box, role, quote.uses, quote.gain)
        && role.SafeBoxGetMoneyCount == 1 && CampRules.Withdrawal(role) == (0, 0),
        "Withdrawal wasted an allowance at the wallet limit");
    role.Money = 0;
    role.MoneyMultiplier = 0;
    Require(CampRules.Withdrawal(role) == (0, 0), "A zero-gain withdrawal was offered");
    role.Money = int.MaxValue - 140;
    role.MoneyMultiplier = 50;
    role.SafeBoxGetMoneyCount = 3;
    Require(CampRules.Withdrawal(role) == (2, 139), "Missed the native clamp before the second credit");
    Console.WriteLine("Private vault allowance, proceeds and balance isolation passed");
}

static void NativeParty(DirectoryInfo root)
{
    Battle.Fighting = false;
    var party = new AiParty();
    var roster = new List<string> { "steam-host" };
    Require(party.NextSlot(roster, 1, 4, new[] { "steam-host", AiSlot.PlayerId(2) }) == 2,
        "Resume would create a fresh role instead of inviting the saved AI");
    var drivers = new List<Action>();
    var host = new CompanionDriver();
    host.StartSession(new(), root.FullName, "native", false,
        nativeSeat: new Seat(false, false, roster[0]), hostParty: party);
    host.PressControlButton();
    var tick = typeof(CompanionDriver).GetMethod("Update", BindingFlags.NonPublic | BindingFlags.Instance)!;
    drivers.Add(tick.CreateDelegate<Action>(host));
    void Frame()
    {
        UnityEngine.Time.realtimeSinceStartup++;
        foreach (var driver in drivers) driver();
    }

    for (int i = 1; i <= 3; i++)
    {
        int number = party.NextSlot(roster, roster.Count, 4);
        Require(number == i, "Wrong guest profile");
        string path = root.CreateSubdirectory($"ai{i}").FullName;
        var slot = new AiSlot(number, new SessionFiles(path));
        party.Slots.Add(slot);
        Require(party.NextSlot(roster, roster.Count, 4) == 0, "Duplicate launch while joining");
        roster.Add(slot.Id);
        var driver = new CompanionDriver();
        driver.StartSession(new(), path, slot.Session, true, nativeSeat: new Seat(true, false, slot.Id));
        drivers.Add(tick.CreateDelegate<Action>(driver));
    }
    Require(party.NextSlot(roster, 4, 8) == 0, "Fifth seat offered");
    var mixed = new[] { roster[0], roster[2], "friend", roster[1] };
    Require(AiParty.Joined(mixed, roster[0], roster[2]) && !AiParty.Joined(mixed, "friend", roster[1]) &&
        !AiParty.Joined(mixed, roster[0], roster[3]), "Mixed lobby accepted wrong host or guest");
    Require(new AiParty().NextSlot(new[] { "host", "friend", "friend2" }, 4, 4) == 0,
        "In-flight Steam connection was ignored");
    Frame();
    string run = (string)party.Slots[0].Files.Read("host")!["run_id"]!;
    foreach (var slot in party.Slots)
    {
        var snapshot = slot.Files.Read("host")!;
        Require((string?)snapshot["session_id"] == slot.Session && (string?)snapshot["player"]?["id"] == roster[0]
            && (bool)snapshot["manual"]! && !(bool)snapshot["debug_control"]!, "Wrong host identity or control");
        slot.Files.Publish("command", new JObject
        {
            ["kind"] = "claim_seat", ["mcp_protocol"] = "act/2", ["run_id"] = run, ["client_id"] = slot.Id,
            ["request_id"] = "claim", ["expires_ms"] = SessionFiles.Now + 4000
        });
    }
    Frame();
    foreach (var slot in party.Slots)
    {
        Require((string?)slot.Files.Read("companion")?["owner"] == slot.Id, "Lease routed to wrong guest");
        slot.Files.Publish("chat", new JObject
        {
            ["run_id"] = run, ["client_id"] = slot.Number == 3 ? roster[1] : slot.Id,
            ["request_id"] = "hello", ["expires_ms"] = SessionFiles.Now + 4000,
            ["battle_number"] = 0, ["text"] = $"Hello {slot.Number}"
        });
    }
    Frame();
    foreach (var slot in party.Slots)
    {
        Require((string?)slot.Files.Read("delivered")?["status"] == (slot.Number == 3 ? "rejected" : "ok"),
            "Chat receipt crossed seat boundaries");
        Require(slot.Files.Read("host")?["messages"] is JArray { Count: 2 } lines &&
            (string?)lines[1]["character_name"] == "奈奈(AI)", "Wrong chat identity or history");
    }
    BuildSnapshot.CharacterName = "薇薇安";
    Frame();
    var guest = party.Slots[1];
    guest.Files.Publish("chat", new JObject
    {
        ["run_id"] = run, ["client_id"] = guest.Id, ["request_id"] = "changed",
        ["expires_ms"] = SessionFiles.Now + 4000, ["battle_number"] = 0, ["text"] = "换好了"
    });
    Frame();
    var history = guest.Files.Read("host")!["messages"]!;
    Require((string?)history[1]!["character_name"] == "奈奈(AI)" &&
            (string?)history[2]!["character_name"] == "薇薇安(AI)", "Role change lost chat attribution");
    Require(!AiSlot.IsGuest("steam-host") && !AiSlot.IsGuest("91000000000000014") &&
            party.Slots.All(slot => AiSlot.IsGuest(slot.Id)), "Guest names must only apply to reserved profiles");

    Battle.Fighting = true;
    host.Fight.Selection = "Deck";
    host.Fight.History.Add(new JObject { ["seq"] = 1, ["event"] = "submitted", ["instance_id"] = "played" });
    Frame();
    foreach (var slot in party.Slots)
    {
        var snapshot = slot.Files.Read("host")!;
        Require((bool)snapshot["in_battle"]! && snapshot["selection"] == null && snapshot["actions"] == null,
            "Native host published a private window");
    }
    Battle.Fighting = false;
    Frame();
    foreach (var slot in party.Slots)
        Require((string?)slot.Files.Read("host")?["events"]?.Single()["instance_id"] == "played",
            "Native host lost the public combat log");

    var battleSnapshot = new JObject
    {
        ["player"] = new JObject
        {
            ["hand"] = new JArray(new JObject { ["instance_id"] = "held" }),
            ["hand_ready"] = true,
            ["pending_cards"] = 1,
            ["hp"] = 20,
            ["current_build"] = new JObject { ["deck"] = new JArray("a", "b") }
        },
        ["selection_cards"] = new JArray(new JObject { ["instance_id"] = "selection" }),
        ["card_reward"] = new JObject { ["candidates"] = new JArray("private") },
        ["card_rewards_remaining"] = 2,
        ["deck_blockers"] = new JArray("held"),
        ["enchantment"] = new JObject { ["selected_instance_id"] = "held" },
        ["decision_id"] = "local-choice",
        ["emotes"] = new JArray(new JObject { ["instance_id"] = "offer" }),
        ["restart_requested"] = true,
        ["adventure_id"] = "saved-adventure"
    };
    AiParty.RemovePrivateHostState(battleSnapshot);
    party.Publish(battleSnapshot);
    foreach (var slot in party.Slots)
    {
        var snapshot = slot.Files.Read("host")!;
        var player = (JObject)snapshot["player"]!;
        Require(player["hand"] == null && player["hand_ready"] == null && player["pending_cards"] == null &&
                snapshot["card_reward"] == null && snapshot["card_rewards_remaining"] == null &&
                snapshot["deck_blockers"] == null && snapshot["enchantment"] == null &&
                snapshot["selection_cards"] == null && snapshot["decision_id"] == null && snapshot["emotes"] == null,
            "Native host exposed private cards or action candidates");
        Require((int)player["hp"]! == 20 && player["current_build"]?["deck"] is JArray { Count: 2 } &&
                (bool)snapshot["restart_requested"]! && (string?)snapshot["adventure_id"] == "saved-adventure",
            "Native host lost combat, build, restart or save state");
    }
    Console.WriteLine("PASS: four seats, mixed roster, manual host, private hand, independent guest leases and chat");
}

static void OfferCard(int cost, params string[] targets)
{
    Battle.Offers = new JArray(new JObject
    {
        ["kind"] = "play_card", ["instance_id"] = "own", ["cost"] = cost, ["targets"] = new JArray(targets)
    });
}

static void RunTests(SessionFiles files, string root)
{
    string run = "test-run";
    const string session = "test-session";
    var driver = new CompanionDriver();
    var seat = new Seat(true, false);
    driver.StartSession(new(), root, session, isCompanion: true, nativeSeat: seat);
    var update = typeof(CompanionDriver).GetMethod("Update", BindingFlags.NonPublic | BindingFlags.Instance)!
        .CreateDelegate<Action>(driver);

    void Frame(float seconds = 1f)
    {
        files.Publish("host", new JObject
        {
            ["seat"] = "host", ["session_id"] = session, ["run_id"] = run, ["connected"] = true,
            ["in_battle"] = Battle.Fighting, ["battle_number"] = 1
        });
        UnityEngine.Time.realtimeSinceStartup += seconds;
        update();
    }

    JObject State() => files.Read("companion")!;
    JObject Command(string kind) => new()
    {
        ["kind"] = kind, ["run_id"] = run, ["client_id"] = "agent", ["request_id"] = Guid.NewGuid().ToString("N"),
        ["expires_ms"] = SessionFiles.Now + 3000, ["decision_id"] = State()["decision_id"]
    };

    void Send(JObject command, string expected, float seconds = 1f)
    {
        files.Publish("command", command);
        Frame(seconds);
        var ack = files.Read("ack");
        Require(ack != null && (string?)ack["request_id"] == (string?)command["request_id"]
            && (string?)ack["status"] == expected, $"Expected {expected} for {command}, got {ack}");
        Require(files.Read("command") == null, "Command still queued after receipt");
    }

    JObject Play(string card = "own")
    {
        var cmd = Command("play_card");
        cmd["instance_id"] = card;
        cmd["target_id"] = "m2";
        return cmd;
    }

    OfferCard(1, "m1", "m2");
    Frame();
    Require(!State()["actions"]!.HasValues, "Unclaimed seat exposed actions");
    Send(Command("claim_seat"), "rejected", 0.016f);
    Require((string?)files.Read("ack")!["reason"] == "restart_mcp_and_refresh_tools" &&
        State().Value<bool>("outdated_mcp") && State()["owner"]!.Type == JTokenType.Null,
        "An old MCP process must leave the seat free and request a restart");
    var claim = Command("claim_seat");
    claim["mcp_protocol"] = "act/2";
    Send(claim, "ok", 0.016f);
    Require(State()["outdated_mcp"] == null, "A fresh MCP claim did not clear the restart warning");
    var activeDecision = State()["decision_id"];
    foreach (var query in new[] { "get_piles", "get_teammates" })
    {
        var inspect = Command(query);
        inspect.Remove("decision_id");
        Send(inspect, "ok");
        var foreignQuery = Command(query);
        foreignQuery.Remove("decision_id");
        foreignQuery["client_id"] = "other-agent";
        Send(foreignQuery, "rejected");
    }
    Require(JToken.DeepEquals(activeDecision, State()["decision_id"]) && Battle.Plays.Count == 0,
        "Read-only inspection changed the play window");
    var screenshot = Command("get_screenshot");
    screenshot.Remove("decision_id");
    screenshot["in_battle"] = true;
    screenshot["battle_number"] = 1;
    screenshot["client_id"] = "other-agent";
    files.Publish("command.get_screenshot", screenshot);
    Frame();
    Require(driver.Coroutine == null, "Captured a frame for a different seat owner");
    screenshot["client_id"] = "agent";
    screenshot["request_id"] = Guid.NewGuid().ToString("N");
    var frameName = "screenshot-" + screenshot["request_id"];
    var lastAck = files.Read("ack");
    files.Publish("command.get_screenshot", screenshot);
    Frame();
    Require(driver.Coroutine?.Current is UnityEngine.WaitForEndOfFrame && files.Read(frameName) == null,
        "Screenshot did not wait for the UI to render");
    var priorSurface = UnityEngine.RenderTexture.active;
    Require(SpinWait.SpinUntil(() => driver.Coroutine!.MoveNext() &&
        driver.Coroutine.Current is UnityEngine.WaitForSecondsRealtime, 2000), "Screenshot encoder did not finish");
    var frameReply = files.Read(frameName);
    Require((string?)frameReply?["jpeg"] == Convert.ToBase64String("my-shop+confirmation"u8) &&
        (int?)frameReply["width"] == 1600 && (int?)frameReply["height"] == 900 &&
        JToken.DeepEquals(lastAck, files.Read("ack")) && JToken.DeepEquals(activeDecision, State()["decision_id"]),
        "Hidden screenshot missed the modal, changed its aspect ratio or disturbed a pending decision or receipt");
    Require(UnityEngine.RenderTexture.active == priorSurface && UnityEngine.Camera.main.targetTexture == null &&
        UnityEngine.RenderTexture.Outstanding == 0 && UnityEngine.Texture2D.Outstanding == 0,
        "Screenshot leaked a texture or left the native camera redirected");
    driver.Coroutine!.MoveNext();
    Require(files.Read(frameName) == null, "Abandoned screenshot was not removed");
    var foreign = Play();
    foreign["client_id"] = "other-agent";
    Send(foreign, "rejected");
    var foreignExpired = Play();
    foreignExpired["client_id"] = "other-agent";
    foreignExpired["expires_ms"] = SessionFiles.Now - 1;
    Send(foreignExpired, "stale");
    Require(JToken.DeepEquals(foreignExpired["decision_id"], State()["decision_id"]),
        "Another client's expired request closed our decision");
    var expired = Play();
    expired["expires_ms"] = SessionFiles.Now - 1;
    files.Publish("command", expired);
    string inbox = Path.Combine(root, "command.json");
    // Deny reading but permit deletion, so an accidental discard cannot go unnoticed.
    using (File.Open(inbox, FileMode.Open, FileAccess.Write, FileShare.Delete))
    {
        Frame();
        Require(JToken.DeepEquals(expired["decision_id"], State()["decision_id"]),
            "An unread request changed the decision");
    }
    Require(File.Exists(inbox), "A transient read lock discarded the request");
    Frame();
    var late = files.Read("ack");
    Require((string?)late?["request_id"] == (string?)expired["request_id"] &&
        (string?)late?["status"] == "stale" && !File.Exists(inbox) && Battle.Plays.Count == 0,
        "An expired request was lost or executed");
    Require(State()["decision_id"]?.Type == JTokenType.String &&
        !JToken.DeepEquals(expired["decision_id"], State()["decision_id"]) && State()["actions"]!.HasValues,
        "The owner could not act after a timed-out request with unchanged offers");
    var previous = Play();
    previous["run_id"] = "previous-run";
    Send(previous, "stale");
    Send(Play("host-card"), "rejected");
    Send(Command("choose_encounter"), "rejected");
    var smuggled = Play();
    smuggled["in_battle"] = true;
    smuggled["battle_number"] = 1;
    files.Publish("command.send_emote", smuggled);
    var chat = Command("send_message");
    chat.Remove("decision_id");
    chat["battle_number"] = 1;
    chat["in_battle"] = true;
    chat["text"] = "战斗期间不送达";
    files.Publish("command.send_message", chat);
    Frame();
    Require(files.Read("chat") == null && Battle.Plays.Count == 0 &&
        JToken.DeepEquals(State()["decision_id"], smuggled["decision_id"]),
        "A social inbox accepted battle text or executed a gameplay action");

    var emote = Command("send_emote");
    emote.Remove("decision_id");
    emote["battle_number"] = 1;
    emote["in_battle"] = true;
    emote["instance_id"] = "other-seat";
    files.Publish("command.send_emote", emote);
    Frame();
    emote["request_id"] = Guid.NewGuid().ToString("N");
    emote["instance_id"] = "wave";
    emote["client_id"] = "other-agent";
    files.Publish("command.send_emote", emote);
    Frame();
    emote["client_id"] = "agent";
    emote["request_id"] = Guid.NewGuid().ToString("N");
    emote["round"] = 1;
    files.Publish("command.send_emote", emote);
    Frame();
    Frame();
    Require(!State()["recent_emotes"]!.Any(), "A late turn-end emote leaked into a different round");
    emote["request_id"] = Guid.NewGuid().ToString("N");
    emote["round"] = State()["round"];
    var beforeEmote = State()["decision_id"];
    files.Publish("command.send_emote", emote);
    Frame();
    Frame();
    var shown = State()["recent_emotes"]!.Single();
    Require((string?)shown["name"] == "挥手" && (string?)shown["source"] == "companion" &&
        (string?)shown["character_name"] == "奈奈" && JToken.DeepEquals(beforeEmote, State()["decision_id"]) &&
        State()["messages"] == null && Battle.Plays.Count == 0, "Emote changed a battle decision or exposed chat");

    var beforeResurrection = Play();
    Battle.Interruptions++;
    Send(beforeResurrection, "stale");
    Require(Battle.Plays.Count == 0, "Played after a death and resurrection between snapshots");

    var removed = Play();
    OfferCard(1, "m1");
    Send(removed, "stale");
    Require(Battle.Plays.Count == 0, "Retargeted to the remaining enemy");
    OfferCard(1, "m1", "m2");
    Frame();
    var valid = Play();
    OfferCard(1, "m2"); // Host killed the other enemy while the command was in flight.
    Send(valid, "submitted");
    var reusedRequest = Play();
    reusedRequest["request_id"] = valid["request_id"];
    Send(reusedRequest, "stale");
    valid["request_id"] = Guid.NewGuid().ToString("N");
    Send(valid, "stale");
    Require(Battle.Plays.Count == 1 && (string?)Battle.Plays[0]["target_id"] == "m2",
        "An unrelated target change or duplicate submission changed the outcome");

    var oldCost = Play();
    OfferCard(0, "m2");
    Send(oldCost, "stale");
    Require(Battle.Plays.Count == 1, "Played after cost changed");
    Send(Play(), "submitted");
    Require(Battle.Plays.Count == 2, "Could not play a recycled instance in the next window");

    var selection = new JObject
    {
        ["kind"] = "choose_cards", ["selection_type"] = "Deck",
        ["min"] = 1, ["max"] = 1, ["instance_ids"] = new JArray("c", "d"),
        ["selected_ids"] = new JArray("a", "b")
    };
    Battle.Offers = new JArray(selection);
    Frame();
    var followUp = Command("choose_cards");
    followUp["instance_ids"] = new JArray("c");
    selection["selected_ids"] = new JArray("b", "a");
    Send(followUp, "stale");
    Require(Battle.Plays.Count == 2, "A changed manual selection order kept the old decision open");

    var protocol = new JObject
    {
        ["kind"] = "overclock", ["instance_id"] = "own", ["targets"] = new JArray("m2"),
        ["overclock_count"] = 0, ["base_hp_cost"] = 1
    };
    Battle.Offers = new JArray(protocol);
    Frame();
    Send(Play(), "rejected");
    var cheap = Play();
    cheap["kind"] = "overclock";
    protocol["overclock_count"] = 1;
    protocol["base_hp_cost"] = 4;
    Send(cheap, "stale");
    var attempt = Play();
    attempt["kind"] = "overclock";
    OfferCard(1, "m2");
    Send(attempt, "stale");
    Require(Battle.Plays.Count == 2, "A card play and a life payment were interchanged");

    Battle.Offers.Add(new JObject { ["kind"] = "use_skill", ["instance_id"] = "skill" });
    Frame();
    var skill = Command("use_skill");
    skill["instance_id"] = "skill";
    Send(skill, "submitted", 0.016f);
    Require(State()["decision_id"]?.Type == JTokenType.Null && !State()["actions"]!.HasValues,
        "The skill receipt reopened the old hand before the selection was available");
    driver.Fight.Selection = "Deck";
    Battle.Offers = new JArray(selection);
    Frame(0.016f);
    var skillSelection = State();
    Require((string?)skillSelection["selection"] == "Deck" &&
        (string?)skillSelection["actions"]!.Single()["kind"] == "choose_cards",
        $"Skill selection was not published on the next frame: {skillSelection}");

    var pick = Command("choose_cards");
    pick["instance_ids"] = new JArray("d");
    var liveChoice = Battle.Offers.Single();
    liveChoice["min"] = 0;
    liveChoice["early_finish"] = true;
    Send(pick, "submitted");
    Require((string?)Battle.Plays.Last()["instance_ids"]!.Single() == "d",
        "The exit button becoming clickable invalidated the same card choice");
    var skip = Command("choose_cards");
    skip["instance_ids"] = new JArray();
    liveChoice["min"] = 1;
    liveChoice["early_finish"] = false;
    Send(skip, "rejected");
    var previousDeck = Command("choose_cards");
    previousDeck["instance_ids"] = new JArray("c");
    driver.Fight.DeckOpenedFrame++;
    Send(previousDeck, "stale");
    Require(Battle.Plays.Count(p => (string?)p["kind"] == "choose_cards") == 1,
        "An unavailable exit or a recycled deck selector accepted an old command");

    driver.Fight.Selection = null;
    OfferCard(1, "m2");
    Frame(0.016f);
    Require((string?)State()["selection"] == "Deck", "An idle frame performed an extra poll");
    driver.Fight.NeedsRefresh = true;
    Frame(0.016f);
    Require(State()["selection"] == null && (string?)State()["actions"]!.Single()["kind"] == "play_card",
        "A native readiness signal waited for the regular poll");

    Battle.Offers = new JArray(new JObject { ["kind"] = "end_turn" });
    Frame();
    var finishTurn = Command("end_turn");
    driver.Fight.Animating = true;
    Send(finishTurn, "stale");
    Require(Battle.Plays.All(p => (string?)p["kind"] != "end_turn"),
        "Ended the turn after a new animation began in transit");
    driver.Fight.Animating = false;

    Battle.Fighting = false;
    Frame();
    var archived = files.Read("battle-1-companion");
    Require((string?)archived?["battle_id"] == $"{run}-1" && archived["events"] is JArray,
        "Battle exit did not retain the completed seat log");
    var buy = Command("buy");
    buy["instance_id"] = "item";
    buy["price"] = Adventure.Price;
    var greeting = Command("send_message");
    greeting.Remove("decision_id");
    greeting["battle_number"] = 0;
    greeting["in_battle"] = false;
    greeting["text"] = "准备好了";
    files.Publish("command.send_message", greeting);
    Frame();
    Require(files.Read("chat") == null, "Old text leaked into the next non-combat phase");
    greeting["battle_number"] = 1;
    greeting["request_id"] = Guid.NewGuid().ToString("N");
    files.Publish("command.send_message", greeting);
    Frame();
    Require((string?)files.Read("chat")?["text"] == "准备好了", "Text did not reach the host inbox");
    // Leave the delivery unacknowledged. The next game command and emote must still run.
    var nextGreeting = (JObject)greeting.DeepClone();
    nextGreeting["request_id"] = Guid.NewGuid().ToString("N");
    nextGreeting["text"] = "一起走吧";
    files.Publish("command.send_message", nextGreeting);
    emote["request_id"] = Guid.NewGuid().ToString("N");
    emote["in_battle"] = false;
    emote.Remove("round");
    files.Publish("command.send_emote", emote);
    Adventure.Price++;
    Send(buy, "stale", 0.016f);
    buy["request_id"] = Guid.NewGuid().ToString("N");
    buy["decision_id"] = State()["decision_id"];
    Send(buy, "stale"); // A fresh decision still requires the current price.
    buy["request_id"] = Guid.NewGuid().ToString("N");
    buy["decision_id"] = State()["decision_id"];
    buy["price"] = Adventure.Price;
    Send(buy, "submitted");
    Require(State()["recent_emotes"]!.Count() == 2 &&
        JToken.DeepEquals(files.Read("chat")?["request_id"], greeting["request_id"]),
        "Pending chat was overwritten or blocked an emote or purchase");
    files.Publish("delivered", new JObject { ["request_id"] = greeting["request_id"], ["status"] = "ok" });
    Frame();
    Require(JToken.DeepEquals(files.Read("chat")?["request_id"], nextGreeting["request_id"]) &&
        JToken.DeepEquals(files.Read("ack")?["request_id"], buy["request_id"]),
        "The next text was lost or replaced the purchase receipt");
    Send(buy, "stale");
    Require(Adventure.Purchases == 1, "Charged for a stale or duplicate purchase");
    Adventure.AtSettlement = true;
    driver.Fight.Result = "win";
    Frame();
    Require((string?)State()["outcome"] == "unknown", "A prior chest victory counted as a finished run");
    driver.Fight.FinalEncounter = true;
    driver.Fight.Result = "escaped";
    Frame();
    Require((string?)State()["outcome"] == "escaped", "Final escape was credited as a victory");
    driver.Fight.Result = "win";
    Frame();
    Require((string?)State()["outcome"] == "win", "Final encounter victory not reported");
    files.Publish("host.finish", new JObject { ["run_id"] = "previous" });
    var finish = Command("finish_run");
    finish["instance_id"] = "exit";
    Send(finish, "submitted");
    Frame();
    Require((bool?)State()["settlement_ready"] == true && !State()["actions"]!.HasValues &&
        (string?)files.Read("companion.finish")?["run_id"] == run && Adventure.Returns == 0,
        "Returned before the other model confirmed this run");
    Send(Command("release_seat"), "ok");
    Require(!State()["actions"]!.HasValues, "Released seat still advertises actions");
    files.Publish("host.finish", new JObject { ["run_id"] = run });
    Frame();
    Frame();
    Require(Adventure.Returns == 1, "Native return did not fire exactly once");
    Adventure.AtSettlement = false;
    Console.WriteLine("PASS: separate confirmations before leaving the final settlement");
    Console.WriteLine("PASS: seat permissions, target changes, one-shot commands, card cost and shop price");

    void ClaimMap()
    {
        driver.Journey.Map = new object();
        Frame();
        var reclaim = Command("claim_seat");
        reclaim["mcp_protocol"] = "act/2";
        Send(reclaim, "ok");
        Require((string?)State()["actions"]!.Single()["kind"] == "map_ready",
            "A previous map blocked the new session");
    }

    var journey = driver.Journey;
    ClaimMap();
    journey.ClickNext = () =>
    {
        journey.MapReady.Confirm(journey.Map!);
        journey.MapReady.Requested(); // The after-hook runs after a synchronous confirmation.
        journey.Map = null;
    };
    Send(Command("map_ready"), "submitted");
    Require((string?)State()["phase"] == "shop", "A synchronous confirmation left the map pending");
    journey.Map = new object();
    Frame();
    journey.ClickNext = () => { }; // TryContinue returned before RequestNextMap.
    Send(Command("map_ready"), "stale");
    Require(State()["waiting_for_team"] == null && State()["actions"]!.HasValues,
        "A skipped click was mistaken for a request");
    int requests = 0;
    journey.ClickNext = () =>
    {
        requests++;
        journey.MapReady.Requested();
    };
    var map = journey.Map!;
    var ready = Command("map_ready");
    Send(ready, "submitted");
    ready["request_id"] = Guid.NewGuid().ToString("N");
    Send(ready, "stale");
    journey.Map = null;
    journey.MapReady.Confirm(new object());
    Frame(30);
    Require(requests == 1 && State().Value<bool>("waiting_for_team") && !State()["actions"]!.HasValues &&
        State()["decision_id"]!.Type == JTokenType.Null, "A timeout, another window or a retry bypassed map confirmation");
    journey.MapReady.Confirm(map);
    Frame();
    Require((string?)State()["owner"] == "agent" && (string?)State()["actions"]!.Single()["kind"] == "buy",
        "The delayed map confirmation did not unlock the next panel for the same owner");

    journey.Map = new object();
    Frame();
    Send(Command("map_ready"), "submitted");
    seat.Connected = false;
    Frame();
    seat.Connected = true;
    ClaimMap();
    Send(Command("map_ready"), "submitted");
    var previousMap = journey.Map!;
    run = "new-run";
    ClaimMap();
    Send(Command("map_ready"), "submitted");
    journey.MapReady.Confirm(previousMap);
    Frame();
    Require(State().Value<bool>("waiting_for_team"), "A previous run confirmed a new map request");
    Console.WriteLine("PASS: guarded, delayed and one-shot map readiness across disconnects and run changes");
}

static void HostDebug(SessionFiles files, string root)
{
    OfferCard(0, "m2");
    const string session = "debug";
    var host = new CompanionDriver();
    host.StartSession(new(), root, session, isCompanion: false);
    var update = typeof(CompanionDriver).GetMethod("Update", BindingFlags.NonPublic | BindingFlags.Instance)!
        .CreateDelegate<Action>(host);
    JObject Frame()
    {
        UnityEngine.Time.realtimeSinceStartup++;
        update();
        return files.Read("host")!;
    }
    var state = Frame();
    string run = (string)state["run_id"]!;
    var peer = new JObject
    {
        ["session_id"] = session, ["run_id"] = run, ["connected"] = true, ["seat"] = "companion",
        ["in_battle"] = false, ["battle_number"] = 0
    };
    files.Publish("companion", peer);
    JObject Send(string kind, string status, JObject? data = null)
    {
        var request = data ?? new JObject();
        request["kind"] = kind;
        if (kind == "claim_seat") request["mcp_protocol"] = "act/2";
        request["client_id"] = "test-host";
        request["request_id"] = Guid.NewGuid().ToString("N");
        request["run_id"] = run;
        request["expires_ms"] = SessionFiles.Now + 3000;
        files.Publish("host.request", request);
        JObject next = Frame();
        var ack = files.Read("host.response")!;
        Require((string?)ack["status"] == status && JToken.DeepEquals(ack["request_id"], request["request_id"]),
            $"Host {kind} expected {status}, got {ack}");
        return next;
    }
    JObject SendText(string text)
    {
        files.Publish("host.request.send_message", new JObject
        {
            ["kind"] = "send_message", ["text"] = text, ["client_id"] = "test-host",
            ["request_id"] = Guid.NewGuid().ToString("N"), ["run_id"] = run,
            ["expires_ms"] = SessionFiles.Now + 3000, ["battle_number"] = state["battle_number"],
            ["in_battle"] = state["in_battle"]
        });
        Frame();
        return Frame();
    }
    Require(!(bool)state["debug_control"]!, "Host must be manual by default");
    Send("claim_seat", "rejected");
    host.PressControlButton();
    state = Send("claim_seat", "ok");
    Require((bool)state["debug_control"]! && state["decision_id"]!.Type == JTokenType.String,
        "Host did not receive its own action window");
    var heartbeat = new JObject { ["run_id"] = run, ["client_id"] = "test-host" };
    var heartbeatPath = Path.Combine(root, "host.heartbeat.json");
    var peerPath = Path.Combine(root, "companion.json");
    files.Publish("host.heartbeat", heartbeat);
    var initialWindow = Frame()["decision_id"];
    if (OperatingSystem.IsWindows())
    {
        // A reader holding the old snapshot without delete sharing can block a
        // single publication. The following fresh snapshot must keep the seat.
        using (File.Open(Path.Combine(root, "host.json"), FileMode.Open, FileAccess.Read, FileShare.ReadWrite))
            Frame();
        var recovered = Frame();
        Require((string?)recovered["owner"] == "test-host" && JToken.DeepEquals(initialWindow, recovered["decision_id"]),
            "A blocked snapshot replacement revoked a live seat or changed its action");
    }
    using (File.Open(peerPath, FileMode.Open, FileAccess.Read, FileShare.None))
    {
        state = SendText("不可送达");
        Require((string?)state["owner"] == "test-host" && !state["actions"]!.HasValues &&
            state["messages"] == null, "A locked peer file revoked control or allowed interaction");
    }
    state = Frame();
    Require(JToken.DeepEquals(initialWindow, state["decision_id"]) && !state["messages"]!.HasValues,
        "A transient peer lock discarded the decision or queued chat for later");
    using (File.Open(Path.Combine(root, "host.json"), FileMode.Open, FileAccess.Read, FileShare.None))
    {
        UnityEngine.Time.realtimeSinceStartup++;
        update();
    }
    Require((string?)Frame()["owner"] == "test-host", "Blocked snapshot publication revoked control");
    peer["owner"] = "test-companion";
    peer["player"] = new JObject { ["character_name"] = "阿米莉娅" };
    files.Publish("companion", peer);
    files.Publish("chat", new JObject
    {
        ["run_id"] = run, ["request_id"] = "greeting", ["client_id"] = "test-companion",
        ["expires_ms"] = SessionFiles.Now + 3000, ["battle_number"] = 0, ["text"] = "我来补盾。"
    });
    Frame();
    state = Frame();
    Require((string?)state["messages"]![0]!["source"] == "companion" &&
        (string?)state["messages"]![0]!["character_name"] == "阿米莉娅" && !host.ChatVisible,
        "An incoming message opened the conversation over the player's current screen");
    state = SendText("我负责前排");
    Require((string?)state["messages"]![1]!["source"] == "host" &&
        (string?)state["messages"]![1]!["character_name"] == "奈奈" &&
        (bool?)state["messages"]![1]!["manual_input"] == false && !host.ChatVisible,
        "The host MCP should send as host without opening a panel over game controls");
    Battle.Waiting = true;
    state = SendText("进战中");
    Require((bool)state["in_battle"]! && !state["actions"]!.HasValues && state["messages"] == null,
        "Joining a fight exposed actions or chat");
    Battle.Waiting = false;
    state = Frame();
    Require((int)state["battle_number"]! == 0 && state["messages"]!.Count() == 2 && files.Read("battle-0-host") == null,
        "A cancelled event fight advanced the counter, archived a phantom battle or blocked chat");
    host.Draft = "未发送";
    Battle.Waiting = true;
    Frame();
    Battle.Waiting = false;
    Battle.Fighting = true;
    peer["in_battle"] = true;
    peer["battle_number"] = 1;
    files.Publish("companion", peer);
    state = SendText("战斗中");
    Require((int)state["battle_number"]! == 1 && !host.ChatVisible && host.Draft == "" &&
        state["messages"] == null, "Battle count or chat after joining is wrong");
    var play = new JObject { ["decision_id"] = state["decision_id"], ["instance_id"] = "own", ["target_id"] = "m2" };
    int before = Battle.Plays.Count;
    using (File.Open(heartbeatPath, FileMode.Open, FileAccess.Read, FileShare.None))
    {
        state = Send("play_card", "stale", play);
        Require((string?)state["owner"] == "test-host" && !state["actions"]!.HasValues &&
            Battle.Plays.Count == before, "A locked heartbeat revoked control or allowed a card play");
    }
    state = Frame();
    Require(state["actions"]!.HasValues && !JToken.DeepEquals(state["decision_id"], play["decision_id"]),
        "A spent decision survived a blocked submission");
    play["decision_id"] = state["decision_id"];
    Send("play_card", "submitted", play);
    state = Frame();
    play["decision_id"] = state["decision_id"];
    host.PressControlButton();
    state = Send("play_card", "rejected", play);
    Require(Battle.Plays.Count == before + 1 && !state["actions"]!.HasValues, "Takeover failed to block pending play");
    host.PressControlButton();
    Send("claim_seat", "ok");
    Send("play_card", "stale", play);
    Require(Battle.Plays.Count == before + 1, "Previous controller's play survived a takeover");
    Console.WriteLine("PASS: host opt-in, chat cutoff, takeover and stale host command");

    // Only one second of this heartbeat remains. Losing access must not start
    // another five-second grace period from the last read.
    File.SetLastWriteTimeUtc(heartbeatPath, DateTime.UtcNow.AddSeconds(-4));
    Require((string?)Frame()["owner"] == "test-host", "Released a fresh heartbeat");
    File.Delete(heartbeatPath);
    Require((string?)Frame()["owner"] == "test-host", "Missing heartbeat immediately dropped the seat");
    Thread.Sleep(1100);
    Require((string?)Frame()["owner"] == null, "An unreadable heartbeat extended the original lease");
    Send("claim_seat", "ok");
    files.Publish("host.heartbeat", heartbeat);
    Frame();
    File.SetLastWriteTimeUtc(peerPath, DateTime.UtcNow.AddSeconds(-6));
    Require((string?)Frame()["owner"] == null, "Expired peer snapshot was still trusted");
    files.Publish("companion", peer);
    Send("claim_seat", "ok");
    peer["connected"] = false;
    files.Publish("companion", peer);
    Require((string?)Frame()["owner"] == null, "Explicit disconnect retained control");
    Console.WriteLine("PASS: transient snapshot locks, original lease deadline and explicit disconnect");
}

static void ResumeAdventure(SessionFiles files, string root)
{
    Battle.Fighting = false;
    BuildSnapshot.SaveKeyForTest = "Normal1/date/career-a";
    CompanionDriver driver = null!;
    Action update = null!;
    JObject peer = null!;
    JObject Frame()
    {
        if (peer != null) files.Publish("companion", peer);
        UnityEngine.Time.realtimeSinceStartup++;
        update();
        return files.Read("host")!;
    }
    JObject Open(int battles)
    {
        driver = new CompanionDriver();
        string session = Guid.NewGuid().ToString("N");
        driver.StartSession(new(), root, session, isCompanion: false);
        update = typeof(CompanionDriver).GetMethod("Update", BindingFlags.NonPublic | BindingFlags.Instance)!
            .CreateDelegate<Action>(driver);
        var state = Frame();
        peer = new JObject
        {
            ["run_id"] = state["run_id"], ["session_id"] = session, ["connected"] = true,
            ["battle_number"] = battles, ["in_battle"] = false, ["owner"] = "peer"
        };
        return Frame();
    }
    var first = Open(0);
    files.Publish("chat", new JObject
    {
        ["run_id"] = first["run_id"], ["request_id"] = "plan", ["client_id"] = "peer",
        ["expires_ms"] = SessionFiles.Now + 3000, ["battle_number"] = 0, ["text"] = "先看装备"
    });
    Frame();
    Battle.Fighting = true;
    Frame();
    driver.Fight.Previous = new JArray(new JObject { ["seq"] = 1, ["round"] = 3 });
    Battle.StartCount++;
    Frame();
    Require((int?)files.Read("battle-1-host")?["events"]?[0]?["round"] == 3,
        "A restart lost the battle before the vote");
    driver.Fight.History.Add(new JObject
    {
        ["seq"] = 1, ["round"] = 2, ["event"] = "battle_result", ["outcome"] = "win"
    });
    Battle.Fighting = false;
    Frame();
    var resumed = Open(2);
    Require((string?)first["run_id"] != (string?)resumed["run_id"] &&
        (string?)first["adventure_id"] == (string?)resumed["adventure_id"] &&
        (string?)resumed["messages"]?[0]?["text"] == "先看装备" &&
        (int?)resumed["events"]?[0]?["round"] == 2 && (string?)resumed["battle_outcome"] == "win" &&
        resumed["owner"]!.Type == JTokenType.Null,
        "Resuming must preserve delivered chat and completed battles, never authority");
    Battle.Fighting = true;
    var next = Frame();
    Require((int)next["battle_number"]! == 3 && next["messages"] == null && next["events"] == null &&
        next["battle_outcome"] == null,
        "A new fight retained restored events or reset the battle counter");
    Battle.Fighting = false;
    BuildSnapshot.SaveKeyForTest = "Normal1/date/career-b";
    var fresh = Open(0);
    Require(!fresh["messages"]!.HasValues && fresh["events"] == null && (int)fresh["battle_number"]! == 0,
        "Another character instance inherited a different adventure");
    Console.WriteLine("PASS: restart without an idle frame, continued adventure and fresh save isolation");
}

static void LockedJournal(SessionFiles files, string root)
{
    const string session = "locked-session";
    BuildSnapshot.SaveKeyForTest = "Normal2/date/career";
    Battle.Fighting = false;
    var journal = new JObject
    {
        ["save_key"] = BuildSnapshot.SaveKeyForTest, ["adventure_id"] = "saved", ["completed"] = 2,
        ["messages"] = new JArray(new JObject { ["seq"] = 1, ["source"] = "host", ["text"] = "出发" })
    };
    files.Publish("journal", journal);
    files.Publish("battle-2-host", new JObject
    {
        ["battle_id"] = "saved-2", ["seat"] = "host", ["events"] = new JArray(
            new JObject { ["seq"] = 1, ["event"] = "battle_result", ["outcome"] = "escaped" },
            new JObject { ["seq"] = 2, ["event"] = "visible_change" })
    });

    Func<JObject> Start(bool companion)
    {
        var driver = new CompanionDriver();
        driver.StartSession(new(), root, session, companion);
        var update = typeof(CompanionDriver).GetMethod("Update", BindingFlags.NonPublic | BindingFlags.Instance)!
            .CreateDelegate<Action>(driver);
        return () =>
        {
            UnityEngine.Time.realtimeSinceStartup++;
            update();
            return files.Read(companion ? "companion" : "host")!;
        };
    }

    var host = Start(false);
    using (File.Open(Path.Combine(root, "journal.json"), FileMode.Open, FileAccess.Read, FileShare.None))
        Require(host()["adventure_id"] == null, "A read lock was treated as a missing journal");
    using (File.Open(Path.Combine(root, "battle-2-host.json"), FileMode.Open, FileAccess.Read, FileShare.None))
        Require(host()["adventure_id"] == null, "An unreadable final archive was skipped permanently");
    Require(JToken.DeepEquals(files.Read("journal"), journal), "A locked journal was overwritten");
    var restored = host();
    Require((string?)restored["battle_id"] == "saved-2" && (string?)restored["battle_outcome"] == "escaped" &&
        restored["events"]!.Count() == 2, "The last battle did not return after the locks cleared");

    Battle.Fighting = true;
    host();
    files.Publish("battle-3-host", new JObject { ["battle_id"] = "old-3" });
    Battle.Fighting = false;
    using (File.Open(Path.Combine(root, "battle-3-host.json"), FileMode.Open, FileAccess.Read, FileShare.None))
    {
        host();
        Require((int?)files.Read("journal")?["completed"] == 2, "Journal advanced before the archive was written");
    }
    host();
    Require((string?)files.Read("battle-3-host")?["battle_id"] == "saved-3" &&
        (int?)files.Read("journal")?["completed"] == 3, "A temporary write lock lost the battle");

    // The companion can enter combat while waiting for the host to publish its save identity.
    var late = (JObject)restored.DeepClone();
    late.Remove("adventure_id");
    late.Remove("resumed_battles");
    files.Publish("host", late);
    var companion = Start(true);
    Battle.Fighting = true;
    var waiting = companion();
    Require((int?)waiting["battle_number"] == 0 && waiting["battle_id"]?.Type == JTokenType.Null,
        "An unbound companion published a provisional battle number");
    Battle.Fighting = false;
    companion();
    Battle.Fighting = true;
    Battle.StartCount++;
    companion();
    files.Publish("host", restored);
    var bound = companion();
    Require((string?)bound["battle_id"] == "saved-4" && bound["battle_outcome"] == null &&
        (string?)files.Read("battle-3-companion")?["battle_id"] == "saved-3",
        "Late binding replaced a running battle or lost the one completed while waiting");
    Battle.Fighting = false;
    BuildSnapshot.SaveKeyForTest = null;
    Console.WriteLine("PASS: locked journal, last archive and delayed companion binding");
}

static void Require(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}
