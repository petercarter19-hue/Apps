using System.Text.Json;

namespace Spotlight;

/// <summary>
/// Tracks whether Windows actually applied screen-sharing exclusion (SetWindowDisplayAffinity) to one window,
/// so a rejected call never looks applied and can be retried after a display change.
/// </summary>
internal sealed class CaptureExclusionTarget
{
    public bool Desired { get; private set; }
    public bool Applied { get; private set; }
    public bool Matches => Applied == Desired;

    public bool Apply(bool desired, Func<bool, bool> setAffinity)
    {
        Desired = desired;
        if (Applied == desired) return true;
        if (!setAffinity(desired)) return false;
        Applied = desired;
        return true;
    }

    public bool Retry(Func<bool, bool> setAffinity) => Apply(Desired, setAffinity);
}

/// <summary>
/// Tracks screen-sharing exclusion for both windows of the quick bar (the pill/panel and its separate shadow window).
/// Exclusion counts as applied only when both windows match the requested state.
/// </summary>
internal sealed class QuickBarCaptureState
{
    public CaptureExclusionTarget Bar { get; } = new();
    public CaptureExclusionTarget Shadow { get; } = new();
    public bool Desired { get; private set; }

    public bool IsApplied => Desired == Bar.Applied && Desired == Shadow.Applied;
    public bool IsExcluded => Bar.Applied && Shadow.Applied;

    public bool Apply(bool desired, Func<bool, bool> setBarAffinity, Func<bool, bool> setShadowAffinity)
    {
        Desired = desired;
        bool barOk = Bar.Apply(desired, setBarAffinity);
        bool shadowOk = Shadow.Apply(desired, setShadowAffinity);
        return barOk && shadowOk;
    }

    public bool Retry(Func<bool, bool> setBarAffinity, Func<bool, bool> setShadowAffinity) =>
        Apply(Desired, setBarAffinity, setShadowAffinity);
}

internal enum CaptureExclusionOutcome
{
    Unverified = 0,
    Pending = 1,
    ConfirmedOn = 2,
    ConfirmedOff = 3,
    FailedOn = 4,
    FailedOff = 5,
}

internal sealed record CaptureStatusSnapshot(
    int TrayPid,
    long TrayStartTimeUtcTicks,
    long SettingsStampTicks,
    bool Requested,
    CaptureExclusionOutcome Outcome);

internal static class CaptureStatusStore
{
    private static bool TryFullPath(string? path, out string fullPath)
    {
        fullPath = "";
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path)) return false;
        try
        {
            fullPath = Path.GetFullPath(path);
            return Path.IsPathFullyQualified(fullPath);
        }
        catch
        {
            return false;
        }
    }

    private static void TryDeleteOwnedFile(string fullPath)
    {
        try
        {
            if (!string.IsNullOrWhiteSpace(fullPath) && Path.IsPathFullyQualified(fullPath) && File.Exists(fullPath))
                File.Delete(fullPath);
        }
        catch { }
    }

    public static bool Write(string path, CaptureStatusSnapshot snapshot)
    {
        if (!TryFullPath(path, out string fullPath)) return false;
        string tmp = fullPath + ".tmp";
        bool wroteTmp = false;
        try
        {
            string? dir = Path.GetDirectoryName(fullPath);
            if (string.IsNullOrWhiteSpace(dir) || !Path.IsPathFullyQualified(dir)) return false;
            Directory.CreateDirectory(dir);
            string json = JsonSerializer.Serialize(snapshot);
            File.WriteAllText(tmp, json);
            wroteTmp = true;
            for (int i = 0; ; i++)
            {
                try { File.Move(tmp, fullPath, true); break; }
                catch (Exception ex) when (i < 5 && (ex is IOException or UnauthorizedAccessException)) { Thread.Sleep(20); }
            }
            return true;
        }
        catch
        {
            if (wroteTmp) TryDeleteOwnedFile(tmp);
            return false;
        }
    }

    /// <summary>
    /// Atomically publishes <paramref name="snapshot"/>. Marks status stale before writing and clears the stale signal
    /// only when replacement succeeds; on failure keeps status invalidated and tries to remove the old snapshot file.
    /// </summary>
    public static bool Publish(string path, CaptureStatusSnapshot snapshot, Action markStale, Action clearStale)
    {
        markStale();
        if (!TryFullPath(path, out string fullPath)) return false;
        if (Write(fullPath, snapshot))
        {
            clearStale();
            return true;
        }
        TryDeleteOwnedFile(fullPath);
        return false;
    }

    public static (CaptureStatusSnapshot? Snapshot, bool ReadError) Read(string path)
    {
        if (!TryFullPath(path, out string fullPath)) return (null, true);
        try
        {
            if (!File.Exists(fullPath)) return (null, false);
            string? json = null;
            Exception? last = null;
            for (int i = 0; i < 3 && json is null; i++)
            {
                try { json = File.ReadAllText(fullPath); }
                catch (IOException ex) { last = ex; Thread.Sleep(15); }
                catch (UnauthorizedAccessException ex) { last = ex; Thread.Sleep(15); }
            }
            if (json is null) return (null, last is not null);
            var snapshot = JsonSerializer.Deserialize<CaptureStatusSnapshot>(json);
            if (snapshot is null || !Enum.IsDefined(snapshot.Outcome)) return (null, true);
            return (snapshot, false);
        }
        catch { return (null, true); }
    }

    public static void TryDelete(string path)
    {
        if (!TryFullPath(path, out string fullPath)) return;
        TryDeleteOwnedFile(fullPath);
        TryDeleteOwnedFile(fullPath + ".tmp");
    }
}

internal static class SettingsWatchPolicy
{
    public const long RetryIntervalTicks = TimeSpan.TicksPerMillisecond * 750;

    public static bool ShouldReload(
        bool viewUnavailable,
        bool viewUsedFallback,
        long knownFileStampTicks,
        long diskStampTicks,
        bool pausedChanged,
        bool startupChanged,
        long nowUtcTicks,
        long lastCheckUtcTicks)
    {
        if (diskStampTicks != knownFileStampTicks || pausedChanged || startupChanged)
            return true;
        if (viewUnavailable || viewUsedFallback)
            return nowUtcTicks - lastCheckUtcTicks >= RetryIntervalTicks;
        return false;
    }
}

internal static class CaptureExclusionEvaluator
{
    public static CaptureExclusionOutcome EvaluateRuntime(bool settingsAvailable, bool requested, bool overlaysApplied, bool barApplied)
    {
        if (!settingsAvailable) return CaptureExclusionOutcome.Unverified;
        bool allOk = overlaysApplied && barApplied;
        if (requested) return allOk ? CaptureExclusionOutcome.ConfirmedOn : CaptureExclusionOutcome.FailedOn;
        return allOk ? CaptureExclusionOutcome.ConfirmedOff : CaptureExclusionOutcome.FailedOff;
    }

    public static CaptureExclusionOutcome ResolveForSettings(
        bool settingsAvailable,
        bool requested,
        long settingsStampTicks,
        CaptureStatusSnapshot? snapshot,
        bool statusReadError,
        bool statusInvalidated,
        bool trayAlive,
        Func<int, long, bool>? isProcessAlive = null)
    {
        if (!settingsAvailable || statusInvalidated || statusReadError || snapshot is null || !trayAlive)
            return CaptureExclusionOutcome.Unverified;
        if (snapshot.TrayPid <= 0 || snapshot.TrayStartTimeUtcTicks <= 0 ||
            (isProcessAlive is not null && !isProcessAlive(snapshot.TrayPid, snapshot.TrayStartTimeUtcTicks)))
            return CaptureExclusionOutcome.Unverified;
        if (settingsStampTicks <= 0)
            return CaptureExclusionOutcome.Unverified;
        if (snapshot.Requested != requested || snapshot.SettingsStampTicks != settingsStampTicks)
            return CaptureExclusionOutcome.Pending;
        if (snapshot.Outcome == CaptureExclusionOutcome.Pending)
            return CaptureExclusionOutcome.Pending;
        if (snapshot.Outcome == CaptureExclusionOutcome.Unverified)
            return CaptureExclusionOutcome.Unverified;
        if (requested)
        {
            return snapshot.Outcome is CaptureExclusionOutcome.ConfirmedOn or CaptureExclusionOutcome.FailedOn
                ? snapshot.Outcome
                : CaptureExclusionOutcome.Unverified;
        }
        return snapshot.Outcome is CaptureExclusionOutcome.ConfirmedOff or CaptureExclusionOutcome.FailedOff
            ? snapshot.Outcome
            : CaptureExclusionOutcome.Unverified;
    }
}

/// <summary>Tracks whether a failed screen-sharing exclusion request (on or off) still needs a user notification.</summary>
internal sealed class CaptureExclusionNotice
{
    private CaptureExclusionOutcome? _lastNotifiedFailure;

    public CaptureExclusionOutcome Outcome { get; private set; } = CaptureExclusionOutcome.Unverified;

    /// <summary>Returns true when entering FailedOn or FailedOff and the user has not been notified for that failure outcome yet.</summary>
    public bool Update(bool settingsAvailable, bool requested, bool overlaysApplied, bool barApplied)
    {
        Outcome = CaptureExclusionEvaluator.EvaluateRuntime(settingsAvailable, requested, overlaysApplied, barApplied);
        if (Outcome is CaptureExclusionOutcome.FailedOn or CaptureExclusionOutcome.FailedOff)
        {
            if (_lastNotifiedFailure == Outcome) return false;
            _lastNotifiedFailure = Outcome;
            return true;
        }
        _lastNotifiedFailure = null;
        return false;
    }
}

internal static class CaptureExclusionText
{
    public const string ConfirmedOnNote = "Others on your shared screen see no dimming.";
    public const string ConfirmedOffNote = "Off. Dimming and the quick bar appear on shared screens.";
    public const string PendingNote = "Checking screen-sharing status with Spotlight...";
    public const string FailedOnNote = "Windows would not hide the dimming or quick bar from screen sharing right now, so they may still be visible. Spotlight will try again if your screens change.";
    public const string FailedOffNote = "Windows would not turn off screen-sharing hiding for every Spotlight window right now, so dimming or the quick bar may stay hidden. Spotlight will try again if your screens change.";
    public const string UnverifiedNote = "Screen-sharing status could not be confirmed with Spotlight right now.";

    public const string FailedOnBalloon = "Windows would not hide Spotlight from screen sharing right now, so the dimming or quick bar may still be visible. Spotlight will try again if your screens change.";
    public const string FailedOffBalloon = "Windows would not turn off screen-sharing hiding for every Spotlight window right now, so dimming or the quick bar may stay hidden. Spotlight will try again if your screens change.";

    public static (string Note, bool IsProblem) DescribeForSettings(CaptureExclusionOutcome outcome) => outcome switch
    {
        CaptureExclusionOutcome.ConfirmedOn => (ConfirmedOnNote, false),
        CaptureExclusionOutcome.ConfirmedOff => (ConfirmedOffNote, false),
        CaptureExclusionOutcome.Pending => (PendingNote, false),
        CaptureExclusionOutcome.FailedOn => (FailedOnNote, true),
        CaptureExclusionOutcome.FailedOff => (FailedOffNote, true),
        _ => (UnverifiedNote, true),
    };

    public static string? BalloonForOutcome(CaptureExclusionOutcome outcome) => outcome switch
    {
        CaptureExclusionOutcome.FailedOn => FailedOnBalloon,
        CaptureExclusionOutcome.FailedOff => FailedOffBalloon,
        _ => null,
    };
}
