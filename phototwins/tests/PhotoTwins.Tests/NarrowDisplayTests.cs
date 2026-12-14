using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using PhotoTwins.Tests.Support;

namespace PhotoTwins.Tests;

/// <summary>Regression tests for MainWindow/MainView reachability on narrow working areas without altering standard-width layout.</summary>
[Collection("WPF")]
public class NarrowDisplayTests
{
    [Fact]
    public void Narrow_652x1411_working_area_clamps_window_min_width_and_bounds_inside_screen()
    {
        var narrow = new Rect(0, 0, 652, 1411);
        var fit = MainWindowFit.FitWindow(narrow, currentWidth: 1280, currentHeight: 860, currentLeft: 100, currentTop: 100);

        Assert.Equal(652, fit.MinWidth);
        Assert.Equal(560, fit.MinHeight);
        Assert.Equal(652, fit.Width);
        Assert.Equal(860, fit.Height);
        Assert.True(fit.Left >= narrow.Left && fit.Left + fit.Width <= narrow.Right);
        Assert.True(fit.Top >= narrow.Top && fit.Top + fit.Height <= narrow.Bottom);
    }

    [Fact]
    public void Standard_and_reentry_working_areas_preserve_normal_min_widths_and_bounds()
    {
        var standard = new Rect(0, 0, 1920, 1080);
        var narrow = new Rect(1920, 0, 652, 1411);
        var shortArea = new Rect(0, 0, 1280, 500);

        var s1 = MainWindowFit.FitWindow(standard, 1280, 860, double.NaN, double.NaN);
        Assert.Equal(1080, s1.MinWidth);
        Assert.Equal(560, s1.MinHeight);
        Assert.Equal(1280, s1.Width);
        Assert.Equal(860, s1.Height);

        // Move to narrow portrait display (652x1411): min width shrinks to fit.
        var n1 = MainWindowFit.FitWindow(narrow, s1.Width, s1.Height, s1.Left, s1.Top);
        Assert.Equal(652, n1.MinWidth);
        Assert.Equal(652, n1.Width);
        Assert.Equal(1920, n1.Left);

        // Re-enter standard display (1920x1080): normal min width 1080 is restored cleanly.
        var s2 = MainWindowFit.FitWindow(standard, n1.Width, n1.Height, n1.Left, n1.Top);
        Assert.Equal(1080, s2.MinWidth);
        Assert.Equal(560, s2.MinHeight);
        Assert.True(s2.Width >= 1080 && s2.Width <= standard.Width);
        Assert.True(s2.Left >= standard.Left && s2.Left + s2.Width <= standard.Right);

        // Short display (< 560) and re-entry back to standard height.
        var sh = MainWindowFit.FitWindow(shortArea, s2.Width, s2.Height, s2.Left, s2.Top);
        Assert.Equal(500, sh.MinHeight);
        Assert.Equal(500, sh.Height);
        var s3 = MainWindowFit.FitWindow(standard, sh.Width, sh.Height, sh.Left, sh.Top);
        Assert.Equal(560, s3.MinHeight);
        Assert.True(s3.Height >= 560);
    }

    [Fact]
    public void Physical_work_area_is_converted_by_DPI_scale_before_fitting()
    {
        // 1304 x 2822 physical pixels at 200% DPI = 652 x 1411 DIPs.
        var dips = MainWindowFit.PhysicalWorkAreaToDips(0, 0, 1304, 2822, dpiScaleX: 2.0, dpiScaleY: 2.0);
        Assert.Equal(new Rect(0, 0, 652, 1411), dips);

        var fit = MainWindowFit.FitWindow(dips, 1280, 860, 0, 0);
        Assert.Equal(652, fit.MinWidth);
        Assert.Equal(652, fit.Width);
    }

    [Fact]
    public void Viewport_scrollbars_engage_only_below_designed_minimum_and_restore_disabled_on_reentry()
    {
        var narrow = MainWindowFit.FitViewport(windowWidth: 652, windowHeight: 860, viewportWidth: 636, viewportHeight: 820);
        Assert.Equal(ScrollBarVisibility.Auto, narrow.HorizontalScrollBarVisibility);
        Assert.Equal(ScrollBarVisibility.Disabled, narrow.VerticalScrollBarVisibility);
        Assert.Equal(1064, narrow.ViewWidth);
        Assert.True(double.IsNaN(narrow.ViewHeight));
        Assert.True(narrow.ScrollerFocusable);

        var minStandard = MainWindowFit.FitViewport(windowWidth: 1080, windowHeight: 560, viewportWidth: 1064, viewportHeight: 520);
        Assert.Equal(ScrollBarVisibility.Disabled, minStandard.HorizontalScrollBarVisibility);
        Assert.Equal(ScrollBarVisibility.Disabled, minStandard.VerticalScrollBarVisibility);
        Assert.True(double.IsNaN(minStandard.ViewWidth));
        Assert.True(double.IsNaN(minStandard.ViewHeight));
        Assert.False(minStandard.ScrollerFocusable);

        var standard = MainWindowFit.FitViewport(windowWidth: 1280, windowHeight: 860, viewportWidth: 1264, viewportHeight: 820);
        Assert.Equal(ScrollBarVisibility.Disabled, standard.HorizontalScrollBarVisibility);
        Assert.Equal(ScrollBarVisibility.Disabled, standard.VerticalScrollBarVisibility);
        Assert.True(double.IsNaN(standard.ViewWidth));
        Assert.True(double.IsNaN(standard.ViewHeight));
        Assert.False(standard.ScrollerFocusable);
    }

    [Fact]
    public async Task Narrow_652x1411_MainWindow_makes_third_shared_card_and_right_controls_reachable_without_breaking_ordinary_width()
    {
        using var e = new Step3Env("narrow-652");
        e.S.Settings.SharedFolders.Add(Path.Combine(e.Ws.Pictures, "FamilyShare"));
        e.Identical(91, "FamilyShare\\shared_a.jpg", "FamilyShare\\shared_b.jpg", "Mine\\local_c.jpg");
        await e.ScanAsync();

        WpfHost.Run(() =>
        {
            var win = new MainWindow(e.Vm, () => new Rect(0, 0, 652, 1411));
            var scroller = (ScrollViewer)win.FindName("ViewportScroller");
            var view = (MainView)win.FindName("View");
            win.Content = null; // detach so SelfCheck.Host can measure/arrange off-screen without showing a real Window

            // Host the window's content at narrow 652x860 off-screen without ever showing a window or touching a real monitor.
            var host = SelfCheck.Host(scroller, 652, 860, 1.0);
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411), 652, 860);
            host.UpdateLayout();
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.Equal(652, win.MinWidth);
            Assert.Equal(652, win.Width);
            Assert.Equal(ScrollBarVisibility.Auto, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.VerticalScrollBarVisibility);
            Assert.True(scroller.Focusable);
            Assert.True(scroller.ScrollableWidth > 0, "Narrow 652px viewport should allow horizontal scrolling to reach off-screen cards/controls.");

            // Native keyboard/focus BringIntoView on right-hand button brings both right-hand controls and 3rd card into [0, 652].
            var scanBtn = (Button)view.FindName("ScanButton");
            var undoBtn = (Button)view.FindName("UndoButton");
            var removeAllBtn = (Button)view.FindName("RemoveAllExactButton");
            var removeGroupBtn = FindButtonByPrefix(view, "Remove the others");
            var sharedNote = FindTextBlock(view, "The copy in the shared folder always stays.");
            Assert.NotNull(removeGroupBtn);
            Assert.NotNull(sharedNote);

            removeGroupBtn!.BringIntoView();
            WpfHost.DoEvents();
            host.UpdateLayout();
            Assert.True(scroller.HorizontalOffset > 0);

            foreach (FrameworkElement el in new FrameworkElement[] { removeGroupBtn!, sharedNote! })
            {
                var topLeft = el.TranslatePoint(new Point(0, 0), scroller);
                Assert.True(topLeft.X >= -0.5 && topLeft.X + el.ActualWidth <= 652.5,
                    $"{el.Name ?? sharedNote!.Text} should fit inside 652px after BringIntoView (x={topLeft.X:0.0}, w={el.ActualWidth:0.0}).");
            }

            // Focusing/bringing into view the farthest-right header control brings all right-hand controls and the 3rd card into [0, 652].
            scanBtn.BringIntoView();
            WpfHost.DoEvents();
            host.UpdateLayout();

            foreach (FrameworkElement el in new FrameworkElement[] { scanBtn, undoBtn, removeAllBtn, removeGroupBtn!, sharedNote! })
            {
                var topLeft = el.TranslatePoint(new Point(0, 0), scroller);
                Assert.True(topLeft.X >= -0.5 && topLeft.X + el.ActualWidth <= 652.5,
                    $"{el.Name ?? sharedNote!.Text} should fit inside 652px after ScanButton BringIntoView (x={topLeft.X:0.0}, w={el.ActualWidth:0.0}).");
            }

            // Native ScrollViewer line scrolling works smoothly back and forth.
            scroller.ScrollToHorizontalOffset(0);
            WpfHost.DoEvents();
            host.UpdateLayout();
            scroller.LineRight();
            WpfHost.DoEvents();
            host.UpdateLayout();
            Assert.True(scroller.HorizontalOffset > 0);
            scroller.LineLeft();
            WpfHost.DoEvents();
            host.UpdateLayout();
            Assert.Equal(0, scroller.HorizontalOffset);

            Assert.Empty(SelfCheck.FindCutOffText(view));
            Assert.Empty(SelfCheck.FindLowContrastText(view, SelfCheck.PageBackground()));
            Assert.Empty(GlassChecks.WorstCase(view));

            // Short + narrow viewport (652x500) enables vertical scroll too without collapsing VirtualizingStackPanel.
            host.Height = 500;
            host.Measure(new Size(652, 500));
            host.Arrange(new Rect(0, 0, 652, 500));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 500), 652, 500);
            WpfHost.DoEvents();
            host.UpdateLayout();
            Assert.Equal(ScrollBarVisibility.Auto, scroller.VerticalScrollBarVisibility);
            Assert.Equal(560, view.Height);

            // Start from non-zero offsets; widening back must auto-reset both scroll offsets without manual resets.
            scroller.ScrollToHorizontalOffset(250);
            scroller.ScrollToVerticalOffset(80);
            WpfHost.DoEvents();
            host.UpdateLayout();
            Assert.True(scroller.HorizontalOffset > 0);
            Assert.True(scroller.VerticalOffset > 0);

            // Re-enter ordinary 1280x860 width: scrollbars return to Disabled, offsets auto-reset, and layout matches ordinary widths.
            host.Width = 1280;
            host.Height = 860;
            host.Measure(new Size(1280, 860));
            host.Arrange(new Rect(0, 0, 1280, 860));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 1920, 1080), 1280, 860);
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.Equal(1080, win.MinWidth);
            Assert.Equal(560, win.MinHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.VerticalScrollBarVisibility);
            Assert.Equal(0, scroller.HorizontalOffset);
            Assert.Equal(0, scroller.VerticalOffset);
            Assert.False(scroller.Focusable);
            Assert.True(double.IsNaN(view.Width));
            Assert.True(double.IsNaN(view.Height));
            Assert.Equal(0, scroller.ScrollableWidth);
            Assert.Empty(SelfCheck.FindCutOffText(view));
        });
    }

    [Fact]
    public void PhysicalWorkAreaToDips_Converts_Using_Specified_Dpi_Scale_And_Guards_NonPositive()
    {
        Assert.Equal(new Rect(0, 0, 1280, 720), WindowFit.PhysicalWorkAreaToDips(0, 0, 1920, 1080, 1.5, 1.5));
        Assert.Equal(new Rect(1920, 0, 3840, 2160), WindowFit.PhysicalWorkAreaToDips(1920, 0, 5760, 2160, 0, -1));
    }

    [Fact]
    public async Task Same_Origin_Work_Area_Shrink_At_Unchanged_Dpi_Updates_On_Display_Events_And_Unsubscribes_On_Close()
    {
        using var e = new Step3Env("narrow-display-events");
        e.Identical(101, "a.jpg", "b.jpg");
        await e.ScanAsync();

        var events = new TestDisplaySettingsEvents();
        var currentWorkArea = new Rect(0, 0, 1920, 1080);

        WpfHost.Run(() =>
        {
            var win = new MainWindow(e.Vm, () => currentWorkArea, events) { Left = 0, Top = 0 };
            win.ApplyWorkAreaForTest(currentWorkArea);
            Assert.Equal(1280, win.Width);
            Assert.Equal(1, events.SubscriberCount);

            // Shrink work area at unchanged origin (0, 0) and unchanged DPI via SystemEvents simulation.
            currentWorkArea = new Rect(0, 0, 652, 1411);
            events.Raise();
            Assert.Equal(652, win.Width);
            Assert.Equal(652, win.MinWidth);
            Assert.Equal(ScrollBarVisibility.Auto, win.ViewportScrollerControl.HorizontalScrollBarVisibility);

            // Shrink further via WM_DISPLAYCHANGE and WM_SETTINGCHANGE(SPI_SETWORKAREA).
            currentWorkArea = new Rect(0, 0, 600, 500);
            Assert.True(win.FitAdapter.HandleWindowMessageForTest(WindowClampAdapter.WmDisplayChange, IntPtr.Zero));
            Assert.Equal(600, win.Width);
            Assert.Equal(500, win.Height);
            Assert.Equal(ScrollBarVisibility.Auto, win.ViewportScrollerControl.VerticalScrollBarVisibility);

            currentWorkArea = new Rect(0, 0, 1920, 1080);
            Assert.True(win.FitAdapter.HandleWindowMessageForTest(WindowClampAdapter.WmSettingChange, (IntPtr)WindowClampAdapter.SpiSetWorkArea));
            Assert.Equal(1080, win.MinWidth);
            Assert.Equal(ScrollBarVisibility.Disabled, win.ViewportScrollerControl.HorizontalScrollBarVisibility);

            win.Close();
            Assert.Equal(0, events.SubscriberCount);
        });
    }

    [Fact]
    public async Task Drag_Move_Defers_Clamping_Until_ExitSizeMove()
    {
        using var e = new Step3Env("narrow-drag-defer");
        e.Identical(102, "a.jpg", "b.jpg");
        await e.ScanAsync();

        var events = new TestDisplaySettingsEvents();
        var currentWorkArea = new Rect(0, 0, 1920, 1080);

        WpfHost.Run(() =>
        {
            var win = new MainWindow(e.Vm, () => currentWorkArea, events) { Left = 100, Top = 100 };
            win.ApplyWorkAreaForTest(currentWorkArea);
            Assert.Equal(1280, win.Width);

            // Enter drag loop: LocationChanged across monitor boundary must not snap/clamp mid-drag.
            Assert.True(win.FitAdapter.HandleWindowMessageForTest(WindowClampAdapter.WmEnterSizeMove, IntPtr.Zero));
            currentWorkArea = new Rect(1920, 0, 652, 1411);
            win.FitAdapter.OnLocationChangedForTest();
            Assert.Equal(1280, win.Width);

            // Exiting drag loop applies final monitor work-area clamp cleanly.
            Assert.True(win.FitAdapter.HandleWindowMessageForTest(WindowClampAdapter.WmExitSizeMove, IntPtr.Zero));
            Assert.Equal(652, win.Width);
            Assert.Equal(1920, win.Left);
            Assert.Equal(652, win.MinWidth);
            Assert.Equal(ScrollBarVisibility.Auto, win.ViewportScrollerControl.HorizontalScrollBarVisibility);

            win.Close();
        });
    }

    [Fact]
    public async Task UndoWindow_All_Controls_Reachable_At_652x1411_And_Narrower_Without_Clipped_Text()
    {
        using var e = new Step3Env("narrow-undo-205");
        for (int i = 0; i < 205; i++)
            e.Identical(3000 + i, $"G{i % 10}\\very_long_sample_photo_name_{i:000}_a.jpg", $"G{i % 10}\\very_long_sample_photo_name_{i:000}_b.jpg");
        await e.ScanAsync();
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        WpfHost.Run(() =>
        {
            var win = new UndoWindow(e.S, e.Vm);
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411));
            Assert.Equal(652, win.Width);
            Assert.Equal(620, win.MinWidth);
            Assert.True(win.Height <= 1411);
            Assert.Equal(ScrollBarVisibility.Disabled, win.ViewportScrollerControl.HorizontalScrollBarVisibility);

            var view = win.View;
            var scroller = win.ViewportScrollerControl;
            win.Content = null;
            var host = SelfCheck.Host(scroller, 652, win.Height, 1);
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411), 652, win.Height);
            WpfHost.DoEvents();
            host.UpdateLayout();

            var putBack = FindExactButton(view, "Put back");
            var putBackAll = FindExactButton(view, "Put back all");
            var showMore = FindExactButton(view, "Show more");
            var close = FindExactButton(view, "Close");
            Assert.NotNull(putBack);
            Assert.NotNull(putBackAll);
            Assert.NotNull(showMore);
            Assert.NotNull(close);
            Assert.NotSame(putBack, putBackAll);

            foreach (var btn in new[] { putBack!, putBackAll!, showMore!, close! })
            {
                btn.BringIntoView();
                WpfHost.DoEvents();
                host.UpdateLayout();
                var topLeft = btn.TranslatePoint(new Point(0, 0), host);
                Assert.True(topLeft.X >= -0.5 && topLeft.X + btn.ActualWidth <= 652.5,
                    $"Button '{btn.Content}' overflowed 652px width (x={topLeft.X:0.0}, w={btn.ActualWidth:0.0}).");
                Assert.True(topLeft.Y >= -0.5 && topLeft.Y + btn.ActualHeight <= win.Height + 0.5,
                    $"Button '{btn.Content}' overflowed viewport height (y={topLeft.Y:0.0}, h={btn.ActualHeight:0.0}).");
            }

            Assert.Empty(SelfCheck.FindCutOffText(view));
            Assert.Empty(SelfCheck.FindLowContrastText(view, SelfCheck.PageBackground()));
            Assert.Empty(GlassChecks.WorstCase(view));

            // Below UndoWindow's DesignedMin (620x400): outer scrollbars engage so all controls stay reachable and unclipped.
            host.Width = 500;
            host.Height = 320;
            host.Measure(new Size(500, 320));
            host.Arrange(new Rect(0, 0, 500, 320));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 500, 320), 500, 320);
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.Equal(500, win.MinWidth);
            Assert.Equal(320, win.MinHeight);
            Assert.Equal(ScrollBarVisibility.Auto, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Auto, scroller.VerticalScrollBarVisibility);
            Assert.True(scroller.Focusable);
            Assert.True(scroller.ScrollableWidth > 0);
            Assert.True(scroller.ScrollableHeight > 0);

            close!.BringIntoView();
            WpfHost.DoEvents();
            host.UpdateLayout();
            var closePt = close.TranslatePoint(new Point(0, 0), scroller);
            Assert.True(closePt.X >= -0.5 && closePt.X + close.ActualWidth <= 500.5);
            Assert.True(closePt.Y >= -0.5 && closePt.Y + close.ActualHeight <= 320.5);
            Assert.Empty(SelfCheck.FindCutOffText(view));

            // Widening back to standard desktop auto-resets scroll offsets and disables outer scroller.
            host.Width = 940;
            host.Height = 700;
            host.Measure(new Size(940, 700));
            host.Arrange(new Rect(0, 0, 940, 700));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 1920, 1080), 940, 700);
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.Equal(620, win.MinWidth);
            Assert.Equal(400, win.MinHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.VerticalScrollBarVisibility);
            Assert.Equal(0, scroller.HorizontalOffset);
            Assert.Equal(0, scroller.VerticalOffset);
            Assert.False(scroller.Focusable);

            win.Close();
        });
    }

    [Fact]
    public async Task Secondary_Dialogs_Fit_652x1411_And_Smaller_Work_Areas_And_Reset_On_Reentry()
    {
        using var e = new Step3Env("narrow-secondary-all");
        e.Identical(401, "one.jpg", "two.jpg");
        await e.ScanAsync();
        var cards = e.Vm.ExactGroups[0].Cards;
        e.Dialogs.Answer(DialogChoice.Primary);
        await e.RemoveAllExactAsync();

        WpfHost.Run(() =>
        {
            var folders = new FoldersWindow(e.S.Folders);
            folders.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411));
            Assert.Equal(652, folders.Width);
            Assert.Equal(580, folders.MinWidth);
            Assert.Equal(ScrollBarVisibility.Disabled, folders.ViewportScrollerControl.HorizontalScrollBarVisibility);

            folders.ApplyWorkAreaForTest(new Rect(0, 0, 500, 320), 500, 320);
            Assert.Equal(500, folders.MinWidth);
            Assert.Equal(320, folders.MinHeight);
            Assert.Equal(ScrollBarVisibility.Auto, folders.ViewportScrollerControl.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Auto, folders.ViewportScrollerControl.VerticalScrollBarVisibility);
            Assert.True(folders.ViewportScrollerControl.Focusable);

            folders.ApplyWorkAreaForTest(new Rect(0, 0, 1920, 1080), 780, 880);
            Assert.Equal(580, folders.MinWidth);
            Assert.Equal(620, folders.MinHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, folders.ViewportScrollerControl.HorizontalScrollBarVisibility);
            Assert.False(folders.ViewportScrollerControl.Focusable);
            folders.Close();

            var viewer = new ViewerWindow(cards, 0, e.S);
            viewer.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411));
            Assert.Equal(652, viewer.Width);
            Assert.Equal(640, viewer.MinWidth);
            Assert.Equal(ScrollBarVisibility.Disabled, viewer.ViewportScrollerControl.HorizontalScrollBarVisibility);

            viewer.ApplyWorkAreaForTest(new Rect(0, 0, 500, 320), 500, 320);
            Assert.Equal(500, viewer.MinWidth);
            Assert.Equal(320, viewer.MinHeight);
            Assert.Equal(ScrollBarVisibility.Auto, viewer.ViewportScrollerControl.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Auto, viewer.ViewportScrollerControl.VerticalScrollBarVisibility);

            viewer.ApplyWorkAreaForTest(new Rect(0, 0, 1920, 1080), 1180, 860);
            Assert.Equal(640, viewer.MinWidth);
            Assert.Equal(460, viewer.MinHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, viewer.ViewportScrollerControl.HorizontalScrollBarVisibility);
            viewer.Close();

            var problems = new ProblemsWindow(e.Vm.Result!, e.S.Log);
            problems.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411));
            Assert.Equal(652, problems.Width);
            Assert.Equal(560, problems.MinWidth);
            Assert.Equal(ScrollBarVisibility.Disabled, problems.ViewportScrollerControl.HorizontalScrollBarVisibility);

            problems.ApplyWorkAreaForTest(new Rect(0, 0, 480, 300), 480, 300);
            Assert.Equal(480, problems.MinWidth);
            Assert.Equal(300, problems.MinHeight);
            Assert.Equal(ScrollBarVisibility.Auto, problems.ViewportScrollerControl.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Auto, problems.ViewportScrollerControl.VerticalScrollBarVisibility);

            problems.ApplyWorkAreaForTest(new Rect(0, 0, 1920, 1080), 860, 620);
            Assert.Equal(560, problems.MinWidth);
            Assert.Equal(360, problems.MinHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, problems.ViewportScrollerControl.HorizontalScrollBarVisibility);
            problems.Close();
        });
    }

    [Fact]
    public void ConfirmWindow_Fits_Narrow_And_Short_Work_Areas_Without_Clipping_Buttons()
    {
        WpfHost.Run(() =>
        {
            var req = new ConfirmRequest(
                "Remove extra shared copies?",
                "PhotoTwins found extra shared copies in this group. Confirming removes the extra shared copy to the Recycle Bin while keeping one shared copy in the group. " +
                string.Join(" ", Enumerable.Repeat("Additional detail line ensuring wrapped vertical overflow on short screens.", 6)),
                "Remove extra copies",
                "Keep all shared copies",
                "Cancel",
                DialogChoice.Cancel);
            var win = new ConfirmWindow(req);
            var scroller = win.ViewportScrollerControl;

            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 1411));
            Assert.Equal(640, win.Width);
            Assert.Equal(652, win.MaxWidth);
            Assert.Equal(1411, win.MaxHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.HorizontalScrollBarVisibility);
            Assert.False(scroller.Focusable);

            // Height >= 180 (DesignedMinHeight) yet shorter than wrapped detail height still overflows vertically via Auto scroll.
            win.Content = null;
            var host = SelfCheck.Host(scroller, 640, 190, 1);
            win.ApplyWorkAreaForTest(new Rect(0, 0, 652, 190), 640, 190);
            WpfHost.DoEvents();
            host.UpdateLayout();
            Assert.Equal(190, win.MaxHeight);
            Assert.Equal(ScrollBarVisibility.Disabled, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Auto, scroller.VerticalScrollBarVisibility);
            Assert.True(scroller.ScrollableHeight > 0);
            Assert.True(scroller.Focusable);

            // Narrow + short work area (480x200): clamps MaxWidth/MaxHeight and makes all buttons reachable via scroll.
            host.Width = 480;
            host.Height = 170;
            host.Measure(new Size(480, 170));
            host.Arrange(new Rect(0, 0, 480, 170));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 480, 200), 480, 170);
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.Equal(480, win.MaxWidth);
            Assert.Equal(200, win.MaxHeight);
            Assert.Equal(ScrollBarVisibility.Auto, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(ScrollBarVisibility.Auto, scroller.VerticalScrollBarVisibility);
            Assert.True(scroller.Focusable);

            var primary = FindButtonByPrefix(scroller, "Remove extra");
            var secondary = FindButtonByPrefix(scroller, "Keep all");
            var cancel = FindButtonByPrefix(scroller, "Cancel");
            Assert.NotNull(primary);
            Assert.NotNull(secondary);
            Assert.NotNull(cancel);

            foreach (var btn in new[] { primary!, secondary!, cancel! })
            {
                btn.BringIntoView();
                WpfHost.DoEvents();
                host.UpdateLayout();
                var pt = btn.TranslatePoint(new Point(0, 0), scroller);
                Assert.True(pt.X >= -0.5 && pt.X + btn.ActualWidth <= 480.5);
                Assert.True(pt.Y >= -0.5 && pt.Y + btn.ActualHeight <= 170.5);
            }

            // Widening back auto-resets scroll offset and returns to standard ConfirmWindow width.
            host.Width = 640;
            host.Height = 320;
            host.Measure(new Size(640, 320));
            host.Arrange(new Rect(0, 0, 640, 320));
            win.ApplyWorkAreaForTest(new Rect(0, 0, 1920, 1080), 640, 320);
            WpfHost.DoEvents();
            host.UpdateLayout();

            Assert.Equal(ScrollBarVisibility.Disabled, scroller.HorizontalScrollBarVisibility);
            Assert.Equal(0, scroller.HorizontalOffset);
            Assert.Equal(0, scroller.VerticalOffset);
            Assert.False(scroller.Focusable);

            win.Close();
        });
    }

    [Fact]
    public async Task Mixed_Dpi_LocationChanged_Before_DpiChanged_Uses_Active_Window_Dpi_Then_Settles_Without_Loops()
    {
        using var e = new Step3Env("narrow-mixed-dpi-transform");
        e.Identical(105, "a.jpg", "b.jpg");
        await e.ScanAsync();

        // Simulate PerMonitorV2 move from 100% (1.0) Monitor A to 200% (2.0) Monitor B (physical rcWork 1920..5760).
        // Before DpiChanged arrives, WPF's active transform is still 1.0, so converting rcWork with active DPI 1.0
        // keeps Left=1920 -> physical 1920 (Monitor B), instead of Left=960 -> physical 960 (bounced onto Monitor A).
        var targetPhysicalLeft = 1920;
        var areaInActiveDips = WindowFit.PhysicalWorkAreaToDips(targetPhysicalLeft, 0, 5760, 2160, 1.0, 1.0);
        var fitPreDpi = WindowFit.FitWindow(WindowFitSpecs.Main, areaInActiveDips, 1280, 860, 1920, 0);
        Assert.Equal(1920, fitPreDpi.Left);

        // Reverse: 200% (2.0) Monitor B -> 100% (1.0) Monitor A (physical rcWork 3840..5760) while active DPI is still 2.0:
        // Active DPI 2.0 -> Left=1920 DIPs -> WPF renders at 1920*2.0 = 3840 physical px (on Monitor A, not 7680 off-screen).
        var areaReverseActive = WindowFit.PhysicalWorkAreaToDips(3840, 0, 5760, 1080, 2.0, 2.0);
        var fitReversePreDpi = WindowFit.FitWindow(WindowFitSpecs.Main, areaReverseActive, 1280, 860, 1920, 0);
        Assert.Equal(1920, fitReversePreDpi.Left);

        // Once WPF updates DPI via DpiChanged(2.0), WindowFit settles onto Monitor B DIPs (960, 0, 1920, 1080) with no loop.
        var events = new TestDisplaySettingsEvents();
        var currentWorkArea = areaInActiveDips;
        WpfHost.Run(() =>
        {
            int applyCount = 0;
            var win = new MainWindow(e.Vm, () => { applyCount++; return currentWorkArea; }, events) { Left = 1920, Top = 0 };
            win.ApplyWorkAreaForTest(currentWorkArea);
            Assert.Equal(1920, win.Left);

            currentWorkArea = WindowFit.PhysicalWorkAreaToDips(1920, 0, 5760, 2160, 2.0, 2.0);
            win.FitAdapter.OnDpiChangedForTest(new DpiScale(2.0, 2.0));
            Assert.Equal(1600, win.Left);
            Assert.Equal(1280, win.Width);
            Assert.True(win.Left >= currentWorkArea.Left && win.Left + win.Width <= currentWorkArea.Right);

            // Repeated LocationChanged on the same settled monitor does not re-fit or loop.
            int beforeLoc = applyCount;
            win.FitAdapter.OnLocationChangedForTest();
            Assert.Equal(beforeLoc + 1, applyCount);
            Assert.Equal(1600, win.Left);
            win.Close();
        });
    }

    [Fact]
    public void ConfirmWindow_SizeToContent_Bottom_Reclamps_Inside_Short_WorkArea_Without_Clipping_Buttons()
    {
        WpfHost.Run(() =>
        {
            var req = new ConfirmRequest(
                "Remove extra shared copies?",
                "Long wrapped detail text.",
                "Remove extra copies",
                "Keep all shared copies",
                "Cancel",
                DialogChoice.Cancel);
            var win = new ConfirmWindow(req) { Left = 50, Top = 260 };
            // On initial fit before ActualHeight > 0, FitWindow assumes MinHeight=180 so Top=260 fits inside Bottom=460.
            // Once SizeToContent expands ActualHeight to 300 (> 460 - 260), post-layout re-clamping must move Top <= 160.
            win.ApplyWorkAreaForTest(new Rect(0, 0, 800, 460));
            Assert.Equal(260, win.Top);

            win.FitAdapter.ReclampSizeToContentForTest(actualWidth: 640, actualHeight: 300);
            Assert.True(win.Top <= 160.5, $"Expected Top <= 160 so bottom buttons stay inside 460px work area, got Top={win.Top:0.0}.");
            Assert.True(win.Top >= 0);

            win.Close();
        });
    }

    private sealed class TestDisplaySettingsEvents : IDisplaySettingsEvents
    {
        private EventHandler? _changed;
        public int SubscriberCount { get; private set; }

        public event EventHandler? Changed
        {
            add { _changed += value; SubscriberCount++; }
            remove { _changed -= value; SubscriberCount = Math.Max(0, SubscriberCount - 1); }
        }

        public void Raise() => _changed?.Invoke(this, EventArgs.Empty);
    }

    private static Button? FindExactButton(DependencyObject root, string exactText)
    {
        if (root is Button b && b.Content is string s && string.Equals(s, exactText, StringComparison.Ordinal) && b.Visibility == Visibility.Visible) return b;
        int n = VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < n; i++)
            if (FindExactButton(VisualTreeHelper.GetChild(root, i), exactText) is { } found) return found;
        return null;
    }

    private static Button? FindButtonByPrefix(DependencyObject root, string prefix)
    {
        if (root is Button b && b.Content is string s && s.StartsWith(prefix, StringComparison.Ordinal) && b.Visibility == Visibility.Visible) return b;
        int n = VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < n; i++)
            if (FindButtonByPrefix(VisualTreeHelper.GetChild(root, i), prefix) is { } found) return found;
        return null;
    }

    private static TextBlock? FindTextBlock(DependencyObject root, string text)
    {
        if (root is TextBlock tb && tb.Text == text && tb.Visibility == Visibility.Visible) return tb;
        int n = VisualTreeHelper.GetChildrenCount(root);
        for (int i = 0; i < n; i++)
            if (FindTextBlock(VisualTreeHelper.GetChild(root, i), text) is { } found) return found;
        return null;
    }
}
