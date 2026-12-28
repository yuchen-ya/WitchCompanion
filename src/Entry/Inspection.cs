using System;
using System.Collections.Generic;
using System.Linq;
using System.Reflection;
using System.Threading.Tasks;
using Network.Query;
using Newtonsoft.Json.Linq;
using UnityEngine;
using UnityEngine.EventSystems;
using UnityEngine.UI;
using Witch;
using Witch.UI;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed partial class CompanionDriver
{
    // Read our own final framebuffer including screen-space UI, never the desktop.
    private static Task<JObject> CaptureFrame(string id)
    {
        Texture2D? frame = null;
        Texture2D? resized = null;
        try
        {
            frame = ScreenCapture.CaptureScreenshotAsTexture();
            if (frame == null) return Task.FromResult(Receipt(id, "unavailable"));
            const int limit = 1600;
            int longest = Math.Max(frame.width, frame.height);
            if (longest > limit)
            {
                int width = Math.Max(1, frame.width * limit / longest);
                int height = Math.Max(1, frame.height * limit / longest);
                var previous = RenderTexture.active;
                var target = RenderTexture.GetTemporary(width, height);
                try
                {
                    Graphics.Blit(frame, target);
                    RenderTexture.active = target;
                    resized = new Texture2D(width, height, TextureFormat.RGB24, false);
                    resized.ReadPixels(new Rect(0, 0, width, height), 0, 0, false);
                }
                finally
                {
                    RenderTexture.active = previous;
                    RenderTexture.ReleaseTemporary(target);
                }
            }
            var image = resized ?? frame;
            // Copy pixels while the texture is alive. Only the thread-safe
            // array encoder runs off the Unity thread.
            byte[] pixels = image.GetRawTextureData();
            var format = image.graphicsFormat;
            int w = image.width, h = image.height;
            return Task.Run(() =>
            {
                byte[] jpeg = ImageConversion.EncodeArrayToJPG(pixels, format, (uint)w, (uint)h, 0, 82);
                if (jpeg == null || jpeg.Length == 0) return Receipt(id, "unavailable");
                var reply = Receipt(id, "ok");
                reply["width"] = w;
                reply["height"] = h;
                reply["jpeg"] = Convert.ToBase64String(jpeg);
                return reply;
            });
        }
        catch (UnityException error)
        {
            Debug.LogWarning($"[WitchCompanion] Screenshot unavailable: {error.Message}");
            return Task.FromResult(Receipt(id, "unavailable"));
        }
        finally
        {
            if (resized != null) Destroy(resized);
            if (frame != null) Destroy(frame);
        }
    }

    private Func<bool, JObject?>? pendingInspection;
    private static readonly FieldInfo StatusRequested = typeof(TopStatusItem).GetField(
        "isRequesting", BindingFlags.NonPublic | BindingFlags.Instance)!;

    private JObject? Inspect(JObject command)
    {
        string request = (string)command["request_id"]!;
        if (seat.InLobby || RoleTable.Instance?.IsStarted != true) return Receipt(request, "unavailable");
        if ((string?)command["kind"] == "get_piles")
        {
            if (!inBattle || battle.Piles() is not { } piles) return Receipt(request, "unavailable");
            var receipt = Receipt(request, "ok");
            receipt["piles"] = piles;
            return receipt;
        }

        var bar = UIManager.Instance.GetUI<TopBarUI>("TopBarUI");
        var local = PlayerManager.Instance;
        var ids = local.LobbyInfos.AddedPlayers.Select(player => player.Id)
            .Where(id => id != local.PlayerId && StatusAvailable(bar, id)).ToArray();
        if (ids.Length == 0) return Receipt(request, "unavailable");

        // TopStatusItem's local RoleTable is only a health-bar placeholder. Use its native
        // OpenBack query, with one callback per QueryId. Never open a window or query decks.
        var results = new Dictionary<string, StatusUIData>();
        foreach (var id in ids)
            local.SendQuery(new QueryStatus(id), (StatusUIData data) => results[id] = data);

        long expires = (long)command["expires_ms"]!;
        int generation = battle.Generation;
        bool fighting = inBattle;
        pendingInspection = ready =>
        {
            if (SessionFiles.Now >= expires)
            {
                pendingInspection = null;
                return null;
            }
            if (!ready || run != (string?)command["run_id"] || owner != (string?)command["client_id"] ||
                local != PlayerManager.Instance || seat.InLobby || fighting != inBattle || generation != battle.Generation)
            {
                pendingInspection = null;
                return Receipt(request, "stale");
            }
            if (results.Count < ids.Length) return null;
            pendingInspection = null;
            if (bar != UIManager.Instance.GetUI<TopBarUI>("TopBarUI") ||
                ids.Any(id => results[id].instanceId != id || !StatusAvailable(bar, id)))
                return Receipt(request, "stale");
            var receipt = Receipt(request, "ok");
            receipt["teammates"] = new JArray(ids.Select(id => DescribeStatus(results[id])));
            return receipt;
        };
        return null;
    }

    private static bool StatusAvailable(TopBarUI bar, string id)
    {
        if (bar == null || !bar.isActiveAndEnabled || EventSystem.current == null || !EventSystem.current.enabled ||
            !bar.IdToStatusItem.TryGetValue(id, out var item) || item == null || !item.isActiveAndEnabled ||
            item.roleTable.Id != id || (bool)StatusRequested.GetValue(item)!) return false;
        var button = item.transform.Find("Button/Status")?.GetComponent<Button>();
        return button != null && button.isActiveAndEnabled && button.IsInteractable() &&
            UIUtil.CheckClickable(button.transform);
    }

    // Mirror StatusUI.ShowMsg, not the entire network response. Descriptions are
    // resolved from public definitions without invoking any item's tooltip script.
    private static JObject DescribeStatus(StatusUIData data)
    {
        static JObject Item(DataConfig item) => new()
        {
            ["definition_id"] = item.data["Id"].Replace("*", ""),
            ["name"] = item.data.Localize("Name")
        };
        var attributes = new JObject();
        var limits = new JObject();
        foreach (string key in new[] { "Strength", "Wisdom", "Perceive", "Lucky" })
        {
            attributes[key] = data.VarsMap[key];
            limits[key] = data.VarUpperBounds[key];
        }
        var blessings = new JArray();
        foreach (var group in data.blessingConfigs.GroupBy(config => config.data["Id"]))
        {
            var blessing = Item(group.First());
            blessing["count"] = group.Count();
            blessings.Add(blessing);
        }
        var result = new JObject
        {
            ["instance_id"] = data.instanceId,
            ["hp"] = data.San, ["max_hp"] = data.MaxSan, ["money"] = data.Money,
            ["attributes"] = attributes, ["attribute_limits"] = limits,
            ["career"] = data.career == null ? null : Item(data.career),
            ["relics"] = new JArray(data.relics.Select(Item)),
            ["blessings"] = blessings
        };
        if (FightManager.Instance != null && FightManager.Instance.fightType != FightType.None)
            result["statuses"] = new JArray(data.Buffs.Select(buff => new JObject
            {
                ["definition_id"] = buff.Item1.Replace("*", ""), ["stacks"] = buff.Item2
            }));
        return result;
    }
}
