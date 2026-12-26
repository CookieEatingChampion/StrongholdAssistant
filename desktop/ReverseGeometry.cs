namespace StrongholdAssistant.Desktop;

// Logical indices are from the listener. All constants are measured in a 720-high client.
internal sealed record ReverseGeometry(double Scale, int ShiftX, int ShiftY, bool RightFirst,
    int GearLayout, double FieldOffset, double BenchOffset)
{
    private static readonly double[] Pitch = [65.5, 68, 70, 73.5], Top = [103, 156, 212, 273];
    private static readonly double[] ZoomPitch = [78, 82, 86, 90], ZoomTop = [148, 210, 279, 353];

    private int BenchColumn(int slot) => RightFirst ? 9 - slot : slot;
    private int GearColumn(int slot) => GearLayout switch
    {
        0 => 8 - slot, 1 => 4 + slot, 2 => 9 - slot, 3 => slot,
        _ => throw new InvalidOperationException("未知装备排列")
    };

    internal string Preview(CurrentRoster roster)
    {
        var bench = Enumerable.Repeat("·", 10).ToArray();
        var gear = Enumerable.Repeat("·", 5).ToArray();
        foreach (var u in roster.Units.Where(u => u.Row < 0 && u.Col is >= 0 and < 10))
            bench[BenchColumn(u.Col)] = u.Name;
        var outside = new List<string>();
        foreach (var item in roster.LoosePositions ?? [])
        {
            int col = GearColumn(item.Col) - 4;
            if (col is >= 0 and < 5) gear[col] = item.Name;
            else outside.Add($"{item.Name}（槽 {item.Col}）");
        }
        return $"从左到右　备战区　{string.Join(" ｜ ", bench)}\n　　　　　装备区　{string.Join(" ｜ ", gear)}" +
            (outside.Count > 0 ? $"\n当前排列未覆盖　{string.Join("、", outside)}" : "");
    }

    internal ReverseGesture Locate(int width, int height, CurrentRoster roster, string op, int slot, ReverseMove? move)
    {
        if (height < 450 || width < height * 1.5) throw new InvalidOperationException("请使用横屏 PC 游戏窗口");
        double k = height / 720d;
        int[] Grid(double x, double y) => [(int)Math.Round(width / 2d + x * k), (int)Math.Round(y * k)];
        int[] Shop(double x, double y) => [(int)Math.Round(width - x * Scale * k + ShiftX * k),
            (int)Math.Round(height - y * Scale * k + ShiftY * k)];
        int[] Field(int row, int col, bool zoom)
        {
            if (row is < 0 or > 3 || col is < 1 or > 7)
                throw new InvalidOperationException("场上坐标超出范围");
            return zoom ? Grid((col - FieldOffset) * ZoomPitch[row], ZoomTop[row] + 62)
                : Grid((col - FieldOffset) * Pitch[row], Top[row] + 53);
        }
        int? bench = null;
        int[] Unit(bool zoom)
        {
            var id = move?.Target ?? move?.Sale;
            var target = roster.Units.Where(u => u.Col == slot &&
                    (id.HasValue ? u.Instance == id && u.Name == move!.Name : ReverseSteps.Eligible(op, u)))
                .OrderBy(u => u.Row >= 0).ThenBy(u => u.Equipment.Length).FirstOrDefault()
                ?? throw new InvalidOperationException("目标干员已离位");
            if (target.Row >= 0) return Field(target.Row, slot, zoom);
            if (slot is < 0 or > 9) throw new InvalidOperationException("备战区坐标超出范围");
            bench = BenchColumn(slot);
            double offset = bench.Value - BenchOffset;
            return zoom ? Grid(offset * 99, 608) : Grid(3.333 + offset * (726d / 9), 461);
        }
        int[] Gear()
        {
            string name = op == "equip" ? ReverseSteps.Coin : op == "discard" ? move!.Name : move!.Gear;
            var id = move?.Discard ?? move?.Item;
            var cells = roster.LoosePositions ?? [];
            foreach (var item in cells)
            {
                if (item.Name != name || id.HasValue && item.Instance != id) continue;
                int col = GearColumn(item.Col);
                if (col is < 4 or > 8 || cells.Count(c => c.Col == item.Col) != 1) continue;
                return Grid((col - 5) * 77.5, 401);
            }
            throw new InvalidOperationException(cells.Any(i => i.Name == name)
                ? $"{name}槽位与装备排列不符，请检查坐标设置"
                : op == "equip" ? "盟约之币尚未同步槽位" : $"未定位待分配装备 · {name}");
        }

        int[] start;
        int[]? end = null;
        switch (op)
        {
            case "refresh": start = Shop(82, 260); break;
            case "buy" when slot is >= 1 and <= 6:
            case "reward" when slot is >= 1 and <= 3:
                start = Shop(266 + (slot - 1) * 162, 116); break;
            case "sell": start = Unit(false); end = Shop(92, 111); break;
            case "discard": start = Gear(); end = Shop(92, 111); break;
            case "equip":
            case "give": start = Gear(); end = Unit(true); break;
            case "deploy": start = Unit(false); end = Field(move!.Row, move.Col, true); break;
            default: throw new InvalidOperationException("无效的网络操作或槽位");
        }
        return new(width, height, Scale, start, end, 0, bench);
    }
}
