using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

namespace StrongholdAssistant.Desktop;

internal sealed record ReverseAfa(string Status, int[]? Keys = null)
{
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
    private static extern uint GetPrivateProfileString(string section, string name, string fallback,
        StringBuilder buffer, uint size, string path);

    internal static ReverseAfa Read(int mode)
    {
        if (mode == 2 || !OperatingSystem.IsWindows()) return new("拖动出售 / 销毁");
        if (mode == 1) return new("AFA · X（手动）", [88]);
        if (!Running()) return new("未检测到 AFA · 使用拖动");
        var path = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
            "ArknightsFrameAssistant", "PC", "Settings.ini");
        var value = new StringBuilder(128);
        GetPrivateProfileString("Hotkeys", "OneClickSell", "", value, 128, path);
        var key = value.ToString().Trim();
        return Parse(key) is { } keys ? new($"AFA · {key}", keys) : new("AFA 未配置或键位不支持 · 使用拖动");
    }

    private static bool Running()
    {
        foreach (var name in new[] { "AFA", "ArknightsFrameAssistant" })
        {
            var processes = Process.GetProcessesByName(name);
            foreach (var process in processes) process.Dispose();
            if (processes.Length > 0) return true;
        }
        return false;
    }

    internal static int[]? Parse(string binding)
    {
        string key = binding.Trim().TrimStart('~', '*', '$').ToUpperInvariant();
        List<int> keys = [];
        while (key.Length > 1 && key[0] is '^' or '!' or '+')
        {
            int modifier = key[0] switch { '^' => 17, '!' => 18, _ => 16 };
            if (keys.Contains(modifier)) return null;
            keys.Add(modifier);
            key = key[1..];
        }
        int vk = key switch
        {
            [var c] when char.IsAsciiLetterOrDigit(c) => c,
            ['F', .. var digits] when int.TryParse(digits, out int n) && n is >= 1 and <= 24 => 111 + n,
            ['N','U','M','P','A','D',var digit] when char.IsAsciiDigit(digit) => 96 + digit - '0',
            "SPACE" => 32, "TAB" => 9, "ENTER" => 13, "BACKSPACE" => 8, "DELETE" => 46,
            _ => 0
        };
        if (vk == 0 || keys.Contains(18) && vk == 115) return null;
        return [..keys, vk];
    }
}
