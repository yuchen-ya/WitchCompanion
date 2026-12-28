using System.Collections.Generic;

namespace WitchCompanion;

// ScriptExecutor is excluded from mod hooks. Its deck helpers yield to the next
// UniTask Update before checking the source, even when no dialog will open.
internal sealed class BattleDeckSelection
{
    private int? requestedFrame;
    internal bool Pending => requestedFrame.HasValue;

    internal void Observe(IDictionary<string, string> data, int frame)
    {
        if (data.TryGetValue("UseScript", out var script) &&
            (script.Contains("CopyCardWare(") || script.Contains("PackToDeckAction(") ||
             script.Contains("WarpAddCardByDeck(") || script.Contains("OutFightSelectCardToAction(")))
            requestedFrame = frame;
    }

    internal void Clear() => requestedFrame = null;

    internal bool Waiting(int frame, bool busy)
    {
        // UniTask Update runs before the driver's next Update. An empty or
        // cancelled request has already released deckUiSelectBusy by then.
        if (frame != requestedFrame && !busy) Clear();
        return Pending;
    }
}
