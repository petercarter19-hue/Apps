using System.Text.RegularExpressions;

namespace Glance;

/// <summary>
/// The names that tell Windows which copy of Glance this is: the single-copy lock, the quit signal, the settings folder,
/// the Start with Windows entry, the Start menu shortcut and the window titles.
///
/// Normally they are Glance's fixed names. For tests only, the environment variable <c>GLANCE_TEST_NS</c> (1 to 24 letters
/// or digits, made up by the test) gives a copy its own set of all of them. A test copy then can't see, replace or quit
/// the real Glance, and it never reads or writes the real settings, startup entry or shortcut.
/// <c>GLANCE_TEST_DIR</c> (a full path; only used together with <c>GLANCE_TEST_NS</c>) moves that copy's settings folder.
/// A bad value makes Glance refuse to start rather than quietly fall back to the real names.
/// </summary>
internal static class Instance
{
    private static readonly Regex NsPattern = new("^[A-Za-z0-9]{1,24}$", RegexOptions.Compiled);

    /// <summary>The test name, or null for the normal Glance.</summary>
    public static string? TestNs { get; } = Read("GLANCE_TEST_NS");
    public static bool IsTest => TestNs != null;

    private static string? TestDir { get; } = Read("GLANCE_TEST_DIR");

    public static bool IsValidNs(string? ns) => ns != null && NsPattern.IsMatch(ns);

    /// <summary>False when the test variables are set but unusable; the app then exits instead of guessing.</summary>
    public static bool EnvironmentIsUsable(out string problem) =>
        CheckEnvironment(Environment.GetEnvironmentVariable("GLANCE_TEST_NS"), Environment.GetEnvironmentVariable("GLANCE_TEST_DIR"), out problem);

    internal static bool CheckEnvironment(string? ns, string? dir, out string problem)
    {
        problem = "";
        if (!string.IsNullOrEmpty(ns) && !IsValidNs(ns)) { problem = "GLANCE_TEST_NS must be 1 to 24 letters or digits."; return false; }
        if (!string.IsNullOrEmpty(dir))
        {
            if (string.IsNullOrEmpty(ns)) { problem = "GLANCE_TEST_DIR needs GLANCE_TEST_NS."; return false; }
            if (!Path.IsPathFullyQualified(dir)) { problem = "GLANCE_TEST_DIR must be a full path."; return false; }
            if (OverlapsRealFolder(dir)) { problem = "GLANCE_TEST_DIR must not be, contain, or be inside the real Glance settings folder."; return false; }
        }
        return true;
    }

    internal static Func<Environment.SpecialFolder, string> FolderLookup { get; set; } = Environment.GetFolderPath;

    private static bool IsResolvedPath(string? path) => !string.IsNullOrWhiteSpace(path) && Path.IsPathFullyQualified(path);

    internal static bool TryGetRealStateDir(out string? dir)
    {
        string local = FolderLookup(Environment.SpecialFolder.LocalApplicationData);
        if (!IsResolvedPath(local)) { dir = null; return false; }
        dir = Path.Combine(local, "Glance");
        return true;
    }

    /// <summary>The real settings folder, %LocalAppData%\Glance.</summary>
    internal static string RealStateDir => TryGetRealStateDir(out string? dir) && dir != null ? dir : "";

    private static bool OverlapsRealFolder(string dir)
    {
        if (!TryGetRealStateDir(out string? real) || real == null) return false;
        string a = Normalize(dir), b = Normalize(real);
        return a == b || a.StartsWith(b + "\\", StringComparison.OrdinalIgnoreCase) || b.StartsWith(a + "\\", StringComparison.OrdinalIgnoreCase);
    }

    private static string Normalize(string path)
    {
        try { return Path.GetFullPath(path).TrimEnd('\\', '/').ToLowerInvariant(); }
        catch { return path.TrimEnd('\\', '/').ToLowerInvariant(); }
    }

    private static string? Read(string name)
    {
        string? v = Environment.GetEnvironmentVariable(name);
        return string.IsNullOrEmpty(v) ? null : v;
    }

    private static string Suffix => TestNs == null ? "" : "." + TestNs;

    public static string MutexName => "Glance.SingleInstance.v1" + Suffix;
    public static string QuitEventName => "Glance.Quit.v1" + Suffix;
    public static string CardTitle => TestNs == null ? "Glance" : $"Glance [{TestNs}]";
    public static string TrayTitle => TestNs == null ? "Glance tray" : $"Glance tray [{TestNs}]";

    /// <summary>Name of the Start with Windows value and of the Start menu shortcut.</summary>
    public static string EntryName => TestNs == null ? "Glance" : "Glance-test-" + TestNs;

    internal static bool TryGetStateDir(out string? dir) => TryGetStateDir(TestNs, TestDir, out dir);

    internal static bool TryGetStateDir(string? testNs, string? testDir, out string? dir)
    {
        if (string.IsNullOrEmpty(testNs)) return TryGetRealStateDir(out dir);
        if (!string.IsNullOrEmpty(testDir))
        {
            if (!IsResolvedPath(testDir)) { dir = null; return false; }
            dir = testDir;
            return true;
        }
        string local = FolderLookup(Environment.SpecialFolder.LocalApplicationData);
        if (!IsResolvedPath(local)) { dir = null; return false; }
        dir = Path.Combine(local, "Glance-test-" + testNs);
        return true;
    }

    internal static bool TryGetShortcutDir(out string? dir) => TryGetShortcutDir(TestNs, TestDir, out dir);

    internal static bool TryGetShortcutDir(string? testNs, string? testDir, out string? dir)
    {
        if (string.IsNullOrEmpty(testNs))
        {
            string programs = FolderLookup(Environment.SpecialFolder.Programs);
            if (!IsResolvedPath(programs)) { dir = null; return false; }
            dir = programs;
            return true;
        }
        if (!TryGetStateDir(testNs, testDir, out string? stateDir) || stateDir == null) { dir = null; return false; }
        dir = Path.Combine(stateDir, "StartMenu");
        return true;
    }

    public static string StateDir => TryGetStateDir(out string? dir) && dir != null ? dir : "";

    /// <summary>The Start menu's own folder for the normal copy; a test copy keeps its shortcut inside its own test folder.</summary>
    public static string ShortcutDir => TryGetShortcutDir(out string? dir) && dir != null ? dir : "";
}
