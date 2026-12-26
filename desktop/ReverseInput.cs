using System.Runtime.InteropServices;

namespace StrongholdAssistant.Desktop;

internal sealed record ReverseGesture(int Width, int Height, double Scale, int[] Start, int[]? End, int Ticket, int? BenchColumn = null);

// All coordinates from the worker are physical client pixels, excluding window chrome.
internal static class ReverseInput
{
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern nint FindWindowEx(nint parent, nint after, string cls, string name);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(nint hwnd);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool IsIconic(nint hwnd);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [DllImport("user32.dll")] private static extern bool GetClientRect(nint hwnd, out Rect rect);
    internal static ReverseGesture Calculate(nint hwnd, ReverseGeometry geometry, CurrentRoster roster,
        string op, int slot, ReverseMove? move)
    {
        if (!GetClientRect(hwnd, out var rect)) throw new InvalidOperationException("无法获取游戏客户区");
        return geometry.Locate(rect.Right, rect.Bottom, roster, op, slot, move);
    }

    internal static bool Foreground(nint game) => GetForegroundWindow() == game;
    internal static bool EscapeHeld => GetAsyncKeyState(27) < 0;

    internal static HashSet<nint> GameWindows()
    {
        if (!OperatingSystem.IsWindows()) return [];
        var windows = new HashSet<nint>();
        foreach (var title in new[] { "明日方舟", "明日方舟 PC", "Arknights", "アークナイツ", "명일방주" })
        {
            nint hwnd = 0;
            while ((hwnd = FindWindowEx(0, hwnd, "UnityWndClass", title)) != 0)
                windows.Add(hwnd);
        }
        return windows;
    }

    internal static async Task<nint> FocusAsync()
    {
        var windows = GameWindows();
        if (windows.Count != 1) throw new InvalidOperationException(windows.Count == 0
            ? "未找到明日方舟 PC 窗口" : "检测到多个游戏窗口，无法确定操作目标");
        var game = windows.Single();
        if (IsIconic(game)) throw new InvalidOperationException("请先还原游戏窗口");
        SetForegroundWindow(game);
        for (int i = 0; i < 30 && GetForegroundWindow() != game; i++)
            await Task.Delay(100);
        if (GetForegroundWindow() != game) throw new InvalidOperationException("未能切换前台，请在点击后 3 秒内切换至游戏");
        await Task.Delay(180);
        return game;
    }
}
