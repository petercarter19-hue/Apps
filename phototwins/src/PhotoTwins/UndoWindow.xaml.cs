using System.Windows;
using System.Windows.Controls;
using System.ComponentModel;

namespace PhotoTwins;

public partial class UndoWindow : Window
{
    public UndoViewModel Model { get; }
    internal WindowClampAdapter FitAdapter { get; }
    internal ScrollViewer ViewportScrollerControl => ViewportScroller;

    public UndoWindow(AppServices services, IRestoreTarget? target = null)
    {
        InitializeComponent();
        Glass.Apply(this);
        Model = new UndoViewModel(services, target);
        View.DataContext = Model;
        View.CloseRequested += Close;
        FitAdapter = new WindowClampAdapter(this, WindowFitSpecs.Undo, ViewportScroller, View);
    }

    internal void ApplyWorkAreaForTest(Rect workArea, double? windowWidth = null, double? windowHeight = null) =>
        FitAdapter.ApplyWorkAreaForTest(workArea, windowWidth, windowHeight);

    protected override void OnClosing(CancelEventArgs e)
    {
        if (Model.IsBusy) { e.Cancel = true; return; }
        base.OnClosing(e);
    }
}
