using System.Linq;
using Data.Save;
using Newtonsoft.Json.Linq;
using Witch.Mod;
using Witch.UI.Window;

namespace WitchCompanion;

internal sealed class BuildSnapshot
{
    internal static string? CharacterName => RoleTable.Instance?.Career?.data.Localize("Name");
    internal string? SaveKey { get; private set; }
    private JObject? startingBuild;
    private RoleTable? startingRole;
    private bool publishStart;

    internal void Install(ModConfig config)
    {
        // NormalGame appends the cards for the two selected attributes, after the mode's loadout.
        config.AddMethodHookAfter(typeof(GameEntryUI), nameof(GameEntryUI.NormalGame), _ =>
        {
            startingRole = RoleTable.Instance;
            startingBuild = Build(startingRole);
            publishStart = true;
        });
    }

    internal void Clear()
    {
        SaveKey = null;
        startingRole = null;
        startingBuild = null;
        publishStart = false;
    }

    internal static JObject Definition(DataConfig data)
    {
        var result = new JObject { ["definition_id"] = data.data["Id"].Replace("*", "") };
        if (!string.IsNullOrEmpty(data.InstanceID))
            result["instance_id"] = data.InstanceID;
        return result;
    }

    private static JArray Skills(RoleTable role)
    {
        var skills = new JArray();
        if (role.Career == null) return skills;
        // SkillTime can be empty until FightUI creates the skill buttons.
        foreach (string field in new[] { "Skill1", "Skill2" })
        {
            if (!role.Career.data.TryGetValue(field, out string id) || string.IsNullOrEmpty(id)) continue;
            var skill = new JObject { ["definition_id"] = id.Replace("*", "") };
            if (role.SkillTime.TryGetValue(id, out int cooldown)) skill["cooldown"] = cooldown;
            skills.Add(skill);
        }
        return skills;
    }

    private static JObject Build(RoleTable role)
    {
        JObject Card(DataConfig card)
        {
            JObject item = Definition(card);
            if (role.enchasedDict.TryGetValue(card.InstanceID, out DataConfig seal))
                item["seal"] = Definition(seal);
            return item;
        }

        return new JObject
        {
            ["career"] = role.Career == null ? null : Definition(role.Career),
            ["attributes"] = new JArray(role.ChooseVars),
            ["deck"] = new JArray(role.cardList.Select(Card)),
            ["reserve"] = new JArray(role.UnCardList.Select(Card)),
            ["relics"] = new JArray(role.relicList.Select(Definition)),
            ["unequipped"] = new JArray(role.WithoutArmedRelicList.Select(Definition)),
            ["blessings"] = new JArray(role.blessingConfigs.Select(Definition)),
            ["skills"] = Skills(role)
        };
    }

    internal void RememberStart(SessionFiles files, string seat)
    {
        var role = RoleTable.Instance;
        if (role == null || !role.IsStarted || role.Career == null || (!publishStart && ReferenceEquals(role, startingRole))) return;
        var save = GameSaveManager.GetNowSave();
        if (save == null || string.IsNullOrEmpty(save.Name)) return;
        if (!string.IsNullOrEmpty(save.CreatedTime) && !string.IsNullOrEmpty(role.Career.InstanceID))
            SaveKey = $"{save.Name}/{save.CreatedTime}/{role.Career.InstanceID}";
        string name = $"starting-{seat}";
        if (publishStart && ReferenceEquals(role, startingRole))
        {
            publishStart = !files.Publish(name, new JObject
            {
                ["save"] = save.Name, ["created"] = save.CreatedTime, ["build"] = startingBuild
            });
            return;
        }

        // Continuing an existing save does not run NormalGame again. Never substitute
        // the current deck for an unknown starting deck, or import another profile.
        if (!files.TryReadArchive(name, out var previous)) return;
        startingRole = role;
        publishStart = false;
        startingBuild = (string?)previous?["save"] == save.Name && (string?)previous?["created"] == save.CreatedTime &&
            (string?)previous?["build"]?["career"]?["instance_id"] == role.Career.InstanceID
                ? previous?["build"] as JObject : null;
    }

    internal void Capture(JObject state, JObject player)
    {
        var map = MapManager.Instance;
        state["mode"] = map != null ? map.CurrentMode : LobbyManager.Instance?.CurrentLobbyModeType;
        if (map != null && map.ModeMapManager != null)
        {
            state["floor"] = map.Level;
            state["difficulty"] = GameSaveManager.GetValue<int>(GameVar.Difficulty);
            if (GameSaveManager.GetHardTags() is { } tags)
                state["modifiers"] = new JArray(tags.Select(Definition));
        }

        var dlc = Singleton<GameConfigManager>.Instance.Dlc;
        state["enabled_packs"] = new JArray(Singleton<GameRuntimeData>.Instance.UseCardPack
            .Where(id => !dlc.IsBlocked(id) && (id != "cardpack_13" || (bool)state["connected"]!))
            .OrderBy(id => id).Select(id => new JObject { ["definition_id"] = id }));

        var role = RoleTable.Instance;
        if (role == null) return;
        player["character_name"] = CharacterName;
        if (role.Career != null) player["career"] = Definition(role.Career);
        player["starting_build"] = ReferenceEquals(role, startingRole) ? startingBuild : null;
        player["current_build"] = Build(role);
        player["skills"] = Skills(role);
        player["money"] = (int)role.Money;
        player["hp"] = role.San;
        player["max_hp"] = role.MaxSan;
        player["deck_min"] = role.CardBottomCount;
        player["deck_max"] = role.CardTopCount;
        player["reserve_max"] = role.MaxAlCardCount;
    }
}
