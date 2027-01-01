using System.Runtime.InteropServices;
using Avalonia.Controls;
using Avalonia.Platform;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

public sealed partial class MainWindow
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern uint RegisterWindowMessage(string name);

    private void BindTaskbarIcon()
    {
        if (!OperatingSystem.IsWindows() || Icon is not { } original ||
            this.TryGetPlatformHandle()?.HandleDescriptor != "HWND") return;

        // Explorer can cache the default icon before the first taskbar button exists.
        // Reapply through Avalonia so it owns both native icon handles.
        var buttonCreated = RegisterWindowMessage("TaskbarButtonCreated");
        WindowIcon? alternate = null;
        bool pending = false;
        void Refresh()
        {
            if (pending || _closed) return;
            pending = true;
            Dispatcher.UIThread.Post(() =>
            {
                pending = false;
                if (_closed || !IsVisible) return;
                if (alternate == null)
                {
                    using var stream = AssetLoader.Open(new Uri("avares://StrongholdAssistant.Desktop/Assets/AppIcon.ico"));
                    alternate = new WindowIcon(stream);
                }
                Icon = ReferenceEquals(Icon, original) ? alternate : original;
            }, DispatcherPriority.Background);
        }

        nint OnMessage(nint hwnd, uint message, nint wParam, nint lParam, ref bool handled)
        {
            if (message == buttonCreated) Refresh();
            return 0;
        }

        // Opened also covers elevated windows that don't receive Explorer's message.
        Opened += (_, _) => Refresh();
        if (buttonCreated == 0) return;
        Win32Properties.AddWndProcHookCallback(this, OnMessage);
        Closed += (_, _) => Win32Properties.RemoveWndProcHookCallback(this, OnMessage);
    }
}
