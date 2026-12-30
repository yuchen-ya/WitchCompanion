using WitchCompanion;

internal static class PrivateStockContracts
{
    internal static void Run()
    {
        var card = new Dictionary<string, string>
        {
            ["Id"] = "SpellCard_15", ["Name"] = "法术", ["Icon"] = "Icon/Card/法术",
            ["Rarity"] = "3", ["Type"] = "", ["Expend"] = "0", ["PackBelong"] = "cardpack_18"
        };
        Check(PrivateStock.Eligible(card, true, false, false), "An ordinary zero-cost card in another pack was omitted");
        foreach (string id in new[] { "careercard_9", "SpellCard_18", "SpellCard_16", "SpellCard_19" })
            Check(!PrivateStock.CanKeep(id, true, true, false) &&
                !PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Id"] = id }, true, true, false),
                $"{id} could be carried from a legacy inventory or the virtual vault");
        Check(!PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Id"] = "careercard_1" }, true, false, false) &&
            !PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Id"] = "nocard_1" }, true, false, false),
            "A career skill or generated card entered the vault");
        Check(!PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Tag"] = "Retain,Eternal" }, true, false, false) &&
            !PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Expend"] = "" }, true, false, false),
            "An eternal card or a row with no usable cost entered the vault");
        Check(PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Id"] = "card_1" }, true, true, false),
            "A native starter card was omitted because it never drops randomly");

        var targets = PrivateStock.PermanentEvolutionTargets([
            new Dictionary<string, string> { ["Evolve"] = "shadowcard_*7", ["EvolveValue"] = "90" },
            new Dictionary<string, string> { ["Evolve"] = "shadowcard_8", ["EvolveValue"] = "0" }
        ]);
        Check(targets.SetEquals(["shadowcard_7"]) &&
            PrivateStock.Eligible(new Dictionary<string, string>(card) { ["Id"] = "shadowcard_7" }, true, true,
                targets.Contains("shadowcard_7")),
            "A permanent evolution was omitted or a disabled evolution was accepted");

        var relic = new Dictionary<string, string>
        {
            ["Id"] = "relic_24", ["Name"] = "遗物", ["Icon"] = "Icon/Relic/遗物", ["Rarity"] = "4"
        };
        Check(PrivateStock.Eligible(relic, false, true, false), "A relic sold directly to the vault was omitted");
        Check(PrivateStock.CanKeep("CrowdFundingRelic_13", false, true, false) &&
            !PrivateStock.CanKeep("relic_23", false, true, false) &&
            !PrivateStock.Eligible(new Dictionary<string, string>(relic) { ["Id"] = "CrowdFundingRelic_29" }, false, true, false),
            "A fixed relic was blocked or an unavailable or self-replacing relic could be carried");
        Check(!PrivateStock.Eligible(new Dictionary<string, string>(relic) { ["Rarity"] = "7" }, false, false, false),
            "An item with a nonstandard reward rarity entered the vault");
        Console.WriteLine("Private stock eligibility passed");
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
