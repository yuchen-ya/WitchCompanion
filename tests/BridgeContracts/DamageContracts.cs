using WitchCompanion;

internal static class DamageContracts
{
    internal static void Run()
    {
        var damage = new DamageEvidence();
        var enemy = new object();
        var firstPlayer = new object();
        var secondPlayer = new object();
        var strike = new object();
        var retaliation = new object();

        damage.Begin(strike, enemy, firstPlayer, convertedToHealing: false);
        damage.Begin(retaliation, enemy, secondPlayer, convertedToHealing: false);
        damage.Show(enemy, secondPlayer, 3);
        int retaliationAmount = damage.Finish(retaliation);
        damage.Show(enemy, secondPlayer, 100);
        damage.Show(enemy, firstPlayer, 19);
        int strikeAmount = damage.Finish(strike);
        Check(retaliationAmount == 3 && strikeAmount == 19, "Nested hits mixed independent display amounts");
        Check(damage.Finish(strike) == 0, "One native hit produced more than one damage event");

        // A later callback can use the same effect and target without inheriting any earlier damage.
        var delayedStrike = new object();
        damage.Begin(delayedStrike, enemy, firstPlayer, convertedToHealing: false);
        damage.Show(enemy, secondPlayer, 25);
        Check(damage.Finish(delayedStrike) == 0, "A display from another unit established a damage amount");
        damage.Begin(delayedStrike, enemy, firstPlayer, convertedToHealing: false);
        damage.Show(enemy, firstPlayer, 7);
        Check(damage.Finish(delayedStrike) == 7, "A later hit inherited a previous result");

        var revive = new object();
        damage.Begin(revive, secondPlayer, firstPlayer, convertedToHealing: true);
        damage.Show(secondPlayer, firstPlayer, 20);
        Check(damage.Finish(revive) == 0, "A hit converted into revival healing was reported as damage");

        var applied = DamageEvidence.Applied("enemy", "seat2", "relic_*4", "True", strikeAmount);
        Check((string?)applied["event"] == "damage" && (string?)applied["evidence"] == "ApplyDamage" &&
            (string?)applied["target_id"] == "enemy" && (string?)applied["source_id"] == "seat2" &&
            (string?)applied["effect_id"] == "relic_4" && (string?)applied["damage_type"] == "True" &&
            (int?)applied["amount"] == 19,
            "Native damage omitted or changed its resolved source, effect, target or amount");
        var hidden = DamageEvidence.Applied("enemy", null, "relic_4", "True", 5);
        Check((string?)hidden["source_id"] == "unknown" && (string?)hidden["effect_id"] == "unknown",
            "A hidden source disclosed its triggering effect");
        var replay = DamageEvidence.Replayed("enemy", "seat3", "Normal", retaliationAmount);
        Check((string?)replay["event"] == "hit_display" && (string?)replay["evidence"] == "DamageText" &&
            (string?)replay["target_id"] == "enemy" && (string?)replay["source_id"] == "seat3" &&
            (string?)replay["effect_id"] == "unknown" && (int?)replay["amount"] == 3,
            "A remote display advertised a damage effect the native packet does not contain");
        Check((string?)DamageEvidence.Replayed("enemy", null, "Dot", 3)["source_id"] == "unknown",
            "A remote display exposed a source that was not visible");

        Console.WriteLine("Native damage evidence, chained hits and remote display passed");
    }

    private static void Check(bool condition, string message)
    {
        if (!condition) throw new InvalidOperationException(message);
    }
}
