using TMPro;
using UnityEngine;
using UnityEngine.InputSystem;
using UnityEngine.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class CompanionDriver
{
    private static readonly Color Gold = new Color32(244, 219, 158, 255);
    private static readonly Color Ivory = new Color32(255, 247, 223, 255);
    private static readonly Color Lilac = new Color32(204, 186, 255, 255);
    private static readonly Color Brass = new Color32(165, 133, 87, 200);
    private const float LogHeight = 266;
    private RectTransform dock = null!, panel = null!, content = null!, preview = null!;
    private TMP_InputField input = null!;
    private TMP_Text tabLabel = null!, controlLabel = null!, previewText = null!, greeting = null!;
    private TMP_Text heading = null!, hint = null!;
    private string character = "";
    private ScrollRect transcript = null!;
    private int rendered, notified, unread;
    private float logSize, previewUntil;
    private bool focusNextFrame;
    private string? displayRun;

    private void OnGUI()
    {
        if (seat == null || connected) return;
        var matrix = GUI.matrix;
        float scale = Mathf.Max(1f, Screen.width / 1280f);
        GUI.matrix = Matrix4x4.Scale(new Vector3(scale, scale, 1));
        try { seat.Draw(); }
        finally { GUI.matrix = matrix; }
    }

    private void LateUpdate()
    {
        if (!connected)
        {
            if (dock != null && dock.gameObject.activeSelf)
            {
                if (!companion) CloseChat();
                dock.gameObject.SetActive(false);
            }
            return;
        }
        if (dock == null) CreateDock();
        if (!dock!.gameObject.activeSelf) dock.gameObject.SetActive(true);
        if (companion)
        {
            controlLabel.text = manual ? "交还队友" : "手动接管";
            return;
        }
        if (displayRun != run)
        {
            displayRun = run;
            character = "";
            foreach (Transform row in content) Destroy(row.gameObject);
            rendered = notified = unread = 0;
            logSize = previewUntil = 0;
            input.SetTextWithoutNotify("");
        }

        bool available = chatAllowed && !battle.Active;
        tabLabel.transform.parent.gameObject.SetActive(available);
        var control = (RectTransform)controlLabel.transform.parent;
        control.gameObject.SetActive(party == null && (!manual || chatOpen && available));
        // With chat hidden, keep the debug host's takeover button clear of the draw pile.
        control.anchoredPosition = new Vector2(available ? 246 : 34, 34);
        controlLabel.text = manual ? "房主交给 AI" : "亲自操作";
        if (!available)
        {
            if (panel.gameObject.activeSelf) CloseChat();
            preview.gameObject.SetActive(false);
            if (inBattle) input.SetTextWithoutNotify("");
            return;
        }

        if (chatOpen && Keyboard.current?.escapeKey.wasPressedThisFrame == true) CloseChat();
        if (character != PeerName)
        {
            character = PeerName ?? "2P";
            heading.text = character;
            hint.text = $"对{character}说…";
            greeting.text = $"和{character}商量一下接下来的打算吧。";
        }
        if (panel.gameObject.activeSelf != chatOpen) SetPanel(chatOpen);
        if (focusNextFrame && chatOpen)
        {
            input.ActivateInputField();
            focusNextFrame = false;
        }
        for (; notified < messages.Count; notified++)
        {
            var message = messages[notified]!;
            if (chatOpen || notified < restoredMessages || (string?)message["source"] != "companion") continue;
            unread++;
            previewText.text = (string)message["text"]!;
            previewUntil = Time.unscaledTime + 6;
        }
        // TMP on an inactive panel has not initialized its font metrics. Measuring
        // there can leave wrapped lines below the bottom of the scrollable region.
        if (chatOpen && rendered != messages.Count) RenderMessages();
        greeting.gameObject.SetActive(messages.Count == 0);
        if (chatOpen) unread = 0;
        tabLabel.text = chatOpen ? "收起交谈" : unread > 0 ? $"{character}  ·  {unread}" : "队伍交谈";
        preview.gameObject.SetActive(unread > 0 && Time.unscaledTime < previewUntil);
    }

    private void SetPanel(bool open)
    {
        chatOpen = open;
        panel.gameObject.SetActive(open);
        // GameApp checks the native chat flag before processing Escape as a menu shortcut.
        if (ChatUI.Instance != null) ChatUI.Instance.isOpen = open;
        if (open)
        {
            input.SetTextWithoutNotify(draft);
            transcript.verticalNormalizedPosition = 0;
        }
    }

    private void CloseChat()
    {
        focusNextFrame = false;
        input.DeactivateInputField();
        SetPanel(false);
    }

    private void ToggleChat()
    {
        if (chatOpen) CloseChat();
        else if (chatAllowed && !battle.Active)
        {
            SetPanel(true);
            focusNextFrame = true;
        }
    }

    private void SendLine()
    {
        string line = input.text.Trim();
        if (!chatOpen || !chatAllowed || battle.Active || !ValidText(line)) return;
        Append("host", line, manualInput: true);
        draft = "";
        input.SetTextWithoutNotify("");
        focusNextFrame = true;
    }

    private void RenderMessages()
    {
        bool follow = transcript.verticalNormalizedPosition < 0.03f || logSize <= LogHeight;
        float offset = content.anchoredPosition.y;
        for (; rendered < messages.Count; rendered++)
        {
            var message = messages[rendered]!;
            bool mine = (string?)message["source"] == "host";
            string text = (string)message["text"]!;
            string name = (bool?)message["manual_input"] == true ? "我" :
                (string?)message["character_name"] ?? (mine ? "1P" : character);
            var speaker = Label(content, name, mine ? Lilac : Gold, 22, 0, -logSize - 34, 114, 34);
            FitName(speaker);
            speaker.rectTransform.anchorMin = speaker.rectTransform.anchorMax = Vector2.up;
            speaker.alignment = TextAlignmentOptions.TopLeft;
            var line = Label(content, text, Ivory, 23, 122, 0, 370, 34);
            line.rectTransform.anchorMin = line.rectTransform.anchorMax = Vector2.up;
            line.alignment = TextAlignmentOptions.TopLeft;
            float height = Mathf.Max(34, Mathf.Ceil(line.GetPreferredValues(text, 370, 0).y) + 5);
            line.rectTransform.sizeDelta = new Vector2(370, height);
            line.rectTransform.anchoredPosition = new Vector2(122, -logSize - height);
            logSize += height + 12;
            follow |= mine;
        }
        content.sizeDelta = new Vector2(492, Mathf.Max(logSize, LogHeight));
        content.anchoredPosition = new Vector2(0, follow ? Mathf.Max(0, logSize - LogHeight) : offset);
    }

    private static void FitName(TMP_Text label)
    {
        label.fontSizeMax = label.fontSize;
        label.fontSizeMin = 16;
        label.enableAutoSizing = true;
        label.textWrappingMode = TextWrappingModes.NoWrap;
        label.overflowMode = TextOverflowModes.Ellipsis;
    }

    private static RectTransform Box(Transform parent, string name, float x, float y, float width, float height)
    {
        var rect = (RectTransform)new GameObject(name, typeof(RectTransform)).transform;
        rect.SetParent(parent, false);
        rect.anchorMin = rect.anchorMax = rect.pivot = Vector2.zero;
        rect.anchoredPosition = new Vector2(x, y);
        rect.sizeDelta = new Vector2(width, height);
        return rect;
    }

    private static Image Surface(RectTransform rect, Sprite? sprite, Color color)
    {
        var image = rect.gameObject.AddComponent<Image>();
        image.color = color;
        if (sprite != null)
        {
            image.sprite = sprite;
            image.type = sprite.border == Vector4.zero ? Image.Type.Simple : Image.Type.Sliced;
        }
        return image;
    }

    private static TMP_Text Label(Transform parent, string value, Color color, int size,
        float x, float y, float width, float height)
    {
        var text = Box(parent, "Text", x, y, width, height).gameObject.AddComponent<TextMeshProUGUI>();
        text.font = GameApp.Instance.MainFontAsset;
        text.fontSize = size;
        text.color = color;
        text.raycastTarget = false;
        text.richText = false;
        text.parseCtrlCharacters = false;
        text.alignment = TextAlignmentOptions.Center;
        text.text = value;
        return text;
    }

    private static Sprite Art(string prefab, string path) =>
        ResourceLoader.Load<GameObject>("UI/" + prefab).transform.Find(path).GetComponent<Image>().sprite;

    private static void Clickable(Image image, UnityEngine.Events.UnityAction action)
    {
        var button = image.gameObject.AddComponent<Button>();
        button.targetGraphic = image;
        button.navigation = new Navigation { mode = Navigation.Mode.None };
        var colors = button.colors;
        colors.highlightedColor = new Color(1.3f, 1.2f, 1.35f);
        colors.pressedColor = new Color(0.78f, 0.75f, 0.92f);
        button.colors = colors;
        button.onClick.AddListener(action);
    }

    private void CreateDock()
    {
        dock = Box(transform, "WitchCompanion.Team", 0, 0, 1920, 1080);
        var canvas = dock.gameObject.AddComponent<Canvas>();
        canvas.renderMode = RenderMode.ScreenSpaceOverlay;
        canvas.sortingOrder = 400;
        var scaler = dock.gameObject.AddComponent<CanvasScaler>();
        scaler.uiScaleMode = CanvasScaler.ScaleMode.ScaleWithScreenSize;
        scaler.referenceResolution = new Vector2(1920, 1080);
        scaler.matchWidthOrHeight = 1;
        dock.gameObject.AddComponent<GraphicRaycaster>();

        var inset = Art("InputWindow", "Content/Content/InputField/Background");
        var frame = Art("Widget/EmojiPanelUI", "Panel/List View Custom/Background");
        var control = Box(dock, "Control", companion ? 34 : 246, 34, 156, 56);
        Clickable(Surface(control, inset, Color.white), ToggleControl);
        controlLabel = Label(control, "", Ivory, 22, 0, 0, 156, 56);
        if (companion) return;

        var tab = Box(dock, "Chat", 36, 32, 196, 60);
        Clickable(Surface(tab, frame, Color.white), ToggleChat);
        tabLabel = Label(tab, "", Gold, 24, 0, 0, 196, 60);
        FitName(tabLabel);

        preview = Box(dock, "Letter", 36, 98, 478, 106);
        Clickable(Surface(preview, frame, Color.white), ToggleChat);
        previewText = Label(preview, "", Ivory, 22, 28, 20, 422, 66);
        previewText.alignment = TextAlignmentOptions.MidlineLeft;
        previewText.overflowMode = TextOverflowModes.Ellipsis;
        preview.gameObject.SetActive(false);

        panel = Box(dock, "Conversation", 36, 104, 562, 448);
        Surface(panel, frame, Color.white);
        heading = Label(panel, "", Gold, 28, 36, 377, 185, 50);
        heading.alignment = TextAlignmentOptions.MidlineLeft;
        FitName(heading);
        Surface(Box(panel, "Rule", 230, 401, 244, 2), null, Brass);
        var close = Box(panel, "Close", 482, 379, 48, 48);
        Clickable(Surface(close, Art("Buttons/ExitButton", "Normal"), Color.white), CloseChat);

        var view = Box(panel, "History", 35, 98, 492, LogHeight);
        Surface(view, null, Color.clear);
        greeting = Label(view, "", Lilac, 22, 0, 92, 492, 80);
        view.gameObject.AddComponent<RectMask2D>();
        transcript = view.gameObject.AddComponent<ScrollRect>();
        content = Box(view, "Messages", 0, 0, 492, LogHeight);
        content.anchorMin = content.anchorMax = content.pivot = new Vector2(0, 1);
        transcript.viewport = view;
        transcript.content = content;
        transcript.horizontal = false;
        transcript.movementType = ScrollRect.MovementType.Clamped;
        transcript.scrollSensitivity = 36;

        var field = Box(panel, "Input", 30, 29, 381, 55);
        field.gameObject.SetActive(false);
        var background = Surface(field, inset, Color.white);
        var viewport = Box(field, "Text Area", 14, 4, 352, 47);
        viewport.gameObject.AddComponent<RectMask2D>();
        hint = Label(viewport, "", new Color32(171, 165, 189, 255), 21, 0, 0, 352, 47);
        var editor = Label(viewport, "", Ivory, 22, 0, 0, 352, 47);
        editor.alignment = hint.alignment = TextAlignmentOptions.MidlineLeft;
        input = field.gameObject.AddComponent<TMP_InputField>();
        input.textViewport = viewport;
        input.textComponent = editor;
        input.placeholder = hint;
        input.targetGraphic = background;
        input.richText = false;
        input.characterLimit = 240;
        input.lineType = TMP_InputField.LineType.SingleLine;
        input.onValueChanged.AddListener(value => draft = value);
        input.onSubmit.AddListener(_ => SendLine());
        field.gameObject.SetActive(true);
        var send = Box(panel, "Send", 420, 28, 112, 57);
        Clickable(Surface(send, inset, Color.white), SendLine);
        Label(send, "发送", Gold, 23, 0, 0, 112, 57);
        panel.gameObject.SetActive(false);
    }
}
