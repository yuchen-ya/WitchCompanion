using System;
using System.Collections.Generic;
using System.Reflection;
using ButtonManager = Michsky.MUIP.ButtonManager;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using Witch.Mod;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed class Emotes
{
    private static readonly FieldInfo LastClick = typeof(EmojiPanelUI).GetField("LastClickTime",
        BindingFlags.Instance | BindingFlags.NonPublic)!;
    private readonly List<RaycastResult> hits = new();

    internal void Install(ModConfig config, Action<string, string> shown)
    {
        // The manager schedules delivery. Only the bubble confirms that it reached the screen.
        config.AddMethodHookAfter(typeof(DialogueBox), nameof(DialogueBox.ShowEmoji), context =>
            shown((string)context.Arguments[0], ((GifAsset)context.Arguments[1]).name));
    }

    private bool Reachable(EmojiPanelUI panel)
    {
        if (!panel.isActiveAndEnabled || Time.time - (float)LastClick.GetValue(panel)! < 1f) return false;
        var toggle = panel.transform.Find("Button").GetComponent<SwitchButton>();
        if (!toggle.isActiveAndEnabled || !toggle.interactable) return false;

        // A modal window can cover an otherwise active panel. Test the launcher without clicking it.
        var rect = (RectTransform)toggle.transform;
        var raycaster = toggle.GetComponentInParent<GraphicRaycaster>();
        if (raycaster == null || !raycaster.isActiveAndEnabled) return false;
        var pointer = new PointerEventData(EventSystem.current)
        {
            position = RectTransformUtility.WorldToScreenPoint(raycaster.eventCamera, rect.TransformPoint(rect.rect.center))
        };
        EventSystem.current.RaycastAll(pointer, hits);
        return hits.Count > 0 && hits[0].gameObject.transform.IsChildOf(panel.transform);
    }

    private IEnumerable<(EmojiPanelUI Panel, string Id, GifAsset Gif)> Available()
    {
        var player = PlayerManager.Instance;
        if (player == null || !player.isLocalPlayer || string.IsNullOrEmpty(player.PlayerId) ||
            EventSystem.current == null || !EventSystem.current.isActiveAndEnabled ||
            UIManager.Instance.InputObj != null || UIManager.Instance.WindowObj != null ||
            !Singleton<DialogueManager>.Instance.Identity.TryGetValue(player.PlayerId, out var actor) ||
            actor == null || !actor.activeInHierarchy) yield break;

        var panel = UnityEngine.Object.FindFirstObjectByType<EmojiPanelUI>();
        if (panel == null || !Reachable(panel)) yield break;
        // OnEnable builds the real career-specific buttons even while the picker is folded.
        foreach (Transform item in panel.EmojiPrefab.parent)
        {
            if (item == panel.EmojiPrefab || !item.gameObject.activeSelf) continue;
            var button = item.GetComponent<ButtonManager>();
            if (!button.enabled || !button.isInteractable) continue;
            var gif = item.Find("Icon").GetComponent<UIAnimation>().GifAsset;
            if (gif != null && !string.IsNullOrWhiteSpace(gif.gifPath))
                yield return (panel, item.GetInstanceID().ToString(), gif);
        }
    }

    internal void Capture(JArray offers)
    {
        foreach (var option in Available())
            offers.Add(new JObject
            {
                ["kind"] = "send_emote", ["instance_id"] = option.Id, ["name"] = option.Gif.name
            });
    }

    internal bool Send(string id)
    {
        foreach (var option in Available())
        {
            if (option.Id != id) continue;
            option.Panel.ShowEmoji(option.Gif);
            return (float)LastClick.GetValue(option.Panel)! == Time.time;
        }
        return false;
    }
}
