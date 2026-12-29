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

    private const string Play = """
        从 get_state 开始，按本席 MCP 指令持续游玩。自主选角配包，确认后准备。续档按需查构筑与历史，按实战调整。
        奖励满位先看候选再腾位，回原组核对后领取。领完及时离开，见 map_ready 就准备。
        允许本席主动在游戏内聊天、发表情。非战斗用 send_message 跟玩家打招呼、聊选角和配合、商量换牌，看到提问及时接话。像队友一样自然简短，别刷屏或耽误准备。
        战斗禁文字。结束回合时多用 act 的 end_emote，按战况选一个表情回应队友。别重复补发。
        有 base 按 MCP 规则合并增量，基线丢失用 get_state 恢复，勿重发。仅在游戏外省略进度，需人处理、停止或用户提问时简报。
        缺少 act 或返回 restart_mcp_and_refresh_tools 时，停止并提示重启本席 MCP、刷新工具列表。
        """;

    internal static string PlayPrompt(int number) =>
        $"你是《魔女：终末旅途》的 AI 队友，只用档案 ai{number} 的 MCP。" + Environment.NewLine + Play;

    internal static string StartupPrompt(string root, params int[] seats)
    {
        string task = seats.Length == 1
            ? $"担任《魔女：终末旅途》的 AI 队友，只连接 witch_ai{seats[0]}。"
            : "为《魔女：终末旅途》的每个席位分配独立智能体。每人只接收本席配置与游玩要求，只连接本席 MCP。";
        return task + "按末行配置在当前会话连接并保持运行，不改全局配置。连接失败时简报原因。"
            + Environment.NewLine + Play + Environment.NewLine + StdioConfig(root, seats);
    }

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
