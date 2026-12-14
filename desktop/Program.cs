using Avalonia;

namespace StrongholdAssistant.Desktop;

internal static class Program
{
    [STAThread]
    private static void Main(string[] args)
    {
        if (args.FirstOrDefault() == "--apply-update")
        {
            DesktopInstaller.Apply(args);
            return;
        }
        AppBuilder.Configure<App>().UsePlatformDetect()
            .StartWithClassicDesktopLifetime(args);
    }
}
