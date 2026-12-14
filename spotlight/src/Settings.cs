using System.Text.Json;
using System.Text.Json.Serialization;
using Microsoft.Win32;

namespace Spotlight;

/// <summary>Spotlight's own settings: on or off, how dark, the hotkey. The only thing it ever saves (besides a small log).</summary>
internal sealed class Settings
{
    public bool Enabled { get; set; } = true;
    /// <summary>How dark, 0 to 100 (the slider in the settings window).</summary>
    public int DimPercent { get; set; } = Strengths.Default;
    /// <summary>Only read from a version 1.0.0 file (Light, Medium, Strong); turned into DimPercent on load and never written back.</summary>
    [JsonConverter(typeof(JsonStringEnumConverter))]
    [JsonIgnore(Condition = JsonIgnoreCondition.WhenWritingNull)]
    public DimStrength? Strength { get; set; }
    /// <summary>The dimming color: Black, Warm, Blue, Green or Purple.</summary>
    public string Tint { get; set; } = "Black";
    /// <summary>Dim only the screen the light is on (several screens).</summary>
    public bool OneScreenOnly { get; set; }
    /// <summary>A soft glowing edge around the lit window instead of a hard one.</summary>
    public bool SoftEdge { get; set; }
    /// <summary>Leave the dimming out of screen sharing and recordings (people watching your screen see no dimming).</summary>
    public bool HideFromCapture { get; set; }
    /// <summary>Show the quick bar: a small floating pill with the common controls.</summary>
    public bool QuickBar { get; set; } = true;
    /// <summary>The quick bar's look: Dark (smoked glass) or Light (frosted glass).</summary>
    public string QuickBarTheme { get; set; } = "Dark";
    /// <summary>Where the user left the quick bar (screen pixels, top-left corner); null = the first-run spot.</summary>
    public int? QuickBarX { get; set; }
    public int? QuickBarY { get; set; }
    /// <summary>Keep the taskbar, the tray pop-up (the ^ arrow), jump lists and pop-up menus lit, so they are never hard to see.</summary>
    public bool KeepShellBright { get; set; } = true;
    /// <summary>When a Windows notification pops up (email, Teams, other apps), light it too instead of dimming it.</summary>
    public bool LightNotifications { get; set; }
    /// <summary>Do not dim while a video-meeting app (Zoom, Teams, Webex...) is in front.</summary>
    public bool SkipMeetingApps { get; set; }
    /// <summary>Programs that are never dimmed around (names like "zoom", no .exe).</summary>
    public List<string> NeverDimApps { get; set; } = new();
    /// <summary>Spotlight is paused until this moment (UTC); null = not paused.</summary>
    public DateTime? PausedUntilUtc { get; set; }
    /// <summary>true = the light stays on the picked Area instead of following windows.</summary>
    public bool AreaMode { get; set; }
    /// <summary>The picked area: left, top, right, bottom in screen pixels; null = none picked yet.</summary>
    public int[]? Area { get; set; }
    /// <summary>Written like "Ctrl+Alt+S". Change it in the settings window.</summary>
    public string Hotkey { get; set; } = "Ctrl+Alt+S";

    [JsonIgnore] public bool FirstRun { get; private set; }

    [JsonIgnore] public bool HasArea => Area is { Length: 4 } a && a[2] > a[0] && a[3] > a[1];
    [JsonIgnore] public Box? AreaBox => HasArea ? new Box(Area![0], Area[1], Area[2], Area[3]) : null;

    public bool IsPaused(DateTime nowUtc) => PausedUntilUtc is { } until && until > nowUtc;

    /// <summary>On, and not paused: what the dimming engine should do right now.</summary>
    public bool Active(DateTime nowUtc) => Enabled && !IsPaused(nowUtc);

    /// <summary>What the dimming engine needs, as plain data.</summary>
    public EngineOptions ToOptions()
    {
        var skip = new HashSet<string>((NeverDimApps ?? new()).Where(n => !string.IsNullOrWhiteSpace(n)).Select(Rules.NormalizeApp).Where(n => n.Length > 0));
        if (SkipMeetingApps) foreach (var m in Rules.MeetingApps) skip.Add(m);
        return new EngineOptions(Strengths.Clamp(DimPercent), Tint, SoftEdge, OneScreenOnly, HideFromCapture, skip, AreaMode ? AreaBox : null, LightNotifications, KeepShellBright);
    }

    internal sealed record StoragePaths(string Dir)
    {
        public string SettingsFile { get; } = Path.Combine(Dir, "settings.json");
        public string SettingsTmpFile { get; } = Path.Combine(Dir, "settings.json.tmp");
        public string BadFile { get; } = Path.Combine(Dir, "settings.bad.json");
        public string BadTmpFile { get; } = Path.Combine(Dir, "settings.bad.json.tmp");
        public string CaptureStatusFile { get; } = Path.Combine(Dir, "capture-status.json");
        public string StartupFile { get; } = Path.Combine(Dir, "startup-entry.txt");
        public string LogFile { get; } = Path.Combine(Dir, "log.txt");

        public static StoragePaths? TryResolve()
        {
            if (Instance.TryStateDir is not { Length: > 0 } dir) return null;
            try
            {
                if (!Path.IsPathFullyQualified(dir)) return null;
                string fullDir = Path.GetFullPath(dir);
                return Path.IsPathFullyQualified(fullDir) ? new StoragePaths(fullDir) : null;
            }
            catch
            {
                return null;
            }
        }
    }

    public static string Dir => StoragePaths.TryResolve()?.Dir ?? "";
    internal static string FilePath => StoragePaths.TryResolve()?.SettingsFile ?? "";
    internal static string CaptureStatusPath => StoragePaths.TryResolve()?.CaptureStatusFile ?? "";
    internal static long FileStampTicks() => FileStampTicks(StoragePaths.TryResolve());

    private static long FileStampTicks(StoragePaths? paths)
    {
        if (paths is null || !Path.IsPathFullyQualified(paths.SettingsFile)) return 0;
        try { return File.Exists(paths.SettingsFile) ? File.GetLastWriteTimeUtc(paths.SettingsFile).Ticks : 0; }
        catch { return 0; }
    }

    private static void TryDeleteOwnedFile(string path)
    {
        try
        {
            if (!string.IsNullOrWhiteSpace(path) && Path.IsPathFullyQualified(path) && File.Exists(path))
                File.Delete(path);
        }
        catch { }
    }
    private const string RunKey = @"Software\Microsoft\Windows\CurrentVersion\Run";

    [JsonIgnore] public Hotkey ParsedHotkey => Spotlight.Hotkey.TryParse(Hotkey, out var h) ? h : Spotlight.Hotkey.Default;

    /// <summary>Set when settings.json could not be read in full on the last Load (a damaged file); the tray shows it once.</summary>
    /// <summary>True on the stand-in returned when settings.json exists but cannot be read and there is no earlier good copy: dimming stays off until it can be read.</summary>
    [JsonIgnore] public bool Unavailable { get; private set; }

    private static Settings Unreadable()
    {
        _problem ??= "Spotlight could not read its settings file just now, so it is staying off until it can. It will try again by itself.";
        return new Settings { Enabled = false, Unavailable = true };
    }

    private static string? _problem;
    public static string? TakeProblem() { var p = _problem; _problem = null; return p; }

    private static string? _lastGoodJson;
    private static long _lastGoodStampTicks;
    internal static Action? OnBeforeRecoveryLockForTests { get; set; }
    internal static void ForgetLastGood() { _lastGoodJson = null; _lastGoodStampTicks = 0; } // for tests: act like a fresh start of the program

    /// <summary>Reads settings.json, looking again a few times if it is busy or half written. Null if it could not be read at all.</summary>
    private static string? ReadFileText(string settingsFile, out Exception? last)
    {
        string? text = null; last = null;
        if (string.IsNullOrWhiteSpace(settingsFile) || !Path.IsPathFullyQualified(settingsFile))
        {
            last = new DirectoryNotFoundException("Local application data folder is unavailable.");
            return null;
        }
        for (int i = 0; i < 6 && text is null; i++)
        {
            try { text = File.ReadAllText(settingsFile); }
            catch (IOException ex) { last = ex; Thread.Sleep(40); }
            catch (UnauthorizedAccessException ex) { last = ex; Thread.Sleep(40); }
        }
        return text;
    }

    /// <summary>Turns the text of settings.json into settings: exact when it reads fine, tolerant (keeping every good field) when it is damaged.</summary>
    private static Settings Parse(StoragePaths paths, string text, out bool backupFailed, ref long stampTicks, ref bool usedFallback, bool holdsSettingsLock)
    {
        backupFailed = false;
        try { var ok = Normalize(text); _lastGoodJson = text; _lastGoodStampTicks = stampTicks; return ok; }
        catch (Exception ex) when (ex is JsonException or InvalidOperationException)
        {
            // Maybe another copy was just mid-write; re-read once with a matching timestamp before falling back to tolerant recovery.
            Thread.Sleep(60);
            long retryStamp = FileStampTicks(paths);
            if (ReadFileText(paths.SettingsFile, out _) is { } newer)
            {
                long afterRetry = FileStampTicks(paths);
                if (afterRetry != retryStamp) newer = ReadFileText(paths.SettingsFile, out _) ?? newer;
                text = newer;
                stampTicks = FileStampTicks(paths);
                try { var ok2 = Normalize(text); _lastGoodJson = text; _lastGoodStampTicks = stampTicks; return ok2; }
                catch (Exception ex2) when (ex2 is JsonException or InvalidOperationException) { }
            }
        }

        if (holdsSettingsLock)
            return NormalizeTolerant(text, out backupFailed, requireBackup: true, paths);

        // Coordinate damaged-file recovery under SettingsLockName and revalidate FilePath before backing up,
        // so a stale unlocked reader can never overwrite settings.bad.json with a later writer's repaired file.
        OnBeforeRecoveryLockForTests?.Invoke();
        using var gate = new Mutex(false, Instance.SettingsLockName);
        bool held = false;
        try { held = gate.WaitOne(4000); }
        catch (AbandonedMutexException) { held = true; }
        try
        {
            if (!held)
            {
                usedFallback = true;
                backupFailed = true;
                if (_lastGoodJson is { } g) { stampTicks = _lastGoodStampTicks; return Normalize(g); }
                stampTicks = 0;
                return Unreadable();
            }
            if (!Path.IsPathFullyQualified(paths.SettingsFile))
            {
                usedFallback = true;
                backupFailed = true;
                stampTicks = 0;
                return Unreadable();
            }
            if (!File.Exists(paths.SettingsFile))
            {
                var created = LoadOrCreateLocked(paths, out stampTicks, out usedFallback);
                return created;
            }
            long sUnderLock = FileStampTicks(paths);
            var freshText = ReadFileText(paths.SettingsFile, out _);
            if (freshText is null)
            {
                usedFallback = true;
                backupFailed = true;
                if (_lastGoodJson is { } g2) { stampTicks = _lastGoodStampTicks; return Normalize(g2); }
                stampTicks = 0;
                return Unreadable();
            }
            stampTicks = sUnderLock;
            try
            {
                var repaired = Normalize(freshText);
                _lastGoodJson = freshText;
                _lastGoodStampTicks = stampTicks;
                return repaired;
            }
            catch (Exception ex) when (ex is JsonException or InvalidOperationException)
            {
                return NormalizeTolerant(freshText, out backupFailed, requireBackup: true, paths);
            }
        }
        finally { if (held) { try { gate.ReleaseMutex(); } catch { } } }
    }

    /// <summary>
    /// "No settings.json" is only believed under the same lock edits use: another copy may be between two steps of a save. Seen again
    /// under the lock, a missing file really is a first run and the usual choices are saved.
    /// </summary>
    private static Settings LoadOrCreateUnderLock(StoragePaths paths, out long stampTicks, out bool usedFallback)
    {
        usedFallback = false;
        if (!Path.IsPathFullyQualified(paths.SettingsFile))
        {
            usedFallback = true;
            stampTicks = 0;
            return Unreadable();
        }
        using var gate = new Mutex(false, Instance.SettingsLockName);
        bool held = false;
        try { held = gate.WaitOne(4000); }
        catch (AbandonedMutexException) { held = true; }
        try
        {
            if (!held)
            {
                usedFallback = true;
                if (_lastGoodJson is { } g) { stampTicks = _lastGoodStampTicks; return Normalize(g); }
                stampTicks = 0;
                return Unreadable();
            }
            return LoadOrCreateLocked(paths, out stampTicks, out usedFallback);
        }
        finally { if (held) { try { gate.ReleaseMutex(); } catch { } } }
    }

    private static Settings LoadOrCreateLocked(StoragePaths paths, out long stampTicks, out bool usedFallback)
    {
        usedFallback = false;
        if (File.Exists(paths.SettingsFile))
        {
            long s1 = FileStampTicks(paths);
            var text = ReadFileText(paths.SettingsFile, out _);
            if (text is not null)
            {
                long s2 = FileStampTicks(paths);
                if (s1 != s2)
                {
                    var retry = ReadFileText(paths.SettingsFile, out _);
                    if (retry is not null) { text = retry; s1 = FileStampTicks(paths); }
                }
                stampTicks = s1;
                return Parse(paths, text, out _, ref stampTicks, ref usedFallback, holdsSettingsLock: true);
            }
            usedFallback = true;
            if (_lastGoodJson is { } g2) { stampTicks = _lastGoodStampTicks; return Normalize(g2); }
            stampTicks = 0;
            return Unreadable();
        }
        var fresh = new Settings { FirstRun = true };
        fresh.Save(paths);
        stampTicks = FileStampTicks(paths);
        return fresh;
    }

    public static Settings Load() => Load(out _, out _);

    internal static Settings Load(out long stampTicks) => Load(out stampTicks, out _);

    internal static Settings Load(out long stampTicks, out bool usedFallback)
    {
        stampTicks = 0;
        usedFallback = false;
        _problem = null;
        var paths = StoragePaths.TryResolve();
        if (paths is null)
        {
            usedFallback = true;
            return Unreadable();
        }
        return Load(paths, out stampTicks, out usedFallback);
    }

    private static Settings Load(StoragePaths paths, out long stampTicks, out bool usedFallback)
    {
        stampTicks = 0;
        usedFallback = false;
        try
        {
            if (File.Exists(paths.SettingsFile))
            {
                // The file may be busy (another copy is writing it) or half written: look again a few times before believing it.
                long s1 = FileStampTicks(paths);
                var text = ReadFileText(paths.SettingsFile, out var last);
                long s2 = FileStampTicks(paths);
                if (s1 != s2 && text is not null)
                {
                    var retry = ReadFileText(paths.SettingsFile, out last);
                    if (retry is not null) { text = retry; s1 = FileStampTicks(paths); }
                }
                if (text is null)
                {
                    // Could not read it at all just now: keep what was last read fine (and its original stamp), never fall back to defaults over a busy file.
                    Log.WriteOnce(last ?? new IOException("settings.json could not be read"), paths);
                    usedFallback = true;
                    if (_lastGoodJson is { } g) { stampTicks = _lastGoodStampTicks; return Normalize(g); }
                    return Unreadable();
                }
                stampTicks = s1;
                return Parse(paths, text, out _, ref stampTicks, ref usedFallback, holdsSettingsLock: false);
            }
            return LoadOrCreateUnderLock(paths, out stampTicks, out usedFallback);
        }
        catch (Exception ex) { Log.Write(ex, paths); }
        usedFallback = true;
        if (_lastGoodJson is { } g2) { stampTicks = _lastGoodStampTicks; return Normalize(g2); }
        return Unreadable();
    }

    /// <summary>
    /// Read the newest settings.json, change it and save it as ONE step that no other copy of Spotlight can interleave with (a named lock
    /// shared by the tray copy, the settings window and the area picker). Returns the new settings and whether the save worked.
    /// </summary>
    public static (Settings Settings, bool Saved) Edit(Action<Settings> change)
    {
        var (settings, saved, _) = EditWithStamp(change);
        return (settings, saved);
    }

    internal static (Settings Settings, bool Saved, long StampTicks) EditWithStamp(Action<Settings> change)
    {
        _problem = null;
        var paths = StoragePaths.TryResolve();
        if (paths is null)
        {
            Log.WriteOnce(new DirectoryNotFoundException("Local application data folder is unavailable."));
            return (Unreadable(), false, 0);
        }
        using var gate = new Mutex(false, Instance.SettingsLockName);
        bool held = false;
        try { held = gate.WaitOne(4000); }
        catch (AbandonedMutexException) { held = true; } // a copy died holding it: the file is intact (it is replaced whole)
        try
        {
            if (!held)
            {
                // Another copy still holds the lock: changing now could overwrite its newer choice. Do nothing and say so.
                Log.WriteOnce(new TimeoutException("settings.json was busy: the change was not applied"), paths);
                var fallback = Load(paths, out long stamp, out _);
                _problem = "Spotlight could not save that change because its settings file was busy. Please try again.";
                return (fallback, false, stamp);
            }
            string? current = null;
            if (File.Exists(paths.SettingsFile) && (current = ReadFileText(paths.SettingsFile, out var readError)) is null)
            {
                // The file exists but cannot be read right now: an edit built on defaults would overwrite the user's real choices.
                Log.WriteOnce(readError ?? new IOException("settings.json could not be read"), paths);
                var fallback = Load(paths, out long stamp, out _);
                _problem = "Spotlight could not save that change because its settings file could not be read just now. Please try again.";
                return (fallback, false, stamp);
            }
            bool backupFailed = false;
            bool unusedFallback = false;
            long editStamp = FileStampTicks(paths);
            var before = current is null
                ? LoadOrCreateLocked(paths, out editStamp, out unusedFallback)
                : Parse(paths, current, out backupFailed, ref editStamp, ref unusedFallback, holdsSettingsLock: true); // the text just read: no second read that could fall back to defaults
            if (backupFailed)
            {
                Log.WriteOnce(new IOException("settings.json could not be backed up to settings.bad.json: the change was not applied"), paths);
                _problem = "Spotlight could not back up its damaged settings file as settings.bad.json, so it kept the original file and did not save this change. Please try again.";
                return (before, false, FileStampTicks(paths));
            }
            if (before.Unavailable)
                return (before, false, 0);

            var candidate = Normalize(JsonSerializer.Serialize(before));
            change(candidate);
            bool saved = candidate.Save(paths);
            if (!saved)
                return (before, false, FileStampTicks(paths));
            return (candidate, true, FileStampTicks(paths));
        }
        finally { if (held) { try { gate.ReleaseMutex(); } catch { } } }
    }

    /// <summary>
    /// Reads the newest settings.json, applies one change, saves it, and tells the running tray copy to re-read it.
    /// Used by the settings window and the area picker, so neither overwrites what the other just saved.
    /// </summary>
    public static bool Change(Action<Settings> change)
    {
        var (_, saved) = Edit(change);
        if (saved)
        {
            try { using var e = new EventWaitHandle(false, EventResetMode.AutoReset, Instance.ReloadEventName); e.Set(); }
            catch (Exception ex) { Log.Write(ex); }
        }
        return saved;
    }

    /// <summary>
    /// Applies a setting change and reloads the resulting view without letting a subsequent Load overwrite
    /// an edit-refused problem message.
    /// </summary>
    internal static (Settings View, bool Saved, string? Problem, long StampTicks, bool UsedFallback) ChangeAndReload(Action<Settings> change)
    {
        bool saved = Change(change);
        string? problem = saved ? null : TakeProblem();
        var view = Load(out long stampTicks, out bool usedFallback);
        if (!saved)
        {
            problem ??= TakeProblem();
            TakeProblem();
        }
        return (view, saved, problem, stampTicks, usedFallback);
    }

    /// <summary>Reads settings.json text. A version 1.0.0 file (Strength, no DimPercent) keeps its darkness; a bad number is pulled into range.</summary>
    internal static Settings Normalize(string json)
    {
        var s = JsonSerializer.Deserialize<Settings>(json) ?? new Settings();
        bool hasPercent = JsonDocument.Parse(json).RootElement.TryGetProperty("DimPercent", out _);
        return Fix(s, hasPercent);
    }

    private static Settings Fix(Settings s, bool hasPercent)
    {
        if (!hasPercent && s.Strength is { } legacy) s.DimPercent = Strengths.FromLegacy(legacy);
        s.Strength = null;
        s.DimPercent = Strengths.Clamp(s.DimPercent);
        s.Tint = Tints.Names[Tints.IndexOf(s.Tint)];
        s.QuickBarTheme = QuickBarLayout.NormalizeTheme(s.QuickBarTheme);
        s.NeverDimApps = (s.NeverDimApps ?? new()).Where(x => !string.IsNullOrWhiteSpace(x)).Select(x => Rules.NormalizeApp(x)).Where(x => x.Length > 0).Distinct().ToList();
        if (!s.HasArea) s.Area = null;
        return s;
    }

    /// <summary>
    /// A damaged file: keep every field that still reads fine (one bad field must not cost the user all the others), save a copy of the
    /// damaged file as settings.bad.json, and remember a message so the tray can say so once.
    /// </summary>
    internal static Settings NormalizeTolerant(string json) => NormalizeTolerant(json, out _, requireBackup: false, paths: null);

    private static Settings NormalizeTolerant(string json, out bool backupFailed, bool requireBackup, StoragePaths? paths)
    {
        backupFailed = false;
        var s = new Settings(); bool hasPercent = false, skipped = false;
        try
        {
            using var doc = JsonDocument.Parse(json);
            if (doc.RootElement.ValueKind == JsonValueKind.Object)
            {
                var props = typeof(Settings).GetProperties()
                    .Where(p => p.CanWrite && !p.GetCustomAttributes(typeof(JsonIgnoreAttribute), false).Any(a => ((JsonIgnoreAttribute)a).Condition == JsonIgnoreCondition.Always))
                    .ToDictionary(p => p.Name, StringComparer.Ordinal);
                var seen = new HashSet<string>(StringComparer.Ordinal);
                foreach (var entry in doc.RootElement.EnumerateObject())
                {
                    if (!seen.Add(entry.Name)) skipped = true;
                    if (!props.TryGetValue(entry.Name, out var prop)) continue;
                    try
                    {
                        var val = JsonSerializer.Deserialize(entry.Value.GetRawText(), prop.PropertyType);
                        prop.SetValue(s, val);
                        if (prop.Name == "DimPercent") hasPercent = true;
                    }
                    catch (Exception) { skipped = true; }
                }
            }
            else skipped = true;
        }
        catch (JsonException) { skipped = true; }
        if (skipped || requireBackup)
        {
            paths ??= StoragePaths.TryResolve();
            if (paths is null || !Path.IsPathFullyQualified(paths.SettingsFile) || !Path.IsPathFullyQualified(paths.BadFile) || !Path.IsPathFullyQualified(paths.BadTmpFile))
            {
                backupFailed = true;
                _problem = "Spotlight could not read part of its settings file, and its local settings folder is unavailable.";
                return Fix(s, hasPercent);
            }
            string settingsPath = paths.SettingsFile;
            string badPath = paths.BadFile;
            string badTmp = paths.BadTmpFile;
            bool backedUp = false;
            bool wroteBadTmp = false;
            using var backupGate = new Mutex(false, Instance.BackupLockName);
            bool gateHeld = false;
            try { gateHeld = backupGate.WaitOne(1500); }
            catch (AbandonedMutexException) { gateHeld = true; }
            try
            {
                if (gateHeld)
                {
                    File.Copy(settingsPath, badTmp, true);
                    wroteBadTmp = true;
                    for (int i = 0; ; i++)
                    {
                        try { File.Move(badTmp, badPath, true); break; }
                        catch (Exception ex) when (i < 5 && (ex is IOException || ex is UnauthorizedAccessException)) { Thread.Sleep(30); }
                    }
                    backedUp = true;
                }
                else
                {
                    Log.WriteOnce(new TimeoutException("settings.bad.json backup lock was busy"), paths);
                }
            }
            catch (Exception ex)
            {
                Log.Write(ex, paths);
                if (wroteBadTmp) TryDeleteOwnedFile(badTmp);
            }
            finally { if (gateHeld) { try { backupGate.ReleaseMutex(); } catch { } } }
            backupFailed = !backedUp;
            if (backedUp)
            {
                _problem = "Spotlight could not read part of its settings file, so it used the usual choices for that part. A copy of the damaged file was saved next to it as settings.bad.json.";
                Log.Write(new InvalidDataException("settings.json was damaged; kept what could be read, saved settings.bad.json"), paths);
            }
            else
            {
                _problem = "Spotlight could not read part of its settings file, so it used the usual choices for that part, and could not save a backup copy as settings.bad.json.";
                Log.Write(new InvalidDataException("settings.json was damaged; kept what could be read, backup to settings.bad.json failed"), paths);
            }
        }
        return Fix(s, hasPercent);
    }

    public bool Save()
    {
        var paths = StoragePaths.TryResolve();
        if (paths is null)
        {
            Log.WriteOnce(new DirectoryNotFoundException("Local application data folder is unavailable."));
            _problem = "Spotlight could not save your settings just now (the settings folder is unavailable). Your last choices are still in use.";
            return false;
        }
        return Save(paths);
    }

    internal bool Save(StoragePaths paths)
    {
        if (paths is null || !Path.IsPathFullyQualified(paths.Dir) || !Path.IsPathFullyQualified(paths.SettingsFile) || !Path.IsPathFullyQualified(paths.SettingsTmpFile))
        {
            Log.WriteOnce(new DirectoryNotFoundException("Local application data folder is unavailable."));
            _problem = "Spotlight could not save your settings just now (the settings folder is unavailable). Your last choices are still in use.";
            return false;
        }
        string tmp = paths.SettingsTmpFile;
        string target = paths.SettingsFile;
        bool wroteTmp = false;
        try
        {
            Directory.CreateDirectory(paths.Dir);
            // Write a new file beside it and swap it in, so nobody ever reads half a file.
            string text = JsonSerializer.Serialize(this, new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(tmp, text);
            wroteTmp = true;
            long prevTicks = FileStampTicks(paths);
            // Move over the old file in one step (the name never goes missing, unlike File.Replace); another copy reading it at that
            // very moment can make the move fail briefly, so try a few times.
            for (int i = 0; ; i++)
            {
                try { File.Move(tmp, target, true); break; }
                catch (Exception ex) when (i < 5 && (ex is IOException || ex is UnauthorizedAccessException)) { Thread.Sleep(30); }
            }
            try
            {
                long nowTicks = File.GetLastWriteTimeUtc(target).Ticks;
                if (nowTicks <= prevTicks) File.SetLastWriteTimeUtc(target, new DateTime(prevTicks + 1, DateTimeKind.Utc));
            }
            catch { }
            _lastGoodJson = text;
            _lastGoodStampTicks = FileStampTicks(paths);
            return true;
        }
        catch (Exception ex)
        {
            Log.Write(ex, paths);
            if (wroteTmp) TryDeleteOwnedFile(tmp);
            _problem = "Spotlight could not save your settings just now (the file may be locked or the disk full). Your last choices are still in use.";
            return false;
        }
    }

    // "Start at sign-in" uses the per-user Run key, so it shows in Task Manager's Startup tab like any other app.
    // A test copy keeps its "startup entry" in a file in its own folder instead: it can never register at the real sign-in.
    public static bool IsTempCopy =>
        Environment.ProcessPath?.StartsWith(Path.GetTempPath(), StringComparison.OrdinalIgnoreCase) == true;

    public static bool StartsAtSignIn()
    {
        try
        {
            if (Instance.IsTest) return StoragePaths.TryResolve() is { } paths && File.Exists(paths.StartupFile) && File.ReadAllText(paths.StartupFile).Length > 0;
            using var key = Registry.CurrentUser.OpenSubKey(RunKey);
            return key?.GetValue(Instance.EntryName) is string s && s.Length > 0;
        }
        catch { return false; }
    }

    public static void SetStartAtSignIn(bool on)
    {
        StoragePaths? paths = null;
        try
        {
            if (Instance.IsTest)
            {
                paths = StoragePaths.TryResolve();
                if (paths is null) return;
                Directory.CreateDirectory(paths.Dir);
                if (on) File.WriteAllText(paths.StartupFile, $"\"{Environment.ProcessPath}\"");
                else if (File.Exists(paths.StartupFile)) File.Delete(paths.StartupFile);
                return;
            }
            using var key = Registry.CurrentUser.CreateSubKey(RunKey);
            if (on) key.SetValue(Instance.EntryName, $"\"{Environment.ProcessPath}\"");
            else key.DeleteValue(Instance.EntryName, false);
        }
        catch (Exception ex) { Log.Write(ex, paths); }
    }

    /// <summary>The installed copy is the one with the installer's uninstaller (unins000.exe) beside it.</summary>
    internal static bool IsInstalledCopy(string? exePath, Func<string, bool> fileExists) =>
        !string.IsNullOrEmpty(exePath) && Path.GetDirectoryName(exePath) is { Length: > 0 } d && fileExists(Path.Combine(d, "unins000.exe"));

    /// <summary>
    /// If start-at-sign-in is on but points at an old place (the install moved), point it at this copy.
    /// Only the installed copy may do this: a portable or test copy that merely runs must never take over the entry.
    /// </summary>
    public static void RefreshStartupPath()
    {
        StoragePaths? paths = null;
        try
        {
            string want = $"\"{Environment.ProcessPath}\"";
            if (Instance.IsTest)
            {
                paths = StoragePaths.TryResolve();
                if (paths is not null && File.Exists(paths.StartupFile) && File.ReadAllText(paths.StartupFile) is { Length: > 0 } t && t != want) File.WriteAllText(paths.StartupFile, want);
                return;
            }
            if (!IsInstalledCopy(Environment.ProcessPath, File.Exists)) return;
            using var key = Registry.CurrentUser.OpenSubKey(RunKey, writable: true);
            if (key?.GetValue(Instance.EntryName) is string s && s.Length > 0 && s != want) key.SetValue(Instance.EntryName, want);
        }
        catch (Exception ex) { Log.Write(ex, paths); }
    }
}

internal static class Log
{
    private static readonly HashSet<string> Seen = new();

    /// <summary>Logs each distinct error once (same type and message), so a repeating failure cannot flood log.txt. Returns true if it was new.</summary>
    public static bool WriteOnce(Exception ex, Settings.StoragePaths? paths = null)
    {
        bool isNew;
        lock (Seen) isNew = Seen.Add(ex.GetType().FullName + ":" + ex.Message);
        if (isNew) Write(ex, paths);
        return isNew;
    }

    public static void Write(Exception? ex, Settings.StoragePaths? paths = null)
    {
        try
        {
            paths ??= Settings.StoragePaths.TryResolve();
            if (paths is null || !Path.IsPathFullyQualified(paths.Dir) || !Path.IsPathFullyQualified(paths.LogFile)) return;
            Directory.CreateDirectory(paths.Dir);
            var logPath = paths.LogFile;
            if (File.Exists(logPath) && new FileInfo(logPath).Length > 200_000) File.Delete(logPath); // the log never grows without limit
            File.AppendAllText(logPath, $"{DateTime.Now:yyyy-MM-dd HH:mm:ss} {ex}{Environment.NewLine}");
        }
        catch { }
    }
}
