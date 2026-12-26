namespace StrongholdAssistant.Desktop;

internal sealed record ReverseAfa(string Status, int[]? Keys = null, bool Valid = true)
{
    internal static ReverseAfa Read(bool enabled, string? binding)
    {
        if (!enabled) return new("拖动出售 / 销毁");
        var key = binding?.Trim() ?? "";
        return Parse(key) is { } keys ? new($"AFA · {key}", keys)
            : new("请输入有效的 AFA 出售 / 销毁按键，例如 X 或 F2", Valid: false);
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
