using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Interop;
using System.Windows.Media;
using Microsoft.Win32;

namespace PhotoTwins;

internal interface IDisplaySettingsEvents
{
    event EventHandler? Changed;
}

internal sealed class SystemDisplaySettingsEvents : IDisplaySettingsEvents
{
    public static SystemDisplaySettingsEvents Instance { get; } = new();

    private SystemDisplaySettingsEvents() { }

    public event EventHandler? Changed
    {
        add => SystemEvents.DisplaySettingsChanged += value;
        remove => SystemEvents.DisplaySettingsChanged -= value;
    }
}

internal readonly record struct WindowFitSpec(
    double DefaultWidth,
    double DefaultHeight,
    double DesignedMinWidth,
    double DesignedMinHeight,
    bool SizeToContentHeight = false);

internal static class WindowFitSpecs
{
    public static readonly WindowFitSpec Main = new(1280, 860, 1080, 560);
    public static readonly WindowFitSpec Undo = new(940, 700, 620, 400);
    public static readonly WindowFitSpec Folders = new(780, 880, 580, 620);
    public static readonly WindowFitSpec Viewer = new(1180, 860, 640, 460);
    public static readonly WindowFitSpec Problems = new(860, 620, 560, 360);
    public static readonly WindowFitSpec Confirm = new(640, double.NaN, 640, 180, SizeToContentHeight: true);
}

internal readonly record struct WindowFitResult(
    double MinWidth,
    double MinHeight,
    double Width,
    double Height,
    double Left,
    double Top,
    double MaxWidth,
    double MaxHeight);

internal readonly record struct ViewportFitResult(
    ScrollBarVisibility HorizontalScrollBarVisibility,
    ScrollBarVisibility VerticalScrollBarVisibility,
    double ViewWidth,
    double ViewHeight,
    bool ScrollerFocusable);

internal static class WindowFit
{
    public static Rect PhysicalWorkAreaToDips(int left, int top, int right, int bottom, double dpiScaleX, double dpiScaleY)
    {
        double sx = dpiScaleX > 0 ? dpiScaleX : 1.0;
        double sy = dpiScaleY > 0 ? dpiScaleY : 1.0;
        return new Rect(left / sx, top / sy, Math.Max(1.0, (right - left) / sx), Math.Max(1.0, (bottom - top) / sy));
    }

    public static (double scaleX, double scaleY) ResolveMonitorDpiScale(int hresult, uint monitorDpiX, uint monitorDpiY, DpiScale fallback)
    {
        if (hresult == 0 && monitorDpiX > 0 && monitorDpiY > 0)
            return (monitorDpiX / 96.0, monitorDpiY / 96.0);
        return (fallback.DpiScaleX > 0 ? fallback.DpiScaleX : 1.0,
                fallback.DpiScaleY > 0 ? fallback.DpiScaleY : 1.0);
    }

    public static WindowFitResult FitWindow(WindowFitSpec spec, Rect workArea, double currentWidth, double currentHeight, double currentLeft, double currentTop)
    {
        double availW = workArea.Width > 0 ? workArea.Width : spec.DefaultWidth;
        double availH = workArea.Height > 0 ? workArea.Height : (double.IsFinite(spec.DefaultHeight) ? spec.DefaultHeight : spec.DesignedMinHeight);
        double minW = Math.Min(spec.DesignedMinWidth, availW);
        double minH = Math.Min(spec.DesignedMinHeight, availH);

        double rawW = double.IsFinite(currentWidth) && currentWidth > 0 ? currentWidth : spec.DefaultWidth;
        double width = Math.Clamp(rawW, minW, availW);

        double fallbackH = double.IsFinite(spec.DefaultHeight) ? spec.DefaultHeight : spec.DesignedMinHeight;
        double rawH = double.IsFinite(currentHeight) && currentHeight > 0 ? currentHeight : fallbackH;
        double height = spec.SizeToContentHeight ? double.NaN : Math.Clamp(rawH, minH, availH);
        double layoutH = spec.SizeToContentHeight ? Math.Clamp(rawH, minH, availH) : height;

        double maxLeft = Math.Max(workArea.Left, workArea.Right - width);
        double maxTop = Math.Max(workArea.Top, workArea.Bottom - layoutH);
        double left = double.IsFinite(currentLeft) ? Math.Clamp(currentLeft, workArea.Left, maxLeft) : workArea.Left + (availW - width) / 2.0;
        double top = double.IsFinite(currentTop) ? Math.Clamp(currentTop, workArea.Top, maxTop) : workArea.Top + (availH - layoutH) / 2.0;

        double maxW = spec.SizeToContentHeight ? availW : double.PositiveInfinity;
        double maxH = spec.SizeToContentHeight ? availH : double.PositiveInfinity;
        return new WindowFitResult(minW, minH, width, height, left, top, maxW, maxH);
    }

    public static ViewportFitResult FitViewport(
        WindowFitSpec spec,
        double windowWidth,
        double windowHeight,
        double viewportWidth,
        double viewportHeight,
        bool contentOverflowsVertically = false)
    {
        bool needH = windowWidth > 0 && windowWidth + 0.5 < spec.DesignedMinWidth;
        bool shortThanMin = windowHeight > 0 && windowHeight + 0.5 < spec.DesignedMinHeight;
        bool needV = shortThanMin || (spec.SizeToContentHeight && contentOverflowsVertically);
        double chromeW = Math.Max(0, windowWidth - viewportWidth);
        double chromeH = Math.Max(0, windowHeight - viewportHeight);
        double viewW = needH ? Math.Max(1.0, spec.DesignedMinWidth - chromeW) : double.NaN;
        double viewH = shortThanMin ? Math.Max(1.0, spec.DesignedMinHeight - chromeH) : double.NaN;
        return new ViewportFitResult(
            needH ? ScrollBarVisibility.Auto : ScrollBarVisibility.Disabled,
            spec.SizeToContentHeight ? ScrollBarVisibility.Auto : (needV ? ScrollBarVisibility.Auto : ScrollBarVisibility.Disabled),
            viewW,
            viewH,
            needH || needV);
    }
}

internal static class MainWindowFit
{
    public const double DefaultWidth = 1280;
    public const double DefaultHeight = 860;
    public const double DesignedMinWidth = 1080;
    public const double DesignedMinHeight = 560;

    public static Rect PhysicalWorkAreaToDips(int left, int top, int right, int bottom, double dpiScaleX, double dpiScaleY) =>
        WindowFit.PhysicalWorkAreaToDips(left, top, right, bottom, dpiScaleX, dpiScaleY);

    public static WindowFitResult FitWindow(Rect workArea, double currentWidth, double currentHeight, double currentLeft, double currentTop) =>
        WindowFit.FitWindow(WindowFitSpecs.Main, workArea, currentWidth, currentHeight, currentLeft, currentTop);

    public static ViewportFitResult FitViewport(double windowWidth, double windowHeight, double viewportWidth, double viewportHeight) =>
        WindowFit.FitViewport(WindowFitSpecs.Main, windowWidth, windowHeight, viewportWidth, viewportHeight);
}

internal sealed class WindowClampAdapter
{
    internal const int WmDisplayChange = 0x007E;
    internal const int WmSettingChange = 0x001A;
    internal const int SpiSetWorkArea = 0x002F;
    internal const int WmEnterSizeMove = 0x0231;
    internal const int WmExitSizeMove = 0x0232;

    private const uint MonitorDefaultToNearest = 2;
    private const int MdtEffectiveDpi = 0;

    private readonly Window _window;
    private readonly WindowFitSpec _spec;
    private readonly ScrollViewer _scroller;
    private readonly FrameworkElement _content;
    private readonly Func<Rect>? _workAreaProvider;
    private readonly IDisplaySettingsEvents _displayEvents;

    private HwndSource? _hwndSource;
    private Rect? _lastWorkArea;
    private DpiScale? _pendingDpi;
    private bool _applyingWorkArea;
    private bool _inSizeMove;
    private bool _closed;

    public WindowClampAdapter(
        Window window,
        WindowFitSpec spec,
        ScrollViewer scroller,
        FrameworkElement content,
        Func<Rect>? workAreaProvider = null,
        IDisplaySettingsEvents? displayEvents = null)
    {
        _window = window;
        _spec = spec;
        _scroller = scroller;
        _content = content;
        _workAreaProvider = workAreaProvider;
        _displayEvents = displayEvents ?? SystemDisplaySettingsEvents.Instance;

        _displayEvents.Changed += OnDisplaySettingsChanged;
        _window.SourceInitialized += OnSourceInitialized;
        _window.DpiChanged += OnDpiChanged;
        _window.LocationChanged += OnLocationChanged;
        _window.SizeChanged += OnWindowSizeChanged;
        _scroller.SizeChanged += OnScrollerSizeChanged;
        _scroller.ScrollChanged += OnScrollerScrollChanged;
        _window.Closed += OnWindowClosed;
    }

    internal void ApplyWorkAreaForTest(Rect workArea, double? windowWidth = null, double? windowHeight = null) =>
        ApplyFit(workArea, windowWidth, windowHeight);

    internal bool HandleWindowMessageForTest(int msg, IntPtr wParam) => HandleWindowMessage(msg, wParam);

    internal void OnLocationChangedForTest()
    {
        if (_closed || _inSizeMove || _applyingWorkArea) return;
        ApplyWorkAreaIfMonitorChanged();
    }

    internal void OnDpiChangedForTest(DpiScale newDpi)
    {
        if (_closed) return;
        if (_inSizeMove) { _pendingDpi = newDpi; return; }
        _pendingDpi = null;
        ApplyWorkArea(newDpi);
    }

    private void OnSourceInitialized(object? sender, EventArgs e)
    {
        var hwnd = new WindowInteropHelper(_window).Handle;
        if (hwnd != IntPtr.Zero)
        {
            _hwndSource = HwndSource.FromHwnd(hwnd);
            _hwndSource?.AddHook(WndProc);
        }
        ApplyWorkArea();
    }

    private IntPtr WndProc(IntPtr hwnd, int msg, IntPtr wParam, IntPtr lParam, ref bool handled)
    {
        HandleWindowMessage(msg, wParam);
        return IntPtr.Zero;
    }

    private bool HandleWindowMessage(int msg, IntPtr wParam)
    {
        if (_closed) return false;
        switch (msg)
        {
            case WmEnterSizeMove:
                _inSizeMove = true;
                return true;
            case WmExitSizeMove:
                _inSizeMove = false;
                var dpi = _pendingDpi;
                _pendingDpi = null;
                ApplyWorkArea(dpi);
                return true;
            case WmDisplayChange:
                ApplyWorkArea();
                return true;
            case WmSettingChange:
                if (wParam == IntPtr.Zero || wParam.ToInt64() == SpiSetWorkArea)
                {
                    ApplyWorkArea();
                    return true;
                }
                return false;
            default:
                return false;
        }
    }

    private void OnDisplaySettingsChanged(object? sender, EventArgs e)
    {
        if (_closed) return;
        if (_window.Dispatcher.CheckAccess()) ApplyWorkArea();
        else _window.Dispatcher.BeginInvoke(() => { if (!_closed) ApplyWorkArea(); });
    }

    private void OnDpiChanged(object? sender, DpiChangedEventArgs e) => OnDpiChangedForTest(e.NewDpi);
    private void OnLocationChanged(object? sender, EventArgs e) => OnLocationChangedForTest();
    private void OnWindowSizeChanged(object? sender, SizeChangedEventArgs e) => UpdateViewportMode();
    private void OnScrollerSizeChanged(object? sender, SizeChangedEventArgs e) => UpdateViewportMode();

    private void OnScrollerScrollChanged(object? sender, ScrollChangedEventArgs e)
    {
        if (_closed) return;
        if (_spec.SizeToContentHeight || _scroller.Focusable || _scroller.ScrollableWidth > 0.5 || _scroller.ScrollableHeight > 0.5)
            UpdateViewportMode();
    }

    private void OnWindowClosed(object? sender, EventArgs e)
    {
        _closed = true;
        _displayEvents.Changed -= OnDisplaySettingsChanged;
        _window.SourceInitialized -= OnSourceInitialized;
        _window.DpiChanged -= OnDpiChanged;
        _window.LocationChanged -= OnLocationChanged;
        _window.SizeChanged -= OnWindowSizeChanged;
        _scroller.SizeChanged -= OnScrollerSizeChanged;
        _scroller.ScrollChanged -= OnScrollerScrollChanged;
        _window.Closed -= OnWindowClosed;
        _hwndSource?.RemoveHook(WndProc);
        _hwndSource = null;
    }

    private void ApplyWorkAreaIfMonitorChanged()
    {
        if (_applyingWorkArea) return;
        var area = CurrentMonitorWorkArea(null);
        if (_lastWorkArea is { } prev && AreClose(prev, area)) return;
        ApplyFit(area);
    }

    private void ApplyWorkArea(DpiScale? dpiOverride = null)
    {
        if (_closed || _applyingWorkArea) return;
        ApplyFit(CurrentMonitorWorkArea(dpiOverride));
    }

    private void ApplyFit(Rect workArea, double? windowWidthOverride = null, double? windowHeightOverride = null)
    {
        _applyingWorkArea = true;
        try
        {
            _lastWorkArea = workArea;
            var fit = WindowFit.FitWindow(_spec, workArea,
                _window.ActualWidth > 0 ? _window.ActualWidth : _window.Width,
                _window.ActualHeight > 0 ? _window.ActualHeight : _window.Height,
                _window.Left,
                _window.Top);
            _window.MinWidth = fit.MinWidth;
            _window.MinHeight = fit.MinHeight;
            if (_spec.SizeToContentHeight)
            {
                _window.MaxWidth = fit.MaxWidth;
                _window.MaxHeight = fit.MaxHeight;
            }
            if (_window.WindowState != WindowState.Maximized)
            {
                if (!AreClose(_window.Width, fit.Width)) _window.Width = fit.Width;
                if (!_spec.SizeToContentHeight && !AreClose(_window.Height, fit.Height)) _window.Height = fit.Height;
                if (!AreClose(_window.Left, fit.Left)) _window.Left = fit.Left;
                if (!AreClose(_window.Top, fit.Top)) _window.Top = fit.Top;
            }
            UpdateViewportMode(windowWidthOverride, windowHeightOverride);
        }
        finally { _applyingWorkArea = false; }
    }

    private void UpdateViewportMode(double? windowWidthOverride = null, double? windowHeightOverride = null)
    {
        double winW = windowWidthOverride ?? (_window.ActualWidth > 0 ? _window.ActualWidth : _window.Width);
        double winH = windowHeightOverride ?? (_window.ActualHeight > 0 ? _window.ActualHeight : (_spec.SizeToContentHeight ? _window.MinHeight : _window.Height));
        double vpW = _scroller.ActualWidth > 0 ? _scroller.ActualWidth : winW;
        double vpH = _scroller.ActualHeight > 0 ? _scroller.ActualHeight : winH;
        bool overflowsV = _spec.SizeToContentHeight &&
                          ((_content.DesiredSize.Height > vpH + 0.5 && vpH > 0) || _scroller.ScrollableHeight > 0.5);

        var vp = WindowFit.FitViewport(_spec, winW, winH, vpW, vpH, overflowsV);

        if (_scroller.HorizontalScrollBarVisibility != vp.HorizontalScrollBarVisibility)
            _scroller.HorizontalScrollBarVisibility = vp.HorizontalScrollBarVisibility;
        if (_scroller.VerticalScrollBarVisibility != vp.VerticalScrollBarVisibility)
            _scroller.VerticalScrollBarVisibility = vp.VerticalScrollBarVisibility;

        bool canFocus = vp.ScrollerFocusable || (_spec.SizeToContentHeight && (_scroller.ScrollableWidth > 0.5 || _scroller.ScrollableHeight > 0.5));
        if (_scroller.Focusable != canFocus)
            _scroller.Focusable = canFocus;

        if (!Equals(_content.Width, vp.ViewWidth))
            _content.Width = vp.ViewWidth;
        if (!Equals(_content.Height, vp.ViewHeight))
            _content.Height = vp.ViewHeight;

        if (vp.HorizontalScrollBarVisibility == ScrollBarVisibility.Disabled && _scroller.HorizontalOffset != 0)
            _scroller.ScrollToHorizontalOffset(0);
        if ((vp.VerticalScrollBarVisibility == ScrollBarVisibility.Disabled || (_spec.SizeToContentHeight && _scroller.ScrollableHeight <= 0.5))
            && _scroller.VerticalOffset != 0)
            _scroller.ScrollToVerticalOffset(0);
    }

    private Rect CurrentMonitorWorkArea(DpiScale? dpiOverride)
    {
        if (_workAreaProvider != null) return _workAreaProvider();

        var hwnd = new WindowInteropHelper(_window).Handle;
        if (hwnd == IntPtr.Zero && _window.Owner != null)
            hwnd = new WindowInteropHelper(_window.Owner).Handle;

        if (hwnd != IntPtr.Zero)
        {
            var monitor = MonitorFromWindow(hwnd, MonitorDefaultToNearest);
            if (monitor != IntPtr.Zero)
            {
                var info = new MonitorInfo { cbSize = Marshal.SizeOf<MonitorInfo>() };
                if (GetMonitorInfoW(monitor, ref info))
                {
                    var fallbackDpi = VisualTreeHelper.GetDpi(_window);
                    (double sx, double sy) = dpiOverride is { } d
                        ? (d.DpiScaleX > 0 ? d.DpiScaleX : 1.0, d.DpiScaleY > 0 ? d.DpiScaleY : 1.0)
                        : QueryMonitorDpiScale(monitor, fallbackDpi);
                    return WindowFit.PhysicalWorkAreaToDips(
                        info.rcWork.Left, info.rcWork.Top, info.rcWork.Right, info.rcWork.Bottom,
                        sx, sy);
                }
            }
        }
        return SystemParameters.WorkArea;
    }

    private static (double scaleX, double scaleY) QueryMonitorDpiScale(IntPtr monitor, DpiScale fallback)
    {
        try
        {
            int hr = GetDpiForMonitor(monitor, MdtEffectiveDpi, out uint dpiX, out uint dpiY);
            return WindowFit.ResolveMonitorDpiScale(hr, dpiX, dpiY, fallback);
        }
        catch (DllNotFoundException) { return (fallback.DpiScaleX > 0 ? fallback.DpiScaleX : 1.0, fallback.DpiScaleY > 0 ? fallback.DpiScaleY : 1.0); }
        catch (EntryPointNotFoundException) { return (fallback.DpiScaleX > 0 ? fallback.DpiScaleX : 1.0, fallback.DpiScaleY > 0 ? fallback.DpiScaleY : 1.0); }
    }

    private static bool AreClose(double a, double b) => double.IsFinite(a) && double.IsFinite(b) && Math.Abs(a - b) < 0.5;
    private static bool AreClose(Rect a, Rect b) => AreClose(a.Left, b.Left) && AreClose(a.Top, b.Top) && AreClose(a.Width, b.Width) && AreClose(a.Height, b.Height);

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeRect { public int Left, Top, Right, Bottom; }

    [StructLayout(LayoutKind.Sequential)]
    private struct MonitorInfo { public int cbSize; public NativeRect rcMonitor, rcWork; public uint dwFlags; }

    [DllImport("user32.dll")]
    private static extern IntPtr MonitorFromWindow(IntPtr hwnd, uint dwFlags);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern bool GetMonitorInfoW(IntPtr hMonitor, ref MonitorInfo lpmi);

    [DllImport("shcore.dll")]
    private static extern int GetDpiForMonitor(IntPtr hmonitor, int dpiType, out uint dpiX, out uint dpiY);
}
