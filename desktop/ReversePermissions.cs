using System.Diagnostics;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

namespace StrongholdAssistant.Desktop;

internal readonly record struct ReversePermissions(bool? Assistant, bool? Worker, bool? Game,
    bool WorkerFound, bool GameFound)
{
    [DllImport("user32.dll")]
    private static extern uint GetWindowThreadProcessId(nint hwnd, out int pid);
    [DllImport("kernel32.dll")]
    private static extern SafeProcessHandle OpenProcess(uint access, bool inherit, int pid);
    [DllImport("advapi32.dll")]
    private static extern bool OpenProcessToken(SafeProcessHandle process, uint access, out SafeAccessTokenHandle token);
    [DllImport("advapi32.dll")]
    private static extern bool GetTokenInformation(SafeAccessTokenHandle token, int kind,
        out int elevated, int size, out int returned);

    private static bool? Elevated(int pid)
    {
        if (!OperatingSystem.IsWindows() || pid <= 0) return null;
        using var process = OpenProcess(0x1000, false, pid); // PROCESS_QUERY_LIMITED_INFORMATION
        if (process.IsInvalid || !OpenProcessToken(process, 8, out var token)) return null;
        using (token)
            return GetTokenInformation(token, 20, out int result, sizeof(int), out _) ? result != 0 : null;
    }

    internal static ReversePermissions Read(int? worker, nint hwnd)
    {
        int game = 0;
        if (hwnd != 0) GetWindowThreadProcessId(hwnd, out game);
        return new(Elevated(Environment.ProcessId), Elevated(worker ?? 0), Elevated(game),
            worker.HasValue, hwnd != 0);
    }

    internal bool Mismatch => Game == true && (WorkerFound ? Worker : Assistant) == false;
    internal bool CanRestart => Assistant == false && Game != false;
    private static string Label(bool? value) => value switch { true => "管理员", false => "普通", _ => "未知" };
    internal string Status =>
        $"助手 · {Label(Assistant)}　Maa · {(WorkerFound ? Label(Worker) : "未启动")}　游戏 · {(GameFound ? Label(Game) : "未定位")}" +
        (Mismatch ? "　游戏权限更高，可能阻止输入" : "");

    internal static ProcessStartInfo RestartInfo()
    {
        var path = Environment.ProcessPath ?? throw new InvalidOperationException("找不到助手启动路径");
        var start = new ProcessStartInfo(path)
        {
            UseShellExecute = true, Verb = "runas", WorkingDirectory = AppContext.BaseDirectory
        };
        if (Path.GetFileNameWithoutExtension(path).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
            start.ArgumentList.Add(typeof(App).Assembly.Location);
        start.ArgumentList.Add("--reverse-tools");
        return start;
    }
}
