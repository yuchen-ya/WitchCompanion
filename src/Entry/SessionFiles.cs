using System;
using System.IO;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;

namespace WitchCompanion;

internal sealed class SessionFiles(string directory)
{
    internal const long LifetimeMs = 5000;
    internal static long Now => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
    private static bool SharingViolation(IOException error) => (error.HResult & 0xffff) is 32 or 33;

    internal JObject? Read(string name, bool fresh = true) => Read(name, out _, fresh);

    // A missing archive starts a new history. A locked one must be read again first.
    internal bool TryReadArchive(string name, out JObject? value)
    {
        value = Read(name, out _, out bool busy, fresh: false);
        return !busy;
    }

    private static JObject? Load(string path)
    {
        using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        using var reader = new StreamReader(stream, Encoding.UTF8);
        using var json = new JsonTextReader(reader) { DateParseHandling = DateParseHandling.None };
        try { return JObject.Load(json); }
        catch (JsonReaderException error)
        {
            UnityEngine.Debug.LogWarning($"[WitchCompanion] Ignoring malformed {Path.GetFileName(path)}: {error.Message}");
            return null;
        }
    }

    // Unavailable files give no new deadline. An expired file explicitly reports
    // its original deadline so a reader never grants another five seconds.
    internal JObject? Read(string name, out long? expires, bool fresh = true) =>
        Read(name, out expires, out _, fresh);

    private JObject? Read(string name, out long? expires, out bool busy, bool fresh)
    {
        expires = null;
        busy = false;
        string path = Path.Combine(directory, name + ".json");
        try
        {
            long? deadline = null;
            if (fresh)
            {
                var written = File.GetLastWriteTimeUtc(path);
                if (written <= DateTime.FromFileTimeUtc(0)) return null;
                deadline = new DateTimeOffset(written).ToUnixTimeMilliseconds() + LifetimeMs;
                if (deadline <= Now)
                {
                    expires = deadline;
                    return null;
                }
            }
            var value = Load(path);
            if (value != null) expires = deadline;
            return value;
        }
        catch (FileNotFoundException) { return null; } // Peer closed between stat and open.
        catch (IOException error) when (SharingViolation(error)) { busy = true; return null; }
        catch (UnauthorizedAccessException) { busy = true; return null; } // Mono can report a lock as access denied.
    }

    internal bool Publish(string name, JObject value) => Publish(name, value.ToString(Formatting.None));

    internal bool Publish(string name, string encoded)
    {
        string path = Path.Combine(directory, name + ".json");
        string temp = path + ".tmp";
        try
        {
            File.WriteAllText(temp, encoded, new UTF8Encoding(false));
            if (File.Exists(path)) File.Replace(temp, path, null);
            else File.Move(temp, path);
            return true;
        }
        catch (IOException error) when (SharingViolation(error) || (error.HResult & 0xffff) == 1175)
        {
            // Windows may also report ERROR_UNABLE_TO_REMOVE_REPLACED during
            // File.Replace. Keep the last good snapshot and the existing lease.
            return false;
        }
    }

    internal bool CommandPending(string name) => File.Exists(Path.Combine(directory, name + ".json"));

    internal void RemoveScreenshot(string name)
    {
        string path = Path.Combine(directory, name + ".json");
        try
        {
            File.Delete(path);
            File.Delete(path + ".tmp");
        }
        catch (Exception error) when (error is IOException or UnauthorizedAccessException)
        {
            UnityEngine.Debug.LogWarning($"[WitchCompanion] Cannot remove screenshot: {error.Message}");
        }
    }

    internal JObject? TakeCommand(string name)
    {
        string path = Path.Combine(directory, name + ".json");
        if (!File.Exists(path)) return null;
        try
        {
            // Discard malformed JSON, but leave an unreadable request for the next poll.
            var command = Load(path);
            File.Delete(path);
            return command;
        }
        catch (FileNotFoundException) { return null; }
        catch (IOException error) when (SharingViolation(error)) { return null; }
        catch (UnauthorizedAccessException) { return null; }
    }
}
