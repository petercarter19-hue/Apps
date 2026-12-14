using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.Win32;

namespace Glance;

internal enum Presence { Absent, Present, Unknown }

internal interface IRemovalStore
{
    Presence ProbeFile(string path);
    void DeleteFile(string path);
    bool IsDirectoryEmptyAndExists(string path);
    void DeleteDirectory(string path);
    Presence ProbeStartup(bool isTest, string startupFilePath, string runKey, string runValue);
    void DeleteStartup(bool isTest, string startupFilePath, string runKey, string runValue);
}

internal sealed class RealRemovalStore : IRemovalStore
{
    public Presence ProbeFile(string path)
    {
        try
        {
            var attrs = File.GetAttributes(path);
            return (attrs & FileAttributes.Directory) != 0 ? Presence.Unknown : Presence.Present;
        }
        catch (FileNotFoundException) { return Presence.Absent; }
        catch (DirectoryNotFoundException) { return Presence.Absent; }
        catch { return Presence.Unknown; }
    }

    public void DeleteFile(string path) => File.Delete(path);

    public bool IsDirectoryEmptyAndExists(string path)
    {
        var attrs = File.GetAttributes(path);
        return (attrs & FileAttributes.Directory) != 0 && !Directory.EnumerateFileSystemEntries(path).Any();
    }

    public void DeleteDirectory(string path) => Directory.Delete(path);

    public Presence ProbeStartup(bool isTest, string startupFilePath, string runKey, string runValue)
    {
        if (isTest) return ProbeFile(startupFilePath);
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(runKey, writable: false);
            if (key == null) return Presence.Absent;
            return key.GetValue(runValue) != null ? Presence.Present : Presence.Absent;
        }
        catch { return Presence.Unknown; }
    }

    public void DeleteStartup(bool isTest, string startupFilePath, string runKey, string runValue)
    {
        if (isTest)
        {
            DeleteFile(startupFilePath);
            return;
        }
        using var key = Registry.CurrentUser.OpenSubKey(runKey, writable: true)
            ?? throw new UnauthorizedAccessException("Could not open startup registry key for writing.");
        key.DeleteValue(RunValueCompat(runValue), throwOnMissingValue: false);
    }

    private static string RunValueCompat(string v) => v;
}

internal sealed class Settings
{
    public bool ShowCpuTile { get; set; } // off by default: one number by the clock; the CPU tile is in the right-click menu

    /// <summary>True the first time Glance runs on this PC (no settings file yet).</summary>
    [JsonIgnore] public bool FirstRun { get; private set; }

    public static string Dir => Instance.StateDir;
    private static bool TryGetFilePath(string name, out string? path)
    {
        if (!Instance.TryGetStateDir(out string? dir) || dir == null) { path = null; return false; }
        path = Path.Combine(dir, name);
        return true;
    }
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";
    private static string RunValue => Instance.EntryName;

    public static Settings Load()
    {
        try
        {
            if (!TryGetFilePath("settings.json", out string? filePath) || filePath == null) return new Settings();
            if (File.Exists(filePath))
                return JsonSerializer.Deserialize<Settings>(File.ReadAllText(filePath)) ?? new Settings();
            var fresh = new Settings { FirstRun = true };
            fresh.Save();
            return fresh;
        }
        catch (Exception ex) { Log.Write(ex); }
        return new Settings();
    }

    public void Save()
    {
        try
        {
            if (!Instance.TryGetStateDir(out string? dir) || dir == null) return;
            Directory.CreateDirectory(dir);
            File.WriteAllText(Path.Combine(dir, "settings.json"), JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true }));
        }
        catch (Exception ex) { Log.Write(ex); }
    }

    // "Start with Windows" uses the per-user Run key, so it shows up in Task Manager's Startup tab like any other app.
    //
    // A test copy (GLANCE_TEST_NS) must never register itself at sign-in, so it keeps its "startup entry" in a file in its own
    // settings folder instead of the real Run key. If a test run is ever killed half-way, nothing is left to start at sign-in.
    private const string TestStartupFileName = "startup-entry.txt";

    public static bool StartsWithWindows()
    {
        if (Instance.IsTest)
        {
            try { return TryGetFilePath(TestStartupFileName, out string? startupFile) && startupFile != null && File.Exists(startupFile) && File.ReadAllText(startupFile).Length > 0; }
            catch { return false; }
        }
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(RunKey);
            return key?.GetValue(RunValue) is string s && s.Length > 0;
        }
        catch { return false; }
    }

    internal static IRemovalStore RemovalStore { get; set; } = new RealRemovalStore();

    public static void SetStartWithWindows(bool on) => TrySetStartWithWindows(on, out _);

    public static bool TrySetStartWithWindows(bool on, out string? error, bool logErrors = true)
    {
        if (!on)
        {
            string? startupFile = null;
            if (Instance.IsTest) TryGetFilePath(TestStartupFileName, out startupFile);
            bool ok = TryRemoveStartup(RemovalStore, Instance.IsTest, startupFile, RunKey, RunValue, out error);
            if (!ok && logErrors && error != null) Log.Write(new IOException(error));
            return ok;
        }
        if (Instance.IsTest)
        {
            try
            {
                if (!Instance.TryGetStateDir(out string? dir) || dir == null) { error = "Could not resolve settings folder."; return false; }
                Directory.CreateDirectory(dir);
                File.WriteAllText(Path.Combine(dir, TestStartupFileName), $"\"{Environment.ProcessPath}\"");
                error = null;
                return true;
            }
            catch (Exception ex)
            {
                if (logErrors) Log.Write(ex);
                error = ex.Message;
                return false;
            }
        }
        try
        {
            using var key = Registry.CurrentUser.CreateSubKey(RunKey);
            if (key == null) { error = "Could not open startup registry key."; return false; }
            key.SetValue(RunValue, $"\"{Environment.ProcessPath}\"");
            error = null;
            return true;
        }
        catch (Exception ex)
        {
            if (logErrors) Log.Write(ex);
            error = ex.Message;
            return false;
        }
    }

    internal static bool TryDeletePath(IRemovalStore store, string path, out string? error)
    {
        try
        {
            var before = store.ProbeFile(path);
            if (before == Presence.Absent) { error = null; return true; }
            if (before == Presence.Unknown) { error = $"Could not inspect {Path.GetFileName(path)}."; return false; }
            store.DeleteFile(path);
            var after = store.ProbeFile(path);
            if (after == Presence.Absent) { error = null; return true; }
            error = after == Presence.Unknown
                ? $"Could not verify removal of {Path.GetFileName(path)}."
                : $"{Path.GetFileName(path)} is still present.";
            return false;
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return false;
        }
    }

    internal static bool TryRemoveStartup(IRemovalStore store, bool isTest, string? startupFilePath, string runKey, string runValue, out string? error)
    {
        try
        {
            if (isTest && (string.IsNullOrWhiteSpace(startupFilePath) || !Path.IsPathFullyQualified(startupFilePath)))
            {
                error = "Could not resolve startup entry folder.";
                return false;
            }
            string path = startupFilePath ?? "";
            var before = store.ProbeStartup(isTest, path, runKey, runValue);
            if (before == Presence.Absent) { error = null; return true; }
            if (before == Presence.Unknown) { error = "Could not verify Start with Windows entry."; return false; }
            store.DeleteStartup(isTest, path, runKey, runValue);
            var after = store.ProbeStartup(isTest, path, runKey, runValue);
            if (after == Presence.Absent) { error = null; return true; }
            error = after == Presence.Unknown
                ? "Could not verify Start with Windows removal."
                : "The startup entry is still present.";
            return false;
        }
        catch (Exception ex)
        {
            error = ex.Message;
            return false;
        }
    }

    public static bool IsTempCopy =>
        Environment.ProcessPath?.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) == true;

    /// <summary>If Start with Windows is on but points at an old copy (the file was moved), point it at this one.</summary>
    public static void RefreshStartupPath()
    {
        if (Instance.IsTest)
        {
            try
            {
                if (!TryGetFilePath(TestStartupFileName, out string? startupFile) || startupFile == null) return;
                string want = $"\"{Environment.ProcessPath}\"";
                if (File.Exists(startupFile) && File.ReadAllText(startupFile) is { Length: > 0 } s && s != want) File.WriteAllText(startupFile, want);
            }
            catch (Exception ex) { Log.Write(ex); }
            return;
        }
        try
        {
            string want = $"\"{Environment.ProcessPath}\"";
            using var key = Registry.CurrentUser.OpenSubKey(RunKey, writable: true);
            if (key?.GetValue(RunValue) is string s && s.Length > 0 && s != want) key.SetValue(RunValue, want);
        }
        catch (Exception ex) { Log.Write(ex); }
    }

    /// <summary>The only files Glance ever writes in its settings folder.</summary>
    internal static readonly string[] OwnFiles = { "settings.json", "log.txt", "preview.txt", "card.png", "tiles.png" };

    public sealed record RemoveResult(bool StartupFailed, bool ShortcutFailed, IReadOnlyList<string> RemainingFiles)
    {
        public bool Succeeded => !StartupFailed && !ShortcutFailed && RemainingFiles.Count == 0;
    }

    /// <summary>
    /// "Remove Glance from this PC": no startup entry, no Start menu shortcut, and none of Glance's own files (settings, log, preview pictures).
    /// It deletes those named files only, never "everything in the folder", and removes the folder only if that leaves it empty.
    /// Documents, photos and anything else are never touched.
    /// </summary>
    public static RemoveResult RemoveAll() => RemoveAll(RemovalStore);

    internal static RemoveResult RemoveAll(IRemovalStore store)
    {
        Instance.TryGetStateDir(out string? stateDir);
        Instance.TryGetShortcutDir(out string? shortcutDir);
        return RemoveAll(store, Instance.IsTest, stateDir, shortcutDir);
    }

    internal static RemoveResult RemoveAll(IRemovalStore store, bool isTest, string? stateDir, string? shortcutDir)
    {
        bool resolvedStateDir = !string.IsNullOrWhiteSpace(stateDir) && Path.IsPathFullyQualified(stateDir);
        string? startupFile = isTest && resolvedStateDir ? Path.Combine(stateDir!, TestStartupFileName) : null;
        bool startupOk = TryRemoveStartup(store, isTest, startupFile, RunKey, RunValue, out _);
        bool shortcutOk = Shortcut.TryRemove(store, shortcutDir, isTest, out _);
        var remainingFiles = new List<string>();
        if (!resolvedStateDir)
        {
            remainingFiles.AddRange(OwnFiles);
            return new RemoveResult(!startupOk, !shortcutOk, remainingFiles);
        }
        foreach (var name in OwnFiles)
        {
            string path = Path.Combine(stateDir!, name);
            if (!TryDeletePath(store, path, out _))
                remainingFiles.Add(name);
        }
        try { if (store.IsDirectoryEmptyAndExists(stateDir!)) store.DeleteDirectory(stateDir!); }
        catch { }
        return new RemoveResult(!startupOk, !shortcutOk, remainingFiles);
    }

    public static string FormatRemoveFailure(RemoveResult result)
    {
        var items = new List<string>();
        if (result.StartupFailed) items.Add("• Start with Windows entry");
        if (result.ShortcutFailed) items.Add("• Start menu shortcut");
        if (result.RemainingFiles.Count > 0)
        {
            string location = Instance.TryGetStateDir(out string? dir) && dir != null ? $" in {dir}" : "";
            items.Add($"• Glance's own files{location}: {string.Join(", ", result.RemainingFiles)}");
        }
        return "Glance couldn't remove everything:\n\n"
            + string.Join("\n", items)
            + "\n\nClose anything using those items and choose Retry, or Cancel to keep Glance running.";
    }
}
