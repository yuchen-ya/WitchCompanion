using System;
using System.Diagnostics;
using System.IO;
using System.Linq;

namespace WitchCompanion;

internal sealed class WorkshopSetup(string mod, string version, string game, string root)
{
    internal const string GameName = "Witch's Apocalyptic Journey";
    private Process? worker;
    private volatile string? stage;
    private volatile string? failure;
    internal bool Running => worker != null;
    internal string Status => stage ?? "正在检查游戏和运行环境…";
    internal string? Failure => failure;

    internal bool Prepared()
    {
        string ready = Path.Combine(root, "workshop-ready.txt");
        string script = McpLink.Script(root);
        if (!File.Exists(ready) || File.ReadAllText(ready).Trim() != version ||
            !File.Exists(script) || !File.Exists(Path.Combine(Path.GetDirectoryName(script)!, "companion_compact.py")))
            return false;
        var written = File.GetLastWriteTimeUtc(ready);
        string source = Path.Combine(game, GameName + "_Data");
        if (File.GetLastWriteTimeUtc(Path.Combine(source, "Managed", "Witch.dll")) > written ||
            File.GetLastWriteTimeUtc(Path.Combine(source, "Managed", "Witch.Core.dll")) > written ||
            File.GetLastWriteTimeUtc(Path.Combine(source, "data.unity3d")) > written) return false;
        for (int i = 1; i <= 3; i++)
        {
            string client = Path.Combine(root, "clients", $"ai{i}");
            if (!Directory.Exists(Path.Combine(root, "session", $"ai{i}")) ||
                !File.Exists(Path.Combine(client, GameName + ".exe")) ||
                !File.Exists(Path.Combine(client, GameName + "_Data", "Mods", "WitchCompanion", "Scripts", "Entry.dll")))
                return false;
        }
        return true;
    }

    internal void Start()
    {
        stage = failure = null;
        var shell = Path.Combine(Environment.SystemDirectory, "WindowsPowerShell", "v1.0", "powershell.exe");
        string script = Path.Combine(mod, "Setup", "scripts", "start-local.ps1");
        using var host = Process.GetCurrentProcess();
        var info = new ProcessStartInfo(shell)
        {
            WorkingDirectory = mod, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            Arguments = $"-NoProfile -NonInteractive -File \"{script}\" -GameDirectory \"{game}\" -WorkshopAI -WorkshopHostPid {host.Id}"
        };
        var process = new Process { StartInfo = info };
        process.OutputDataReceived += (_, line) =>
        {
            if (line.Data == "WC_STAGE:tables") stage = "正在提取游戏资料，首次需要联网下载依赖…";
            else if (line.Data?.StartsWith("WC_STAGE:ai", StringComparison.Ordinal) == true)
                stage = $"正在准备 AI 副本  {line.Data.Last()} / 3";
        };
        process.ErrorDataReceived += (_, line) =>
        {
            if (failure == null && !string.IsNullOrWhiteSpace(line.Data)) failure = line.Data;
        };
        process.Start();
        process.BeginOutputReadLine();
        process.BeginErrorReadLine();
        worker = process;
    }

    internal bool Finished()
    {
        if (worker == null || !worker.HasExited) return false;
        worker.WaitForExit();
        bool ok = worker.ExitCode == 0 && Prepared();
        worker.Dispose();
        worker = null;
        failure = ok ? null : failure ?? "未生成完整的 AI 副本，请检查磁盘空间和安装目录。";
        return true;
    }
}
