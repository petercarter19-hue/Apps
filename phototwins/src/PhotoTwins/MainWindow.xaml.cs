using System.ComponentModel;
using System.Windows;
using System.Windows.Controls;

namespace PhotoTwins;

public partial class MainWindow : Window
{
    private readonly MainViewModel _vm;
    internal WindowClampAdapter FitAdapter { get; }
    internal ScrollViewer ViewportScrollerControl => ViewportScroller;
    private bool _closingAfterStop;

    public MainWindow(MainViewModel vm) : this(vm, null, null) { }

    internal MainWindow(MainViewModel vm, Func<Rect>? workAreaProvider, IDisplaySettingsEvents? displayEvents = null)
    {
        _vm = vm;
        InitializeComponent();
        Glass.Apply(this, hero: true);
        View.DataContext = vm;
        FitAdapter = new WindowClampAdapter(this, WindowFitSpecs.Main, ViewportScroller, View, workAreaProvider, displayEvents);
    }

    internal void ApplyWorkAreaForTest(Rect workArea, double? windowWidth = null, double? windowHeight = null) =>
        FitAdapter.ApplyWorkAreaForTest(workArea, windowWidth, windowHeight);

    /// <summary>Closing mid-scan stops it and saves what's done first, so the next launch can continue.</summary>
    protected override async void OnClosing(CancelEventArgs e)
    {
        var restoring = OwnedWindows.OfType<UndoWindow>().Where(w => w.Model.IsBusy).Select(w => w.Model.WaitUntilIdleAsync()).ToArray();
        if (_vm.IsWorking || restoring.Length > 0)
        {
            e.Cancel = true;
            if (_closingAfterStop) return;
            _closingAfterStop = true;
            try
            {
                await _vm.StopAndWaitAsync();
                await Task.WhenAll(restoring);
            }
            finally { _closingAfterStop = false; }
            Close();
            return;
        }
        base.OnClosing(e);
    }
}
