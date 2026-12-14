// Safety tests for Glance's End button and its test-copy isolation.
//
// These compile the REAL source files (src\ProcessKiller.cs, ProcessRules.cs, Instance.cs, Settings.cs ...) and run them against a
// fake Windows (FakeApi): made-up processes, made-up owners, and a list that records what would have been ended.
// Nothing real is ever ended. The one live check at the end starts a harmless ping.exe that this test launches itself,
// ends exactly that process (by number and start time), and cleans up in a finally block.
//
//   dotnet run --project tools\Tests -c Release
//
// Exit code = number of failed checks.
using System.Diagnostics;
using System.Drawing;
using System.Reflection;
using System.Security.Principal;
using System.Windows.Forms;
using Glance;

bool runLive = !args.Contains("--no-live", StringComparer.OrdinalIgnoreCase);

// A test copy gets its own names for everything, so nothing here can touch the real Glance, its settings, startup entry or shortcut.
string unitNs = "unit" + Guid.NewGuid().ToString("N")[..8];
string unitDir = Path.Combine(Path.GetTempPath(), "glance-unit-" + unitNs);
Environment.SetEnvironmentVariable("GLANCE_TEST_NS", unitNs);
Environment.SetEnvironmentVariable("GLANCE_TEST_DIR", unitDir);
if (!Instance.IsTest || Instance.TestNs != unitNs) { Console.WriteLine("Refusing to run: test names did not take effect."); return 99; }

int failures = 0, passes = 0;
void Test(string name, Action body)
{
    bool ok;
    try { body(); ok = true; }
    catch (Exception ex) { ok = false; Console.WriteLine($"      {ex.GetType().Name}: {ex.Message}"); }
    Console.WriteLine($"{(ok ? "PASS" : "FAIL")}  {name}");
    if (ok) passes++; else failures++;
}
void Expect(bool condition, string what) { if (!condition) throw new Exception("expected: " + what); }

const string Me = "S-1-5-21-1111111111-2222222222-3333333333-1001";
const string Other = "S-1-5-21-1111111111-2222222222-3333333333-1002";
const string Admin = "S-1-5-21-1111111111-2222222222-3333333333-500";

FakeApi Fresh()
{
    var f = new FakeApi();
    ProcessKiller.Api = f;
    return f;
}
FakeApi.P Mine(FakeApi f, int pid, long created, string exe = "notepad") => f.Add(pid, created, session: 1, owner: Me, exe);

try
{
    // ---------------------------------------------------------------- G1: Kill (the one place a process is ended)
    Test("Kill: own process is ended (control)", () =>
    {
        var f = Fresh(); Mine(f, 20101, 1000);
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20101, 1000) });
        Expect(r.Killed == 1 && f.Terminated.SequenceEqual(new[] { 20101 }), "own process ended");
    });

    Test("G1 Kill: foreign owner is refused, never ended", () =>
    {
        var f = Fresh(); f.Add(20102, 2000, session: 1, owner: Other, "notepad");
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20102, 2000) });
        Expect(f.Terminated.Count == 0, "nothing ended");
        Expect(r.Refused == 1 && r.Killed == 0, "counted as refused");
    });

    Test("G1 Kill: unknown owner fails closed (needs admin to look, never ended here)", () =>
    {
        var f = Fresh(); f.Add(20103, 3000, session: 1, owner: null, "notepad");
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20103, 3000) });
        Expect(f.Terminated.Count == 0, "nothing ended");
        Expect(r.Denied == 1 && r.Killed == 0, "counted as denied");
    });

    Test("G1 Kill: owner compare ignores letter case", () =>
    {
        var f = Fresh(); f.Add(20104, 1, session: 1, owner: Me.ToLowerInvariant(), "notepad");
        Expect(ProcessKiller.Kill(new[] { new ProcessKiller.Target(20104, 1) }).Killed == 1, "same account in other case is still the same account");
    });

    Test("G1 Kill: foreign sign-in session is refused", () =>
    {
        var f = Fresh(); f.Add(20105, 5, session: 7, owner: Me, "notepad");
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20105, 5) });
        Expect(f.Terminated.Count == 0 && r.Refused == 1, "refused");
    });

    Test("G1 Kill: unknown session fails closed", () =>
    {
        var f = Fresh(); var p = Mine(f, 20106, 6); p.SessionUnknown = true;
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20106, 6) });
        Expect(f.Terminated.Count == 0 && r.Denied == 1, "denied");
    });

    Test("G1 Kill: if Glance can't tell who it is running as, nothing is ended", () =>
    {
        var f = Fresh(); Mine(f, 20107, 7); f.CurrentSid = null;
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20107, 7) });
        Expect(f.Terminated.Count == 0 && r.Refused == 1, "refused");
    });

    Test("G1 Kill: owner is read from the same open handle, right before ending it", () =>
    {
        var f = Fresh(); Mine(f, 20108, 8);
        ProcessKiller.Kill(new[] { new ProcessKiller.Target(20108, 8) });
        int created = f.Calls.FindIndex(c => c.StartsWith("GetCreated"));
        int owner = f.Calls.FindIndex(c => c.StartsWith("OwnerSid"));
        int term = f.Calls.FindIndex(c => c.StartsWith("Terminate"));
        Expect(created >= 0 && owner > created && term == owner + 1, "start time, then owner, then ending, with nothing in between");
        string handle = f.Calls[owner].Split(' ')[1];
        Expect(f.Calls[created].EndsWith(handle) && f.Calls[term].EndsWith(handle), "all on one handle");
        Expect(f.Calls.Count(c => c.StartsWith("Open ")) == 1, "the process is opened once");
    });

    Test("Kill: wrong start time leaves the process alone", () =>
    {
        var f = Fresh(); Mine(f, 20109, 1000);
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20109, 1001) });
        Expect(f.Terminated.Count == 0 && r.Gone == 1, "left alone");
    });

    Test("Kill: Windows parts and Explorer are skipped (Explorer only when asked)", () =>
    {
        var f = Fresh(); Mine(f, 20110, 1, "lsass"); Mine(f, 20111, 2, "explorer");
        ProcessKiller.Kill(new[] { new ProcessKiller.Target(20110, 1), new ProcessKiller.Target(20111, 2) });
        Expect(f.Terminated.Count == 0, "nothing ended");
        ProcessKiller.Kill(new[] { new ProcessKiller.Target(20111, 2) }, allowExplorer: true);
        Expect(f.Terminated.SequenceEqual(new[] { 20111 }), "explorer ended when allowed");
        Mine(f, 20112, 3, "lsass");
        ProcessKiller.Kill(new[] { new ProcessKiller.Target(20112, 3) }, allowExplorer: true);
        Expect(!f.Terminated.Contains(20112), "protected parts are never ended, even when Explorer is allowed");
    });

    Test("Kill: process that can't be opened is counted, not ended", () =>
    {
        var f = Fresh(); Mine(f, 20113, 1).OpenDenied = true;
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(20113, 1), new ProcessKiller.Target(29999, 1) });
        Expect(r.Denied == 1 && r.Gone == 1 && f.Terminated.Count == 0, "denied and gone");
    });

    // ---------------------------------------------------------------- G1: CollectTree (the row and its children)
    Test("G1 CollectTree: only this user's newer, allowed same-session children come along (control)", () =>
    {
        var f = Fresh();
        var procs = new Dictionary<int, ProcInfo>
        {
            [10101] = new(1, 100, 1, "app", Me),
            [10102] = new(10101, 101, 1, "child", Me),
            [10103] = new(10101, 99, 1, "older-unrelated", Me),
            [10104] = new(10101, 102, 1, "explorer", Me),
            [10105] = new(10101, 102, 1, "lsass", Me),
            [10106] = new(10101, 102, 7, "other-session", Me),
        };
        var tree = ProcessKiller.CollectTree(new[] { 10101 }, procs);
        Expect(tree.SequenceEqual(new[] { new ProcessKiller.Target(10101, 100), new ProcessKiller.Target(10102, 101) }), "root and the one good child");
    });

    Test("G1 CollectTree: a row owned by someone else gives nothing to end", () =>
    {
        Fresh();
        var procs = new Dictionary<int, ProcInfo> { [10201] = new(1, 100, 1, "app", Other), [10202] = new(10201, 101, 1, "child", Me) };
        Expect(ProcessKiller.CollectTree(new[] { 10201 }, procs).Count == 0, "foreign root and its children dropped");
    });

    Test("G1 CollectTree: a foreign-owned child, and everything under it, is dropped", () =>
    {
        Fresh();
        var procs = new Dictionary<int, ProcInfo>
        {
            [10301] = new(1, 100, 1, "app", Me),
            [10302] = new(10301, 101, 1, "run-as-other-user", Other),
            [10303] = new(10302, 102, 1, "grandchild", Me),
            [10304] = new(10301, 103, 1, "good-child", Me),
        };
        var tree = ProcessKiller.CollectTree(new[] { 10301 }, procs);
        Expect(tree.Select(t => t.Pid).OrderBy(x => x).SequenceEqual(new[] { 10301, 10304 }), "only the user's own");
    });

    Test("G1 CollectTree + Kill: a child whose owner is unknown is never ended", () =>
    {
        var f = Fresh();
        f.Add(10401, 100, 1, Me, "app"); f.Add(10402, 101, 1, null, "mystery-child");
        var procs = new Dictionary<int, ProcInfo> { [10401] = new(1, 100, 1, "app", Me), [10402] = new(10401, 101, 1, "mystery-child", null) };
        var tree = ProcessKiller.CollectTree(new[] { 10401 }, procs);
        var r = ProcessKiller.Kill(tree);
        Expect(f.Terminated.SequenceEqual(new[] { 10401 }) && r.Killed == 1 && r.Denied == 1, "the app ends; the unknown child is refused");
    });

    Test("G1 CollectTree: if Glance can't tell who it is running as, nothing is collected", () =>
    {
        var f = Fresh(); f.CurrentSid = null;
        var procs = new Dictionary<int, ProcInfo> { [10501] = new(1, 100, 1, "app", Me) };
        Expect(ProcessKiller.CollectTree(new[] { 10501 }, procs).Count == 0, "empty");
    });

    Test("CollectTree: missing start time or another session's row is dropped", () =>
    {
        Fresh();
        var procs = new Dictionary<int, ProcInfo> { [10601] = new(1, 0, 1, "unknown", Me), [10602] = new(1, 5, 9, "far", Me) };
        Expect(ProcessKiller.CollectTree(new[] { 10601, 10602 }, procs).Count == 0, "dropped");
    });

    // ---------------------------------------------------------------- G1: the elevated helper (--end)
    Test("G1 EndFromArgs: foreign owner is refused and reported", () =>
    {
        var f = Fresh(); f.Add(30101, 4000, 1, Other, "notepad");
        int refused = ProcessKiller.EndFromArgs(new[] { "--user", Me, "30101:4000" });
        Expect(f.Terminated.Count == 0 && refused == 1, "not ended, exit code says refused");
    });

    Test("G1 EndFromArgs: unknown owner fails closed", () =>
    {
        var f = Fresh(); f.Add(30102, 4000, 1, null, "notepad");
        int refused = ProcessKiller.EndFromArgs(new[] { "--user", Me, "30102:4000" });
        Expect(f.Terminated.Count == 0 && refused == 1, "not ended, exit code says refused");
    });

    Test("G1 EndFromArgs: another sign-in session is refused", () =>
    {
        var f = Fresh(); f.Add(30103, 4000, 5, Me, "notepad");
        int refused = ProcessKiller.EndFromArgs(new[] { "--user", Me, "30103:4000" });
        Expect(f.Terminated.Count == 0 && refused == 1, "not ended");
    });

    Test("EndFromArgs: own process is ended; wrong start time and junk arguments are not", () =>
    {
        var f = Fresh(); Mine(f, 30104, 4000);
        Expect(ProcessKiller.EndFromArgs(new[] { "--user", Me, "30104:4001", "junk", "30104", "x:y", "30104:0", "30104:-5" }) == 0 && f.Terminated.Count == 0, "wrong time and junk: nothing ended");
        Expect(ProcessKiller.EndFromArgs(new[] { "--user", Me, "30104:4000" }) == 0 && f.Terminated.SequenceEqual(new[] { 30104 }), "right time: ended");
    });

    // ---------------------------------------------------------------- round 2: the elevated helper acts for the person who asked
    Test("R2-1 EndFromArgs: a different administrator approved the prompt: the asking user's process is ended, the admin's own is not", () =>
    {
        var f = Fresh(); f.CurrentSid = Admin;                       // the helper runs as the administrator who typed credentials
        f.Add(31001, 100, 1, Me, "notepad");                         // the person who clicked End
        f.Add(31002, 200, 1, Admin, "mspaint");                      // the administrator's own program in the same session
        int refused = ProcessKiller.EndFromArgs(new[] { "--user", Me, "31001:100", "31002:200" });
        Expect(f.Terminated.SequenceEqual(new[] { 31001 }), "only the asking user's process is ended");
        Expect(refused == 1, "the administrator's process is reported as refused");
    });

    Test("R2-1 EndFromArgs: with no --user nothing is ended and the exit code says so", () =>
    {
        var f = Fresh(); Mine(f, 31003, 100);
        int code = ProcessKiller.EndFromArgs(new[] { "31003:100" });
        Expect(f.Terminated.Count == 0 && code >= 1, "fails closed");
    });

    Test("R2-1 EndFromArgs: a missing, repeated, system or malformed --user fails closed", () =>
    {
        var f = Fresh(); Mine(f, 31004, 100);
        string[][] bad =
        {
            new[] { "--user", "31004:100" },                                   // no value: the pair is eaten as the value
            new[] { "--user" },
            new[] { "--user", "", "31004:100" },
            new[] { "--user", "junk", "31004:100" },
            new[] { "--user", "S-1-5-18", "31004:100" },                       // SYSTEM
            new[] { "--user", "S-1-5-32-544", "31004:100" },                   // built-in Administrators group
            new[] { "--user", "S-1-1-0", "31004:100" },                        // Everyone
            new[] { "--user", Me + "-9", "31004:100" },                        // one number too many
            new[] { "--user", Me + " ", "31004:100" },
            new[] { "--user", Me, "--user", Me, "31004:100" },                 // repeated
        };
        foreach (var args in bad)
        {
            int code = ProcessKiller.EndFromArgs(args);
            Expect(f.Terminated.Count == 0 && code >= 1, "fails closed for: " + string.Join(" ", args));
        }
        Expect(ProcessKiller.EndFromArgs(new[] { "--USER", Me, "31004:100" }) == 0 && f.Terminated.SequenceEqual(new[] { 31004 }), "a good --user (any letter case) works");
    });

    // NEWAPI-BEGIN
    Test("R2-1 Account ids: only people's accounts are accepted", () =>
    {
        Expect(ProcessRules.IsAccountSid(Me) && ProcessRules.IsAccountSid(Admin) && ProcessRules.IsAccountSid("S-1-12-1-1-2-3-4"), "good ones");
        Expect(!ProcessRules.IsAccountSid(null) && !ProcessRules.IsAccountSid("") && !ProcessRules.IsAccountSid("S-1-5-18") && !ProcessRules.IsAccountSid("S-1-5-21-1-2-3"), "bad ones");
    });

    // NEWAPI-END

    // NEWAPI-BEGIN
    Test("R2-1 KillElevated's command line carries the asking user's id, and the helper reads it back", () =>
    {
        var f = Fresh(); Mine(f, 31005, 555);
        string? args = ProcessKiller.BuildEndArguments(Me, new[] { new ProcessKiller.Target(31005, 555) });
        Expect(args == "--end --user " + Me + " 31005:555", "command line: " + args);
        Expect(ProcessKiller.BuildEndArguments(null, new[] { new ProcessKiller.Target(1, 2) }) == null, "no id, no command line");
        Expect(ProcessKiller.BuildEndArguments("S-1-5-18", new[] { new ProcessKiller.Target(1, 2) }) == null, "SYSTEM is never the asking user");
        Expect(ProcessKiller.EndFromArgs(args!.Split(' ').Skip(1)) == 0 && f.Terminated.SequenceEqual(new[] { 31005 }), "helper ends the process");
    });
    // NEWAPI-END

    Test("R2-2 Kill: a program whose name Windows won't give is not ended", () =>
    {
        var f = Fresh(); Mine(f, 31101, 1, ""); Mine(f, 31102, 2, "  ");
        var r = ProcessKiller.Kill(new[] { new ProcessKiller.Target(31101, 1), new ProcessKiller.Target(31102, 2) });
        Expect(f.Terminated.Count == 0 && r.Denied == 2 && r.Killed == 0, "denied, nothing ended");
        Expect(ProcessKiller.EndFromArgs(new[] { "--user", Me, "31101:1" }) >= 1 && f.Terminated.Count == 0, "and not by the admin helper either");
    });

    // ---------------------------------------------------------------- round 2: test copies stay out of the real startup key and the real folder
    Test("R2-4 Settings: a test copy keeps its startup entry in its own folder and never writes the real Run key", () =>
    {
        const string runPath = @"Software\Microsoft\Windows\CurrentVersion\Run";
        string Snapshot()
        {
            using var key = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(runPath);
            return string.Join("\n", (key?.GetValueNames() ?? Array.Empty<string>()).OrderBy(n => n).Select(n => n + "=" + key!.GetValue(n)));
        }
        string before = Snapshot();
        try
        {
            Directory.CreateDirectory(unitDir);
            Settings.SetStartWithWindows(true);
            Expect(Settings.StartsWithWindows(), "the test copy sees its own entry");
            Expect(File.Exists(Path.Combine(unitDir, "startup-entry.txt")), "kept in the test folder");
            File.WriteAllText(Path.Combine(unitDir, "startup-entry.txt"), "\"C:\\Old\\Place\\Glance.exe\"");
            Settings.RefreshStartupPath();
            Expect(File.ReadAllText(Path.Combine(unitDir, "startup-entry.txt")) == $"\"{Environment.ProcessPath}\"", "a moved copy repoints its own entry");
            Expect(Snapshot() == before, "the real Run key is untouched");
            Settings.SetStartWithWindows(false);
            Expect(!Settings.StartsWithWindows() && Snapshot() == before, "turning it off works and the real Run key is still untouched");
        }
        finally
        {
            // Safety net only: if this ever ran against code that writes the real key, take our own made-up value back out.
            try { using var k = Microsoft.Win32.Registry.CurrentUser.OpenSubKey(runPath, true); k?.DeleteValue(Instance.EntryName, false); } catch { }
        }
    });

    Test("R2-5 Instance: GLANCE_TEST_DIR can't be the real Glance folder, inside it, or contain it", () =>
    {
        string real = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Glance");
        string? saved = Environment.GetEnvironmentVariable("GLANCE_TEST_DIR");
        try
        {
            foreach (var bad in new[] { real, real + "\\", real.ToUpperInvariant(), Path.Combine(real, "sub"), Path.Combine(real, "..", "Glance"), Path.Combine(real, "..", "Glance", "x", ".."), Path.GetDirectoryName(real)! })
            {
                Environment.SetEnvironmentVariable("GLANCE_TEST_DIR", bad);
                Expect(!Instance.EnvironmentIsUsable(out string why) && why.Length > 0, "refused: " + bad);
            }
            Environment.SetEnvironmentVariable("GLANCE_TEST_DIR", Path.Combine(Path.GetTempPath(), "glance-ok-folder"));
            Expect(Instance.EnvironmentIsUsable(out _), "an unrelated folder is fine");
            Environment.SetEnvironmentVariable("GLANCE_TEST_DIR", real + "-test-other");
            Expect(Instance.EnvironmentIsUsable(out _), "a sibling with a similar name is fine");
        }
        finally { Environment.SetEnvironmentVariable("GLANCE_TEST_DIR", saved); }
    });

    // ---------------------------------------------------------------- G1: Explorer restart
    Test("G1 Explorer restart: a foreign-owned Explorer is not ended, from the list or if forced in", () =>
    {
        var f = Fresh(); f.Add(40101, 10, 1, Other, "explorer");
        var procs = new Dictionary<int, ProcInfo> { [40101] = new(1, 10, 1, "explorer", Other) };
        var targets = ProcessKiller.ExplorerTargets(new[] { 40101 }, procs);
        Expect(targets.Count == 0, "not even listed");
        f.ExplorerRunning = true;
        ProcessKiller.RestartExplorerNow(new[] { new ProcessKiller.Target(40101, 10) });
        Expect(f.Terminated.Count == 0, "and if someone forces it in, Kill still refuses");
    });

    Test("G1 Explorer restart: an Explorer with an unknown owner is not ended", () =>
    {
        var f = Fresh(); f.Add(40102, 10, 1, null, "explorer"); f.ExplorerRunning = true;
        ProcessKiller.RestartExplorerNow(new[] { new ProcessKiller.Target(40102, 10) });
        Expect(f.Terminated.Count == 0, "not ended");
    });

    Test("G1 Explorer restart: if Glance can't tell who it is, it neither ends nor starts anything", () =>
    {
        var f = Fresh(); f.Add(40103, 10, 1, Me, "explorer"); f.CurrentSid = null;
        ProcessKiller.RestartExplorerNow(new[] { new ProcessKiller.Target(40103, 10) });
        Expect(f.Terminated.Count == 0 && f.ExplorerStarts == 0, "nothing");
    });

    Test("Explorer restart: own Explorer is ended; no second one is started if Windows brings it back", () =>
    {
        var f = Fresh(); f.Add(40104, 10, 1, Me, "explorer"); f.ExplorerRunning = true;
        ProcessKiller.RestartExplorerNow(new[] { new ProcessKiller.Target(40104, 10) });
        Expect(f.Terminated.SequenceEqual(new[] { 40104 }) && f.ExplorerStarts == 0, "ended, not started again");
    });

    Test("Explorer restart: own Explorer is ended and a fresh one started if none comes back", () =>
    {
        var f = Fresh(); f.Add(40105, 10, 1, Me, "explorer"); f.ExplorerRunning = false;
        ProcessKiller.RestartExplorerNow(new[] { new ProcessKiller.Target(40105, 10) });
        Expect(f.Terminated.SequenceEqual(new[] { 40105 }) && f.ExplorerStarts == 1, "ended, then started once");
    });

    // ---------------------------------------------------------------- G3 support: test copies are isolated
    Test("G3 Instance: test names are accepted or rejected as documented", () =>
    {
        Expect(Instance.IsValidNs("abc123") && Instance.IsValidNs("A") && Instance.IsValidNs(new string('x', 24)), "good names");
        Expect(!Instance.IsValidNs(null) && !Instance.IsValidNs("") && !Instance.IsValidNs("a b") && !Instance.IsValidNs("a.b") && !Instance.IsValidNs("..\\x") && !Instance.IsValidNs(new string('x', 25)), "bad names");
    });

    Test("G3 Instance: a test copy has its own lock, quit signal, settings folder, startup entry, shortcut and window titles", () =>
    {
        Expect(Instance.MutexName == "Glance.SingleInstance.v1." + unitNs && Instance.MutexName != "Glance.SingleInstance.v1", "lock");
        Expect(Instance.QuitEventName == "Glance.Quit.v1." + unitNs && Instance.QuitEventName != "Glance.Quit.v1", "quit signal");
        Expect(Settings.Dir == unitDir, "settings folder is the test folder");
        string real = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Glance");
        Expect(!Settings.Dir.Equals(real, StringComparison.OrdinalIgnoreCase), "not the real folder");
        Expect(Instance.EntryName == "Glance-test-" + unitNs, "startup entry and shortcut name");
        Expect(Instance.ShortcutDir.StartsWith(unitDir, StringComparison.OrdinalIgnoreCase), "shortcut lives in the test folder, not the Start menu");
        Expect(Instance.CardTitle.Contains(unitNs) && Instance.TrayTitle.Contains(unitNs) && Instance.CardTitle != "Glance" && Instance.TrayTitle != "Glance tray", "window titles");
    });

    Test("G4 Settings.RemoveAll: deletes only Glance's own files, never anything else in the folder", () =>
    {
        Directory.CreateDirectory(unitDir);
        foreach (var n in Settings.OwnFiles) File.WriteAllText(Path.Combine(unitDir, n), "x");
        string decoy = Path.Combine(unitDir, "My vacation photos.jpg");
        string sub = Path.Combine(unitDir, "Documents");
        File.WriteAllText(decoy, "keep me");
        Directory.CreateDirectory(sub); File.WriteAllText(Path.Combine(sub, "taxes.docx"), "keep me too");
        Settings.RemoveAll();
        Expect(Settings.OwnFiles.All(n => !File.Exists(Path.Combine(unitDir, n))), "own files gone");
        Expect(File.Exists(decoy) && File.Exists(Path.Combine(sub, "taxes.docx")), "other files untouched");
        Expect(Directory.Exists(unitDir), "folder stays while it still holds other things");
        File.Delete(decoy); Directory.Delete(sub, true);
        var cleanResult = Settings.RemoveAll();
        Expect(cleanResult.Succeeded, "clean removal reports success");
        Expect(!Directory.Exists(unitDir), "folder removed once nothing else is in it");
    });

    Test("G2 Settings.RemoveAll: locked Glance file is reported, non-Glance file preserved, retry succeeds", () =>
    {
        Directory.CreateDirectory(unitDir);
        foreach (var n in Settings.OwnFiles) File.WriteAllText(Path.Combine(unitDir, n), "x");
        string decoy = Path.Combine(unitDir, "keep-me.txt");
        File.WriteAllText(decoy, "keep");
        string lockedFile = Path.Combine(unitDir, "settings.json");
        Settings.RemoveResult r1;
        using (var fs = new FileStream(lockedFile, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            r1 = Settings.RemoveAll();
        }
        Expect(!r1.Succeeded && !r1.StartupFailed && !r1.ShortcutFailed, "only file removal failed");
        Expect(r1.RemainingFiles.SequenceEqual(new[] { "settings.json" }), "remaining file listed");
        Expect(File.Exists(decoy), "arbitrary file untouched");
        Expect(!File.Exists(Path.Combine(unitDir, "log.txt")), "log.txt not recreated during removal");
        Expect(Settings.FormatRemoveFailure(r1).Contains("settings.json"), "failure text names locked file");

        var r2 = Settings.RemoveAll();
        Expect(r2.Succeeded && !File.Exists(lockedFile) && File.Exists(decoy), "retry removes settings.json and keeps decoy");
        File.Delete(decoy);
        Expect(Settings.RemoveAll().Succeeded && !Directory.Exists(unitDir), "cleanup succeeds");
    });

    Test("G2 Settings.RemoveAll: refused startup removal is reported independently and retry succeeds", () =>
    {
        Directory.CreateDirectory(unitDir);
        Settings.SetStartWithWindows(true);
        string startupFile = Path.Combine(unitDir, "startup-entry.txt");
        Settings.RemoveResult r1;
        using (var fs = new FileStream(startupFile, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            r1 = Settings.RemoveAll();
        }
        Expect(!r1.Succeeded && r1.StartupFailed && !r1.ShortcutFailed && r1.RemainingFiles.Count == 0, "startup-only failure flagged without duplicating into RemainingFiles");
        Expect(!File.Exists(Path.Combine(unitDir, "log.txt")), "log.txt not recreated");
        Expect(Settings.FormatRemoveFailure(r1).Contains("Start with Windows"), "failure text names startup entry");

        var r2 = Settings.RemoveAll();
        Expect(r2.Succeeded && !Settings.StartsWithWindows() && !Directory.Exists(unitDir), "retry removes startup entry");
    });

    Test("G2 Settings.RemoveAll: locked shortcut is reported independently and retry succeeds", () =>
    {
        Directory.CreateDirectory(unitDir);
        Directory.CreateDirectory(Instance.ShortcutDir);
        string lnk = Path.Combine(Instance.ShortcutDir, Instance.EntryName + ".lnk");
        File.WriteAllText(lnk, "fake-lnk");
        Settings.RemoveResult r1;
        using (var fs = new FileStream(lnk, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
        {
            r1 = Settings.RemoveAll();
        }
        Expect(!r1.Succeeded && !r1.StartupFailed && r1.ShortcutFailed && r1.RemainingFiles.Count == 0, "shortcut failure flagged");
        Expect(Settings.FormatRemoveFailure(r1).Contains("Start menu shortcut"), "failure text names shortcut");

        var r2 = Settings.RemoveAll();
        Expect(r2.Succeeded && !File.Exists(lnk) && !Directory.Exists(unitDir), "retry removes shortcut");
    });

    Test("G1 HoverCard: End? invalidates on replacement PID, reused PID with new start time, or group member change", () =>
    {
        static ProcessGroup MakeGroup(string path, params (int pid, long created)[] members) => new()
        {
            Key = path.ToLowerInvariant(),
            Name = Path.GetFileNameWithoutExtension(path),
            ExePath = path,
            Pids = members.Select(m => m.pid).ToList(),
            Members = members.Select(m => new ProcessKiller.Target(m.pid, m.created)).ToList(),
            Targets = members.Select(m => new ProcessKiller.Target(m.pid, m.created)).ToList(),
            Memory = 500_000_000,
        };

        var stats = new SystemStats();
        using var card = new HoverCard { Size = new Size(340, 300) };
        int kills = 0, adminKills = 0, explorerRestarts = 0;
        card.KillRequested += _ => kills++;
        card.KillAsAdminRequested += _ => adminKills++;
        card.RestartExplorerRequested += _ => explorerRestarts++;

        // 1. Replacement PID with identical path resets End?
        string exe = @"c:\fake\hog.exe";
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (1001, 5000)) }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        Expect(card.IsArmedForTest(exe), "first click arms End?");
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (2002, 6000)) }, stats, "Watching...");
        Expect(!card.IsArmedForTest(exe), "replacement PID invalidates End?");
        card.ClickRowButtonForTest(0);
        Expect(kills == 0 && card.IsArmedForTest(exe), "click after replacement only re-arms");

        // 2. Same PID reused with different start identity resets End?
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (2002, 6001)) }, stats, "Watching...");
        Expect(!card.IsArmedForTest(exe), "reused PID with new start time invalidates End?");

        // 3. Multi-process group: same members in different order stay armed; adding or removing a member invalidates
        string multi = @"c:\fake\browser.exe";
        card.UpdateData(new List<ProcessGroup> { MakeGroup(multi, (100, 10), (101, 11)) }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        card.UpdateData(new List<ProcessGroup> { MakeGroup(multi, (101, 11), (100, 10)) }, stats, "Watching...");
        Expect(card.IsArmedForTest(multi), "same member identities stay armed");
        card.UpdateData(new List<ProcessGroup> { MakeGroup(multi, (100, 10), (101, 11), (102, 12)) }, stats, "Watching...");
        Expect(!card.IsArmedForTest(multi), "added member invalidates End?");
        card.ClickRowButtonForTest(0);
        card.UpdateData(new List<ProcessGroup> { MakeGroup(multi, (100, 10)) }, stats, "Watching...");
        Expect(!card.IsArmedForTest(multi), "removed member invalidates End?");

        // 4. Direct second click before UpdateData with changed members re-arms instead of killing
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (3001, 7000)) }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        var rowsField = typeof(HoverCard).GetField("_rows", BindingFlags.Instance | BindingFlags.NonPublic)!;
        rowsField.SetValue(card, new List<ProcessGroup> { MakeGroup(exe, (3001, 7000), (3002, 7001)) });
        card.ClickRowButtonForTest(0);
        Expect(kills == 0 && card.IsArmedForTest(exe), "changed members on second click re-arm without killing");

        // 5. NeedsAdmin and Explorer Restart? also invalidate when members change; unchanged second click still confirms
        var gAdmin = MakeGroup(exe, (4001, 8000));
        card.UpdateData(new List<ProcessGroup> { gAdmin }, stats, "Watching...");
        card.MarkNeedsAdmin(gAdmin);
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (4002, 8001)) }, stats, "Watching...");
        Expect(!card.IsNeedsAdminForTest(exe) && !card.IsArmedForTest(exe) && adminKills == 0, "NeedsAdmin invalidated on replacement");
        card.ClickRowButtonForTest(0);
        card.ClickRowButtonForTest(0);
        Expect(kills == 1, "unchanged group still confirms on second click");

        var exp1 = MakeGroup(@"c:\windows\explorer.exe", (5001, 9000));
        exp1.IsExplorer = true;
        card.UpdateData(new List<ProcessGroup> { exp1 }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        var exp2 = MakeGroup(@"c:\windows\explorer.exe", (5002, 9001));
        exp2.IsExplorer = true;
        card.UpdateData(new List<ProcessGroup> { exp2 }, stats, "Watching...");
        Expect(!card.IsArmedForTest(@"c:\windows\explorer.exe") && explorerRestarts == 0, "Explorer Restart? invalidated on replacement");
    });

    Test("G2 FakeRemovalStore: inaccessible, unverifiable, genuine-absent, and retry paths keep unknown distinct from absent", () =>
    {
        var store = new FakeRemovalStore();
        // Genuine absence across all items succeeds without touching anything
        var absent = Settings.RemoveAll(store);
        Expect(absent.Succeeded && !absent.StartupFailed && !absent.ShortcutFailed && absent.RemainingFiles.Count == 0, "genuine absence succeeds");

        // Access denied on ProbeFile (Unknown) for settings.json + shortcut + ProbeStartup Unknown -> all reported failed
        string settingsPath = Path.Combine(Settings.Dir, "settings.json");
        string shortcutPath = Path.Combine(Instance.ShortcutDir, Instance.EntryName + ".lnk");
        store.Files[settingsPath] = Presence.Unknown;
        store.Files[shortcutPath] = Presence.Unknown;
        store.Startup = Presence.Unknown;
        var unknownRes = Settings.RemoveAll(store);
        Expect(!unknownRes.Succeeded && unknownRes.StartupFailed && unknownRes.ShortcutFailed && unknownRes.RemainingFiles.SequenceEqual(new[] { "settings.json" }),
            "unknown presence never treated as absent");

        // Post-delete verification failure (DeleteFile doesn't throw, but ProbeFile still reports Unknown/Present)
        store.Files[settingsPath] = Presence.Present;
        store.Files[shortcutPath] = Presence.Present;
        store.Startup = Presence.Present;
        store.LeaveAfterDelete.Add(settingsPath);
        store.LeaveStartupAfterDelete = true;
        store.StartupAfterDelete = Presence.Unknown;
        store.DenyDelete.Add(shortcutPath);
        var verifyFail = Settings.RemoveAll(store);
        Expect(!verifyFail.Succeeded && verifyFail.StartupFailed && verifyFail.ShortcutFailed && verifyFail.RemainingFiles.SequenceEqual(new[] { "settings.json" }),
            "verification failure and denied delete reported");

        // Unrelated file in fake store is never probed or deleted, and retry succeeds once access/verification recovers
        string unrelated = Path.Combine(Settings.Dir, "photos.jpg");
        store.Files[unrelated] = Presence.Present;
        store.LeaveAfterDelete.Clear();
        store.LeaveStartupAfterDelete = false;
        store.Startup = Presence.Present;
        store.DenyDelete.Clear();
        var retryOk = Settings.RemoveAll(store);
        Expect(retryOk.Succeeded && store.Files[unrelated] == Presence.Present && !store.ProbedOrDeleted.Contains(unrelated),
            "retry succeeds and unrelated file untouched");

        // Non-test (Registry) startup path via TryRemoveStartup also distinguishes Unknown, refused, and Absent->Success
        store.Startup = Presence.Unknown;
        Expect(!Settings.TryRemoveStartup(store, isTest: false, "", @"Software\Fake", "Glance", out _), "non-test Unknown startup fails");
        store.Startup = Presence.Present;
        store.DenyStartupDelete = true;
        Expect(!Settings.TryRemoveStartup(store, isTest: false, "", @"Software\Fake", "Glance", out _), "non-test denied startup fails");
        store.DenyStartupDelete = false;
        Expect(Settings.TryRemoveStartup(store, isTest: false, "", @"Software\Fake", "Glance", out _) && store.Startup == Presence.Absent,
            "non-test retry removes startup");
    });

    Test("G1 Multi-process partial kill & TrayApp wiring: NeedsAdmin/MarkFailed survive subset exit, clear on new member, and ConfirmedRoots guards stale PIDs", () =>
    {
        static ProcessGroup MakeGroup(string path, params (int pid, long created)[] members) => new()
        {
            Key = path.ToLowerInvariant(),
            Name = Path.GetFileNameWithoutExtension(path),
            ExePath = path,
            Pids = members.Select(m => m.pid).ToList(),
            Members = members.Select(m => new ProcessKiller.Target(m.pid, m.created)).ToList(),
            Targets = members.Select(m => new ProcessKiller.Target(m.pid, m.created)).ToList(),
            Memory = 500_000_000,
        };

        var stats = new SystemStats();
        using var card = new HoverCard { Size = new Size(340, 300) };
        string exe = @"c:\fake\multi.exe";
        var ab = MakeGroup(exe, (101, 1000), (102, 2000));
        card.UpdateData(new List<ProcessGroup> { ab }, stats, "Watching...");

        // Partial kill leaves B denied -> NeedsAdmin survives UpdateData({B}), clears on UpdateData({B,C}) or {C}
        TrayApp.DispatchKillResult(card, ab, new ProcessKiller.Result(Killed: 1, Denied: 1, Gone: 0));
        Expect(card.IsNeedsAdminForTest(exe), "NeedsAdmin set on Denied > 0");
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (102, 2000)) }, stats, "Watching...");
        Expect(card.IsNeedsAdminForTest(exe), "NeedsAdmin survives subset {B}");
        card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (102, 2000), (103, 3000)) }, stats, "Watching...");
        Expect(!card.IsNeedsAdminForTest(exe), "NeedsAdmin clears when new member C joins");

        // Admin kill partial exit: {A,B} -> RefreshCard leaves {B} -> HandleAdminKillResult still marks {B} Failed
        card.UpdateData(new List<ProcessGroup> { ab }, stats, "Watching...");
        TrayApp.HandleAdminKillResult(card, cardVisible: true, () =>
            card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (102, 2000)) }, stats, "Watching..."), ab, refused: 1);
        Expect(card.IsFailedForTest(exe), "MarkFailed survives subset {B}");

        // Replacement {C} must not inherit MarkFailed, and hidden card must stay un-armed
        TrayApp.HandleAdminKillResult(card, cardVisible: true, () =>
            card.UpdateData(new List<ProcessGroup> { MakeGroup(exe, (103, 3000)) }, stats, "Watching..."), ab, refused: 1);
        Expect(!card.IsFailedForTest(exe), "MarkFailed rejects replacement {C}");

        card.UpdateData(new List<ProcessGroup> { ab }, stats, "Watching...");
        TrayApp.HandleAdminKillResult(card, cardVisible: false, () => { }, ab, refused: 1);
        Expect(!card.IsFailedForTest(exe), "hidden card does not arm Failed");

        // ConfirmedRoots rejects PID 101 whose start time changed in _scanner.Procs
        var procs = new Dictionary<int, ProcInfo>
        {
            [101] = new(1, 1999, 1, "multi", Me),
            [102] = new(1, 2000, 1, "multi", Me),
        };
        var roots = TrayApp.ConfirmedRoots(ab, procs);
        Expect(roots.SequenceEqual(new[] { 102 }), "ConfirmedRoots keeps only exact (Pid, Created) match");
    });

    Test("G1 Descendant tree confirmation: new, replaced, or reused descendants invalidate End?/As admin; unchanged tree terminates cleanly", () =>
    {
        var f = Fresh();
        f.Add(100, 5000, 1, Me, "launcher");
        f.Add(200, 5100, 1, Me, "worker");
        f.Add(300, 5200, 1, Me, "subworker");

        static ProcessGroup MakeLauncher(IReadOnlyDictionary<int, ProcInfo> table)
        {
            var g = new ProcessGroup
            {
                Key = @"c:\fake\launcher.exe",
                Name = "Launcher",
                ExePath = @"c:\fake\launcher.exe",
                Pids = new List<int> { 100 },
                Members = new List<ProcessKiller.Target> { new(100, 5000) },
                Memory = 100_000_000,
            };
            ProcessScanner.PopulateTargets(g, table);
            return g;
        }

        var procs1 = new Dictionary<int, ProcInfo>
        {
            [100] = new(1, 5000, 1, "launcher", Me),
            [200] = new(100, 5100, 1, "worker", Me),
            [300] = new(200, 5200, 1, "subworker", Me),
        };

        var stats = new SystemStats();
        using var card = new HoverCard { Size = new Size(340, 300) };
        int dispatches = 0;
        var currentProcs = procs1;
        card.KillRequested += grp =>
        {
            dispatches++;
            TrayApp.DispatchEnd(card, grp, currentProcs, t => ProcessKiller.Kill(t), () => { });
        };

        // 1. Arm on procs1 -> add child 400 -> UpdateData invalidates End? and second click only re-arms
        var g1 = MakeLauncher(procs1);
        card.UpdateData(new List<ProcessGroup> { g1 }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        Expect(card.IsArmedForTest(g1.Key), "launcher armed with initial descendants");

        var procsAdded = new Dictionary<int, ProcInfo>(procs1) { [400] = new(100, 5300, 1, "child2", Me) };
        f.Add(400, 5300, 1, Me, "child2");
        var gAdded = MakeLauncher(procsAdded);
        card.UpdateData(new List<ProcessGroup> { gAdded }, stats, "Watching...");
        Expect(!card.IsArmedForTest(g1.Key), "added child invalidates End?");
        card.ClickRowButtonForTest(0);
        Expect(dispatches == 0 && f.Terminated.Count == 0 && card.IsArmedForTest(g1.Key), "click after added child only re-arms");

        // 2. Replaced grandchild (300 -> 301) invalidates End?
        var procsGrand = new Dictionary<int, ProcInfo>(procs1);
        procsGrand.Remove(300);
        procsGrand[301] = new(200, 5250, 1, "subworker", Me);
        card.UpdateData(new List<ProcessGroup> { MakeLauncher(procsGrand) }, stats, "Watching...");
        Expect(!card.IsArmedForTest(g1.Key), "replaced grandchild invalidates End?");

        // 3. Reused child PID 200 with new start time invalidates End?
        card.UpdateData(new List<ProcessGroup> { g1 }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        var procsReused = new Dictionary<int, ProcInfo>(procs1)
        {
            [200] = new(100, 5150, 1, "worker", Me),
            [300] = new(200, 5200, 1, "subworker", Me),
        };
        card.UpdateData(new List<ProcessGroup> { MakeLauncher(procsReused) }, stats, "Watching...");
        Expect(!card.IsArmedForTest(g1.Key), "reused child PID with new start time invalidates End?");

        // 4. Denied attempt on child 200: DispatchEnd kills 100 & 300, marks NeedsAdmin; subset {200} keeps NeedsAdmin,
        //    added child 400 clears NeedsAdmin, and stale PrepareAdminTargets never includes unconfirmed 400
        f = Fresh();
        f.Add(100, 5000, 1, Me, "launcher");
        f.Add(200, 5100, 1, Me, "worker").OpenDenied = true;
        f.Add(300, 5200, 1, Me, "subworker");
        f.Add(400, 5300, 1, Me, "child2");
        TrayApp.DispatchEnd(card, g1, procs1, t => ProcessKiller.Kill(t), () => { });
        Expect(card.IsNeedsAdminForTest(g1.Key) && f.Terminated.SequenceEqual(new[] { 100, 300 }), "partial kill marks NeedsAdmin");

        var procsSubset = new Dictionary<int, ProcInfo> { [200] = new(100, 5100, 1, "worker", Me) };
        var gSubset = new ProcessGroup
        {
            Key = g1.Key, Name = "Launcher", ExePath = g1.ExePath,
            Pids = new List<int> { 100 },
            Members = new List<ProcessKiller.Target> { new(100, 5000) },
            Targets = new List<ProcessKiller.Target> { new(200, 5100) },
        };
        card.UpdateData(new List<ProcessGroup> { gSubset }, stats, "Watching...");
        Expect(card.IsNeedsAdminForTest(g1.Key), "NeedsAdmin survives exited descendants");

        var gAfterDenyAdded = MakeLauncher(procsAdded);
        card.UpdateData(new List<ProcessGroup> { gAfterDenyAdded }, stats, "Watching...");
        Expect(!card.IsNeedsAdminForTest(g1.Key), "new child after denied attempt clears NeedsAdmin");

        var adminTargets = TrayApp.PrepareAdminTargets(g1, procsAdded);
        Expect(adminTargets.SequenceEqual(new[] { new ProcessKiller.Target(100, 5000), new ProcessKiller.Target(200, 5100), new ProcessKiller.Target(300, 5200) })
            && !adminTargets.Any(t => t.Pid == 400),
            "PrepareAdminTargets never includes unconfirmed new child 400");

        // 5. Unchanged tree positive case: two clicks on unchanged g1 end all 3 processes
        f = Fresh();
        f.Add(100, 5000, 1, Me, "launcher");
        f.Add(200, 5100, 1, Me, "worker");
        f.Add(300, 5200, 1, Me, "subworker");
        dispatches = 0;
        card.UpdateData(new List<ProcessGroup> { g1 }, stats, "Watching...");
        card.ClickRowButtonForTest(0);
        card.ClickRowButtonForTest(0);
        Expect(dispatches == 1 && f.Terminated.OrderBy(x => x).SequenceEqual(new[] { 100, 200, 300 }),
            "unchanged tree ends parent, child, and grandchild on second click");
    });

    Test("G2 Unresolved Windows folders: empty LocalApplicationData/Programs never form relative paths and retry succeeds once resolved", () =>
    {
        var savedLookup = Instance.FolderLookup;
        string cwd = Directory.GetCurrentDirectory();
        string decoyRoot = Path.Combine(unitDir, "cwd-decoy");
        try
        {
            Directory.CreateDirectory(Path.Combine(decoyRoot, "Glance"));
            string decoyLnk = Path.Combine(decoyRoot, "Glance.lnk");
            string decoySettings = Path.Combine(decoyRoot, "Glance", "settings.json");
            File.WriteAllText(decoyLnk, "decoy-lnk");
            File.WriteAllText(decoySettings, "decoy-settings");
            Directory.SetCurrentDirectory(decoyRoot);

            string fakeLocal = Path.Combine(unitDir, "resolved-local");
            string fakePrograms = Path.Combine(unitDir, "resolved-programs");

            // 1. Empty Programs root: ShortcutDir fails resolution; no relative Glance.lnk probed/deleted
            Instance.FolderLookup = f => f == Environment.SpecialFolder.Programs ? "" : fakeLocal;
            Expect(Instance.TryGetStateDir(null, null, out string? sd1) && sd1 == Path.Combine(fakeLocal, "Glance"), "LocalAppData resolved");
            Expect(!Instance.TryGetShortcutDir(null, null, out _), "empty Programs fails resolution");

            var store = new FakeRemovalStore();
            var resEmptyProg = Settings.RemoveAll(store, isTest: false, sd1, null);
            Expect(!resEmptyProg.Succeeded && resEmptyProg.ShortcutFailed && resEmptyProg.RemainingFiles.Count == 0,
                "unresolved Programs reports ShortcutFailed");
            Expect(!store.ProbedOrDeleted.Any(p => !Path.IsPathFullyQualified(p)), "zero relative probes when Programs unresolved");
            Expect(File.Exists(decoyLnk), "CWD Glance.lnk decoy untouched");

            // 2. Empty LocalApplicationData root: StateDir fails resolution; no relative Glance\\* probed/deleted
            Instance.FolderLookup = f => f == Environment.SpecialFolder.LocalApplicationData ? "" : fakePrograms;
            Expect(!Instance.TryGetStateDir(null, null, out _), "empty LocalApplicationData fails resolution");
            Expect(Instance.TryGetShortcutDir(null, null, out string? shd2) && shd2 == fakePrograms, "Programs resolved");

            store = new FakeRemovalStore();
            var resEmptyLocal = Settings.RemoveAll(store, isTest: false, null, shd2);
            Expect(!resEmptyLocal.Succeeded && !resEmptyLocal.ShortcutFailed && resEmptyLocal.RemainingFiles.SequenceEqual(Settings.OwnFiles),
                "unresolved LocalApplicationData reports all OwnFiles remaining");
            Expect(!store.ProbedOrDeleted.Any(p => !Path.IsPathFullyQualified(p)), "zero relative probes when LocalApplicationData unresolved");
            Expect(File.Exists(decoySettings), "CWD Glance\\settings.json decoy untouched");

            // 3. Resolved roots retry succeeds cleanly
            Instance.FolderLookup = f => f == Environment.SpecialFolder.LocalApplicationData ? fakeLocal : fakePrograms;
            string? shd3 = null;
            Expect(Instance.TryGetStateDir(null, null, out string? sd3) && Instance.TryGetShortcutDir(null, null, out shd3),
                "both roots resolve");
            store = new FakeRemovalStore();
            string resolvedSettings = Path.Combine(sd3!, "settings.json");
            store.Files[resolvedSettings] = Presence.Present;
            var resRetry = Settings.RemoveAll(store, isTest: false, sd3, shd3);
            Expect(resRetry.Succeeded && store.Files[resolvedSettings] == Presence.Absent, "resolved retry succeeds");
            Expect(File.Exists(decoyLnk) && File.Exists(decoySettings), "CWD decoys still untouched");
        }
        finally
        {
            Directory.SetCurrentDirectory(cwd);
            Instance.FolderLookup = savedLookup;
        }
    });

    Test("G2 Production OwnFiles: never probes or deletes user startup-entry.txt file", () =>
    {
        var store = new FakeRemovalStore();
        string prodState = Path.Combine(unitDir, "prod-state");
        string prodPrograms = Path.Combine(unitDir, "prod-programs");
        string userDecoy = Path.Combine(prodState, "startup-entry.txt");
        string ownedSettings = Path.Combine(prodState, "settings.json");
        store.Files[userDecoy] = Presence.Present;
        store.Files[ownedSettings] = Presence.Present;

        var res = Settings.RemoveAll(store, isTest: false, prodState, prodPrograms);
        Expect(res.Succeeded && store.Files[ownedSettings] == Presence.Absent, "production removal deletes owned settings");
        Expect(store.Files[userDecoy] == Presence.Present && !store.ProbedOrDeleted.Contains(userDecoy),
            "production removal never probes or deletes startup-entry.txt");
    });

    Test("G2 TrayApp.RemovalController: stays open on failure/Cancel, guards re-entry, aborts on exit, and quits once on Retry", () =>
    {
        var ctrl = new TrayApp.RemovalController();
        int closeCalls = 0, removeCalls = 0, quitCalls = 0, focusCalls = 0;
        bool exiting = false;

        // 1. Failure -> Cancel: does not quit, leaves Removing=false so later run works
        bool reentrantInsidePrompt = false;
        bool ok1 = ctrl.Run(
            isExiting: () => exiting,
            closeCard: () => closeCalls++,
            confirm: () => DialogResult.OK,
            removeAll: () => { removeCalls++; return new Settings.RemoveResult(false, false, new[] { "settings.json" }); },
            promptRetry: _ =>
            {
                // Simulate re-entrant click while dialog is open
                reentrantInsidePrompt = ctrl.Run(() => false, () => { }, () => DialogResult.OK,
                    () => { removeCalls++; return new Settings.RemoveResult(false, false, Array.Empty<string>()); },
                    _ => DialogResult.Cancel, () => quitCalls++, () => focusCalls++);
                return DialogResult.Cancel;
            },
            quit: () => quitCalls++,
            focusActive: () => focusCalls++);
        Expect(!ok1 && !ctrl.Removing && !reentrantInsidePrompt && closeCalls == 1 && removeCalls == 1 && quitCalls == 0 && focusCalls == 1,
            "failure + Cancel keeps app alive and blocks re-entry");

        // 2. Failure -> Retry -> Succeeds on 2nd attempt and calls quit once
        int attempt = 0;
        bool ok2 = ctrl.Run(
            isExiting: () => exiting,
            closeCard: () => closeCalls++,
            confirm: () => DialogResult.OK,
            removeAll: () => (++attempt == 1)
                ? new Settings.RemoveResult(true, false, Array.Empty<string>())
                : new Settings.RemoveResult(false, false, Array.Empty<string>()),
            promptRetry: _ => DialogResult.Retry,
            quit: () => quitCalls++);
        Expect(ok2 && attempt == 2 && quitCalls == 1 && !ctrl.Removing, "Retry after unlock succeeds and quits once");

        // 3. External quit during retry prompt aborts without re-running removal or calling quit again
        int extraRemoves = 0;
        bool ok3 = ctrl.Run(
            isExiting: () => exiting,
            closeCard: () => { },
            confirm: () => DialogResult.OK,
            removeAll: () => { extraRemoves++; return new Settings.RemoveResult(false, true, Array.Empty<string>()); },
            promptRetry: _ => { exiting = true; return DialogResult.Retry; },
            quit: () => quitCalls++);
        Expect(!ok3 && extraRemoves == 1 && quitCalls == 1 && !ctrl.Removing, "external exit aborts retry loop cleanly");
    });

    if (runLive)
    {
    // ---------------------------------------------------------------- live, read-only plus one harmless process we start ourselves
    Test("Live: the real Windows calls read this account's id and it matches Windows' own answer", () =>
    {
        string? mine = new WinProcApi().CurrentSid;
        Expect(mine != null && mine == WindowsIdentity.GetCurrent().User?.Value, "same SID");
    });

    Test("Live: real Kill ends exactly the harmless process this test started, and only with the right start time", () =>
    {
        ProcessKiller.Api = new WinProcApi();
        string ping = Path.Combine(Environment.SystemDirectory, "ping.exe");
        var psi = new ProcessStartInfo(ping, "-n 120 127.0.0.1") { UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true };
        using var child = Process.Start(psi) ?? throw new Exception("could not start the harmless test process");
        DateTime started = child.StartTime;
        try
        {
            Thread.Sleep(300);
            Expect(Native.GetProcessTimes(child.Handle, out long created, out _, out _, out _), "start time readable");
            var wrong = ProcessKiller.Kill(new[] { new ProcessKiller.Target(child.Id, created + 1) });
            Expect(wrong.Gone == 1 && !child.HasExited, "wrong start time: left alone");
            var right = ProcessKiller.Kill(new[] { new ProcessKiller.Target(child.Id, created) });
            Expect(right.Killed == 1 && child.WaitForExit(5000), "right start time: ended");
        }
        finally
        {
            // Clean up exactly the process we started (same number AND same start time), nothing else.
            try { if (!child.HasExited && child.StartTime == started) child.Kill(); } catch { }
        }
    });
    }
}
finally
{
    try { if (Directory.Exists(unitDir)) Directory.Delete(unitDir, true); } catch { }
}

Console.WriteLine();
Console.WriteLine($"{passes} passed, {failures} failed.");
return failures;

namespace Glance
{
    // The app's error log, reduced to a no-op for the tests.
    internal static class Log { public static void Write(Exception? ex) { } }

    /// <summary>A fake Windows: made-up processes with made-up owners. Records every call so tests can check the order.</summary>
    internal sealed class FakeApi : IProcApi
    {
        public sealed class P
        {
            public long Created; public uint Session; public string? Owner; public string Exe = "";
            public bool OpenDenied, SessionUnknown;
        }

        public readonly Dictionary<int, P> Procs = new();
        public readonly List<int> Terminated = new();
        public readonly List<string> Calls = new();
        public bool ExplorerRunning;
        public int ExplorerStarts;
        private readonly Dictionary<IntPtr, int> _handles = new();
        private int _next = 5000;

        public uint CurrentSession { get; set; } = 1;
        public string? CurrentSid { get; set; } = "S-1-5-21-1111111111-2222222222-3333333333-1001";

        public P Add(int pid, long created, uint session, string? owner, string exe) =>
            Procs[pid] = new P { Created = created, Session = session, Owner = owner, Exe = exe };

        public IntPtr Open(int pid, out bool accessDenied)
        {
            accessDenied = false;
            if (!Procs.TryGetValue(pid, out var p)) return IntPtr.Zero;
            if (p.OpenDenied) { accessDenied = true; return IntPtr.Zero; }
            var h = (IntPtr)(++_next);
            _handles[h] = pid;
            Calls.Add($"Open {pid}");
            return h;
        }

        public bool GetCreated(IntPtr process, out long created) { Calls.Add($"GetCreated {(long)process}"); created = Procs[_handles[process]].Created; return true; }
        public string ExeName(IntPtr process) { Calls.Add($"ExeName {(long)process}"); return Procs[_handles[process]].Exe; }
        public string? OwnerSid(IntPtr process) { Calls.Add($"OwnerSid {(long)process}"); return Procs[_handles[process]].Owner; }

        public bool SessionOf(int pid, out uint session)
        {
            Calls.Add($"SessionOf {pid}");
            session = Procs[pid].Session;
            return !Procs[pid].SessionUnknown;
        }

        public bool Terminate(IntPtr process) { Calls.Add($"Terminate {(long)process}"); Terminated.Add(_handles[process]); return true; }
        public void Close(IntPtr process) { Calls.Add($"Close {(long)process}"); }
        public bool ExplorerRunningFor(string? sid) => ExplorerRunning;
        public void StartExplorer() => ExplorerStarts++;
        public void Sleep(int milliseconds) { }
    }

    internal sealed class FakeRemovalStore : IRemovalStore
    {
        public readonly Dictionary<string, Presence> Files = new(StringComparer.OrdinalIgnoreCase);
        public readonly HashSet<string> DenyDelete = new(StringComparer.OrdinalIgnoreCase);
        public readonly HashSet<string> LeaveAfterDelete = new(StringComparer.OrdinalIgnoreCase);
        public readonly HashSet<string> ProbedOrDeleted = new(StringComparer.OrdinalIgnoreCase);
        public Presence Startup = Presence.Absent;
        public bool LeaveStartupAfterDelete;
        public bool DenyStartupDelete;
        public Presence StartupAfterDelete = Presence.Present;

        public Presence ProbeFile(string path)
        {
            ProbedOrDeleted.Add(path);
            return Files.TryGetValue(path, out var p) ? p : Presence.Absent;
        }

        public void DeleteFile(string path)
        {
            ProbedOrDeleted.Add(path);
            if (DenyDelete.Contains(path)) throw new UnauthorizedAccessException("access denied");
            if (!LeaveAfterDelete.Contains(path)) Files[path] = Presence.Absent;
        }

        public bool IsDirectoryEmptyAndExists(string path) => false;
        public void DeleteDirectory(string path) { }

        public Presence ProbeStartup(bool isTest, string startupFilePath, string runKey, string runValue) => Startup;

        public void DeleteStartup(bool isTest, string startupFilePath, string runKey, string runValue)
        {
            if (DenyStartupDelete) throw new UnauthorizedAccessException("registry access denied");
            if (LeaveStartupAfterDelete) { Startup = StartupAfterDelete; return; }
            Startup = Presence.Absent;
        }
    }
}
