using System.Windows;
using System.Windows.Controls;

namespace PhotoTwins;

public partial class UndoView : UserControl
{
    public event Action? CloseRequested;
    public UndoView() { InitializeComponent(); }
    private void OnMessageScrollChanged(object sender, ScrollChangedEventArgs e)
    {
        bool canScroll = MessageScroller.ScrollableHeight > 0.5;
        if (MessageScroller.Focusable != canScroll) MessageScroller.Focusable = canScroll;
    }
    private void OnClose(object sender, RoutedEventArgs e) => CloseRequested?.Invoke();
}
