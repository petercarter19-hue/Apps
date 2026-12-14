using System.Windows;
using System.Windows.Controls;
using System.Windows.Input;

namespace PhotoTwins;

public partial class ViewerWindow : Window
{
    public ViewerViewModel Model { get; }
    internal WindowClampAdapter FitAdapter { get; }
    internal ScrollViewer ViewportScrollerControl => ViewportScroller;

    public ViewerWindow(IReadOnlyList<CardVm> cards, int index, AppServices services)
    {
        InitializeComponent();
        Glass.Apply(this);
        Model = new ViewerViewModel(cards, index, services);
        View.DataContext = Model;
        View.CloseRequested += Close;
        FitAdapter = new WindowClampAdapter(this, WindowFitSpecs.Viewer, ViewportScroller, View);
        PreviewKeyDown += (_, e) => { if (View.HandleKey(e.Key)) e.Handled = true; };
        Loaded += (_, _) => _ = Model.LoadCurrentAsync();
    }

    internal void ApplyWorkAreaForTest(Rect workArea, double? windowWidth = null, double? windowHeight = null) =>
        FitAdapter.ApplyWorkAreaForTest(workArea, windowWidth, windowHeight);
}
