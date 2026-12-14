using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
using System.Text;

namespace Glance;

/// <summary>Keeps a "Glance" entry in the Start menu that opens this copy, so it's easy to start (or restart) from Start.</summary>
internal static class Shortcut
{
    internal static bool TryGetLinkPath(string? shortcutDir, out string? linkPath)
    {
        if (string.IsNullOrWhiteSpace(shortcutDir) || !Path.IsPathFullyQualified(shortcutDir))
        {
            linkPath = null;
            return false;
        }
        linkPath = Path.Combine(shortcutDir, Instance.EntryName + ".lnk");
        return true;
    }

    public static void Ensure()
    {
        try
        {
            if (!Instance.TryGetShortcutDir(out string? dir) || !TryGetLinkPath(dir, out string? linkPath) || dir == null || linkPath == null)
                return;
            string? exe = Environment.ProcessPath;
            if (exe == null) return;
            Directory.CreateDirectory(dir);
            if (File.Exists(linkPath) && string.Equals(Target(linkPath), exe, StringComparison.OrdinalIgnoreCase)) return;

            var link = (IShellLinkW)new CShellLink();
            try
            {
                link.SetPath(exe);
                link.SetWorkingDirectory(Path.GetDirectoryName(exe) ?? "");
                link.SetDescription("Memory and CPU by the clock. Open it again to restart it.");
                link.SetIconLocation(exe, 0);
                ((IPersistFile)link).Save(linkPath, true);
            }
            finally { Marshal.FinalReleaseComObject(link); }
        }
        catch (Exception ex) { Log.Write(ex); }
    }

    public static void Remove() => TryRemove(out _);

    public static bool TryRemove(out string? error)
    {
        Instance.TryGetShortcutDir(out string? dir);
        return TryRemove(Settings.RemovalStore, dir, Instance.IsTest, out error);
    }

    internal static bool TryRemove(IRemovalStore store, string? shortcutDir, bool isTest, out string? error)
    {
        if (!TryGetLinkPath(shortcutDir, out string? linkPath) || shortcutDir == null || linkPath == null)
        {
            error = "Could not resolve Start menu folder.";
            return false;
        }
        if (!Settings.TryDeletePath(store, linkPath, out error)) return false;
        try
        {
            if (isTest && store.IsDirectoryEmptyAndExists(shortcutDir))
                store.DeleteDirectory(shortcutDir);
        }
        catch { }
        return true;
    }

    private static string? Target(string lnk)
    {
        var link = (IShellLinkW)new CShellLink();
        try
        {
            ((IPersistFile)link).Load(lnk, 0);
            var sb = new StringBuilder(1024);
            link.GetPath(sb, sb.Capacity, IntPtr.Zero, 0);
            return sb.ToString();
        }
        finally { Marshal.FinalReleaseComObject(link); }
    }

    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    private class CShellLink { }

    [ComImport, InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("000214F9-0000-0000-C000-000000000046")]
    private interface IShellLinkW
    {
        void GetPath([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszFile, int cch, IntPtr pfd, uint fFlags);
        void GetIDList(out IntPtr ppidl);
        void SetIDList(IntPtr pidl);
        void GetDescription([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszName, int cch);
        void SetDescription([MarshalAs(UnmanagedType.LPWStr)] string pszName);
        void GetWorkingDirectory([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszDir, int cch);
        void SetWorkingDirectory([MarshalAs(UnmanagedType.LPWStr)] string pszDir);
        void GetArguments([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszArgs, int cch);
        void SetArguments([MarshalAs(UnmanagedType.LPWStr)] string pszArgs);
        void GetHotkey(out short pwHotkey);
        void SetHotkey(short wHotkey);
        void GetShowCmd(out int piShowCmd);
        void SetShowCmd(int iShowCmd);
        void GetIconLocation([Out, MarshalAs(UnmanagedType.LPWStr)] StringBuilder pszIconPath, int cch, out int piIcon);
        void SetIconLocation([MarshalAs(UnmanagedType.LPWStr)] string pszIconPath, int iIcon);
        void SetRelativePath([MarshalAs(UnmanagedType.LPWStr)] string pszPathRel, uint dwReserved);
        void Resolve(IntPtr hwnd, uint fFlags);
        void SetPath([MarshalAs(UnmanagedType.LPWStr)] string pszFile);
    }
}
