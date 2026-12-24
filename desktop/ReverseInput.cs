using System.Runtime.InteropServices;

namespace StrongholdAssistant.Desktop;

internal sealed record ReverseGesture(int Width, int Height, double Scale, int[] Start, int[]? End);

// All coordinates from the worker are physical client pixels, excluding window chrome.
internal static class ReverseInput
{
    [StructLayout(LayoutKind.Sequential)]
    private struct Point { public int X, Y; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Rect { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)]
    private struct Input
    {
        public uint Type;
        public MouseInput Mouse;
    }
    // The native INPUT union starts at an 8-byte boundary on x64.
    [StructLayout(LayoutKind.Sequential)]
    private struct MouseInput
    {
        public int X, Y;
        public uint Data, Flags, Time;
        public nuint Extra;
    }

    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    private static extern nint FindWindowEx(nint parent, nint after, string cls, string name);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(nint hwnd);
    [DllImport("user32.dll")] private static extern nint GetForegroundWindow();
    [DllImport("user32.dll")] private static extern bool IsIconic(nint hwnd);
    [DllImport("user32.dll")] private static extern bool GetClientRect(nint hwnd, out Rect rect);
    [DllImport("user32.dll")] private static extern bool ClientToScreen(nint hwnd, ref Point p);
    [DllImport("user32.dll")] private static extern nint WindowFromPoint(Point point);
    [DllImport("user32.dll")] private static extern nint GetAncestor(nint hwnd, uint flags);
    [DllImport("user32.dll")] private static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] private static extern bool GetCursorPos(out Point p);
    [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
    [DllImport("user32.dll")] private static extern uint SendInput(uint count, ref Input input, int size);

    internal static bool EscapeHeld => GetAsyncKeyState(27) < 0;
    internal static int InputSize => Marshal.SizeOf<Input>();

    private static void Button(uint flags)
    {
        var input = new Input { Mouse = new MouseInput { Flags = flags } };
        if (SendInput(1, ref input, InputSize) != 1)
            throw new InvalidOperationException("系统拒绝鼠标输入，请检查助手和游戏的运行权限是否一致");
    }

    internal static async Task<nint> FocusAsync()
    {
        if (!OperatingSystem.IsWindows()) throw new InvalidOperationException("仅支持 Windows PC");
        var windows = new HashSet<nint>();
        foreach (var title in new[] { "明日方舟", "明日方舟 PC", "Arknights", "アークナイツ", "명일방주" })
        {
            nint hwnd = 0;
            while ((hwnd = FindWindowEx(0, hwnd, "UnityWndClass", title)) != 0)
                windows.Add(hwnd);
        }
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

    internal static void Execute(nint game, ReverseGesture gesture, Func<bool> active)
    {
        Point origin = default;
        if (!ClientToScreen(game, ref origin)) throw new InvalidOperationException("无法获取游戏客户区");
        void Check()
        {
            Point current = default;
            if (!active() || EscapeHeld || GetForegroundWindow() != game ||
                !GetClientRect(game, out var r) || r.Right != gesture.Width || r.Bottom != gesture.Height ||
                !ClientToScreen(game, ref current) || current.X != origin.X || current.Y != origin.Y)
                throw new InvalidOperationException("已中止，窗口、对局或目标已变化，或按下了 Esc");
        }
        void Move(int x, int y)
        {
            Check();
            if ((uint)x >= gesture.Width || (uint)y >= gesture.Height ||
                !SetCursorPos(origin.X+x, origin.Y+y) || !GetCursorPos(out var p) ||
                Math.Abs(p.X-origin.X-x) > 2 || Math.Abs(p.Y-origin.Y-y) > 2)
                throw new InvalidOperationException("鼠标未到达游戏内目标位置");
        }
        var x = gesture.Start[0];
        var y = gesture.Start[1];
        Move(x, y);
        Thread.Sleep(70);
        Check();
        if (GetAsyncKeyState(1) < 0 || !GetCursorPos(out var cursor) || GetAncestor(WindowFromPoint(cursor), 2) != game ||
            Math.Abs(cursor.X-origin.X-x)>3 || Math.Abs(cursor.Y-origin.Y-y)>3)
            throw new InvalidOperationException("鼠标正在使用或目标被遮挡，已取消");
        Button(2);
        try
        {
            Thread.Sleep(100);
            if (gesture.End is [int ex, int ey])
            {
                for (int i=1; i<=24; i++)
                {
                    Move(x+(ex-x)*i/24, y+(ey-y)*i/24);
                    Thread.Sleep(15);
                }
                Thread.Sleep(90);
            }
            Check();
        }
        finally { Button(4); }
    }
}
