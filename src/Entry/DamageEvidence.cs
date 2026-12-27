using System.Collections.Generic;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

internal sealed class DamageEvidence
{
    private sealed class Application(object invocation, object target, object? source, bool convertedToHealing)
    {
        internal readonly object Invocation = invocation;
        internal readonly object Target = target;
        internal readonly object? Source = source;
        internal readonly bool ConvertedToHealing = convertedToHealing;
        internal int Amount;
    }

    private readonly Stack<Application> applying = new();

    internal void Begin(object invocation, object target, object? source, bool convertedToHealing) =>
        applying.Push(new Application(invocation, target, source, convertedToHealing));

    internal void Show(object target, object? source, int amount)
    {
        // A Hurt or HpChange callback can apply another hit before this hit displays.
        if (applying.TryPeek(out var application) && ReferenceEquals(application.Target, target) &&
            ReferenceEquals(application.Source, source))
            application.Amount = amount;
    }

    internal int Finish(object invocation)
    {
        // A throwing native hit has no success hook and is never logged.
        while (applying.TryPop(out var application))
            if (ReferenceEquals(application.Invocation, invocation))
                return application.ConvertedToHealing ? 0 : application.Amount;
        return 0;
    }

    internal void Clear() => applying.Clear();

    internal static JObject Applied(string target, string? source, string? effect, string damageType, int amount) =>
        Hit("damage", "ApplyDamage", target, source,
            string.IsNullOrEmpty(source) ? null : effect?.Replace("*", ""), damageType, amount);

    internal static JObject Replayed(string target, string? source, string damageType, int amount) =>
        Hit("hit_display", "DamageText", target, source, null, damageType, amount);

    private static JObject Hit(string kind, string evidence, string target, string? source, string? effect,
        string damageType, int amount) => new()
    {
        ["event"] = kind, ["evidence"] = evidence, ["target_id"] = target,
        ["source_id"] = string.IsNullOrEmpty(source) ? "unknown" : source,
        ["effect_id"] = string.IsNullOrEmpty(effect) ? "unknown" : effect,
        ["damage_type"] = damageType, ["amount"] = amount
    };
}
