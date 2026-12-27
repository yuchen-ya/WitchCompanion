using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

// One on-demand loopback endpoint per live AI. Closing stdin stops the Python server.
internal sealed class McpLink : IDisposable
{
    private readonly Process server;
    private volatile string? url;
    internal string? Url => url;
    internal bool Exited => server.HasExited;

    internal static string Script(string root) =>
        Path.GetFullPath(Path.Combine(root, "..", "..", "scripts", "companion_mcp.py"));

    private static string[] Arguments(string root, int number) =>
        ["run", "--python", "3.12", "--script", Script(root), "--session", Path.Combine(root, "session", $"ai{number}")];

    internal static string StdioConfig(string root, params int[] seats)
    {
        var servers = new JObject();
        foreach (int number in seats)
            servers[$"witch_ai{number}"] = new JObject { ["command"] = "uv", ["args"] = new JArray(Arguments(root, number)) };
        return new JObject { ["mcpServers"] = servers }.ToString(Newtonsoft.Json.Formatting.None);
    }

    private const string Play =
        "先 get_state，按 next 行动。claim 时用 claim_seat，确认 seat_claimed 后持续游玩。"
        + "act 时用当次 decision_id 和 steps，逐项抄 ref，有 targets 必选其中一个填 target，有 price 原样填。"
        + "可一次指定多张牌，逐步核对回执。partial 只重评剩余步骤，verify 时核实未确认项，勿重复提交。"
        + "自主选角，按技能、被动和资源选包，核对配置再 ready。续档和重连用 get_build、get_history 重建计划。"
        + "按实战复评拿牌、遗物、铭刻、进出商店和整备，保留低阶联动，主动为下组留位。陌生代价先查，按实际效果和敌我关系选目标，不默认点首项。"
        + "有合法办法就领牌。满位先看候选，再把有用备选调入主牌或付费分解冗余备选，返回原组核实实例后领取。核对实得和余额，过期先复查，勿重发。"
        + "选奖励、购买和组牌时看 play_blocked_reason。标为 skill_only 的牌不能按普通手牌使用，卡面 0 只是显示值。"
        + "无解就说明限制并等我处理，未经当局明确授权不跳过。领完及时离开，有 map_ready 就主动准备。"
        + "战斗中禁用文字。只用本帧可用表情，切换面板时不要并发表情。"
        + "只操作本席 actions，wait 时按 revision 用 wait_for_change。真人房主选遭遇和启程，不替房主或其他席操作。"
        + "stop 时停止并告知我，我要求停止时 release_seat。";

    internal static string Prompt(int number) =>
        $"你是《魔女：终末旅途》的 AI 队友 {number}，只使用我为档案 ai{number} 配置的 MCP。" + Play;

    internal static string PartyPrompt(string root, int[] seats) =>
        "请在本机为《魔女：终末旅途》下列每个 stdio MCP 服务各安排一名独立智能体，每人只连接自己的服务。"
        + "仅在当前会话启动，保持连接，无需改动全局配置。若无法连接请说明原因。每人都要" + Play
        + Environment.NewLine + StdioConfig(root, seats);

    internal McpLink(string root, int number, string session)
    {
        var args = Arguments(root, number).Select(arg => $"\"{arg}\"");
        var info = new ProcessStartInfo("uv.exe")
        {
            WorkingDirectory = Path.GetDirectoryName(Script(root)), UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            Arguments = string.Join(" ", args) + $" --local-http {session}"
        };
        server = new Process { StartInfo = info };
        server.OutputDataReceived += (_, line) =>
        {
            const string prefix = "WC_URL:";
            if (line.Data?.StartsWith(prefix + "http://127.0.0.1:", StringComparison.Ordinal) == true)
                url = line.Data.Substring(prefix.Length);
        };
        // The address grants this seat's control. Never echo server output to the host log.
        server.Start();
        server.BeginOutputReadLine();
        server.BeginErrorReadLine();
    }

    public void Dispose()
    {
        server.StandardInput.Close();
        server.Dispose();
    }
}
