using System.Windows;
using System.Windows.Controls;

namespace PhotoTwins;

public partial class ConfirmWindow : Window
{
    internal WindowClampAdapter FitAdapter { get; }
    internal ScrollViewer ViewportScrollerControl => ViewportScroller;

    /// <summary>What the user chose. Closing the window any other way counts as Cancel.</summary>
    public DialogChoice Choice { get; private set; } = DialogChoice.Cancel;

    public ConfirmWindow(ConfirmRequest request)
    {
        InitializeComponent();
        Glass.Apply(this);
        Title = request.Title;
        var view = new ConfirmView(request);
        view.Chosen += c => { Choice = c; Close(); };
        Host.Content = view;
        FitAdapter = new WindowClampAdapter(this, WindowFitSpecs.Confirm, ViewportScroller, Host);
    }

    internal void ApplyWorkAreaForTest(Rect workArea, double? windowWidth = null, double? windowHeight = null) =>
        FitAdapter.ApplyWorkAreaForTest(workArea, windowWidth, windowHeight);
}
