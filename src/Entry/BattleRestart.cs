using ButtonManager = Michsky.MUIP.ButtonManager;
using ModalWindowManager = Michsky.MUIP.ModalWindowManager;
using Newtonsoft.Json.Linq;
using Witch.Mod;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class Battle
{
    private FightUI? restartVote;

    private void InstallRestart(ModConfig config)
    {
        // Awake also sets IsReset. Only the native confirmation callback records a vote.
        // PlayerTurn can clear IsReset before the other player has answered.
        config.AddMethodHookAfter(typeof(FightUI), nameof(FightUI.FightAgainBtn), context =>
        {
            if (FightUI.IsReset) restartVote = (FightUI)context.Target;
        });
    }

    private ButtonManager? RestartButton(FightUI screen)
    {
        if (restartVote == screen || FightUI.IsReset || Blocked() || UIManager.Instance.WindowObj != null ||
            UIManager.Instance.GetUI<DeckUI>("DeckUI") is { isActiveAndEnabled: true })
            return null;
        var button = screen.FightAgain.GetComponent<ButtonManager>();
        return button.isActiveAndEnabled && button.isInteractable ? button : null;
    }

    internal void CaptureRestart(JObject state, JObject? peer, JArray actions)
    {
        var screen = Screen;
        if (screen == null || !screen.isActiveAndEnabled || !screen.started || Joining ||
            FightManager.Instance == null || FightManager.Instance.fightType is not
                (FightType.Player or FightType.OtherTurn or FightType.Partner or FightType.Enemy)) return;

        // The original vote stops the local fight coroutines while the visible
        // hand can still offer clicks. Leave the player's native UI alone.
        if (restartVote == screen)
        {
            actions.Clear();
            if ((string?)state["seat"] == "host") state["restart_requested"] = true;
            return;
        }
        if ((string?)state["seat"] != "companion") return;
        if (peer == null || (string?)peer["seat"] != "host" || peer["restart_requested"] is not JValue { Value: true } ||
            !peer.Value<bool>("connected") || !peer.Value<bool>("in_battle") ||
            (string?)peer["run_id"] != (string?)state["run_id"] ||
            state["battle_id"]?.Type != JTokenType.String || !JToken.DeepEquals(state["battle_id"], peer["battle_id"]) ||
            RestartButton(screen) == null) return;

        actions.Add(new JObject { ["kind"] = "consent_restart" });
    }

    private string ConsentRestart()
    {
        // DecisionWindow matched a fresh host request in this same frame.
        var screen = Screen;
        if (screen == null || PlayerManager.Instance.isServer || RestartButton(screen) is not { } button)
            return "stale";
        button.onClick.Invoke();
        var window = UIManager.Instance.WindowObj;
        if (window == null || window.GetComponent<ModalWindowManager>() is not
            { isOn: true, confirmButton: { isActiveAndEnabled: true, isInteractable: true } confirm })
            return "unconfirmed";
        confirm.onClick.Invoke();
        return restartVote == screen ? "submitted" : "unconfirmed";
    }
}
