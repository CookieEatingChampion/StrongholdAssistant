using System.Runtime.InteropServices;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Threading;
using StrongholdAssistant.Desktop;

internal static class WindowIconTests
{
    [DllImport("user32.dll", EntryPoint="SendMessageW")]
    private static extern nint SendMessage(nint hwnd, uint message, nint kind, nint data);

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern uint RegisterWindowMessage(string name);

    internal static void Run()
    {
        if (!OperatingSystem.IsWindows()) throw new PlatformNotSupportedException();
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try
            {
                AppBuilder.Configure<App>().UsePlatformDetect().SetupWithoutStarting();
                var window = new MainWindow(new SimulatorViewModel(), false) { ShowActivated=false };
                bool missing=false;
                void Check(string phase)
                {
                    var handle = window.TryGetPlatformHandle()?.Handle ?? throw new Exception("No HWND");
                    var small = SendMessage(handle,0x007f,0,0);
                    var large = SendMessage(handle,0x007f,1,0);
                    Console.WriteLine($"{phase} small={small} large={large}");
                    missing |= small==0 || large==0;
                }
                try
                {
                    var initial=window.Icon;
                    Check("before show");
                    window.Show();
                    Check("first show");
                    Dispatcher.UIThread.RunJobs();
                    Check("first idle");
                    if (ReferenceEquals(window.Icon, initial)) throw new Exception("No first-show refresh");
                    var current=window.Icon;
                    var created=RegisterWindowMessage("TaskbarButtonCreated");
                    if (created==0) throw new Exception("RegisterWindowMessage failed");
                    SendMessage(window.TryGetPlatformHandle()!.Handle,created,0,0);
                    Dispatcher.UIThread.RunJobs();
                    if (ReferenceEquals(window.Icon,current)) throw new Exception("No taskbar refresh");
                    Check("taskbar recreated");
                    window.Hide();
                    window.Show();
                    Dispatcher.UIThread.RunJobs();
                    Check("restored");
                    if (missing) throw new Exception("Missing native window icons");
                }
                finally { window.Close(); }
            }
            catch (Exception e) { failure=e; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure!=null) throw new Exception("Window icon regression",failure);
    }
}
