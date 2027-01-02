using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Layout;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

public sealed partial class SceneView
{
    internal Control RosterBoard(ReviewedUnit[] units, (int Row,int Col)? highlight = null, ShellCell[]? threats = null, Action<int,int>? select=null)
    {
        var terrain = _simulator?.SessionMap;
        var board = new UniformGrid { Rows = 4, Columns = 9, Width = 648, Height = 288, Name = "RosterBoard" };
        var bench = new UniformGrid { Rows = 1, Columns = 10, Width = 648, Height = 68, Name = "RosterBench" };
        for (int row = 0; row < 4; row++)
            for (int col = 0; col < 9; col++) board.Children.Add(Cell(row,col));
        for (int col = 0; col < 10; col++) bench.Children.Add(Cell(-1,col));
        return new Viewbox
        {
            MaxHeight = 314, Stretch = Stretch.Uniform, StretchDirection = StretchDirection.DownOnly,
            HorizontalAlignment = HorizontalAlignment.Left, VerticalAlignment = VerticalAlignment.Top,
            Child = new StackPanel { Spacing = 6, Children = {
                board, new TextBlock { Text = $"备战区   {units.Count(u => u.Row < 0)} / 10", FontWeight = FontWeight.SemiBold }, bench
            } }
        };

        Control Cell(int row, int col)
        {
            var stack = new Grid();
            var tile = new Border { Margin = new Thickness(2), CornerRadius = new CornerRadius(6),
                BorderThickness = new Thickness(1), Child = stack, ClipToBounds = true };
            void MarkThreat()
            {
                if(row<0 || terrain?.Tiles.ElementAtOrDefault(row*terrain.Columns+col) is not {} t ||
                    threats?.FirstOrDefault(s=>s.Row==t.Row && s.Col==t.Col) is not {} shell) return;
                stack.Children.Add(new Border { Background=Brush.Parse("#DAAE2614"),
                    HorizontalAlignment=HorizontalAlignment.Center,VerticalAlignment=VerticalAlignment.Top,
                    Child=new TextBlock {Text="炮",Foreground=Brushes.White,FontSize=12} });
                ToolTip.SetTip(tile,$"盐坨子炮 · 单发物理 {shell.Attack}");
            }
            var matches = units.Where(u => u.Row == row && u.Col == col).ToArray();
            if (row >= 0 && terrain?.Tiles.ElementAtOrDefault(row * terrain.Columns + col) is { } ground)
            {
                tile.Background = Brush.Parse(ground.Color);
                ToolTip.SetTip(tile, ground.Name);
                if (matches.Length == 0 && ground.Marker.Length != 0)
                    stack.Children.Add(new TextBlock { Text = ground.Marker, HorizontalAlignment = HorizontalAlignment.Center,
                        VerticalAlignment = VerticalAlignment.Center });
            }
            else if (row < 0 || col is not (0 or 8))
                tile.Bind(Border.BackgroundProperty, tile.GetResourceObservable("AssistantTile"));
            if (matches.Length == 0)
                tile.Bind(Border.BorderBrushProperty, tile.GetResourceObservable("AssistantBorder"));
            if (matches.Length == 0)
            {
                if (terrain == null && row >= 0 && col is 0 or 8)
                    tile.Background = Brush.Parse(col == 0 ? "#213574EC" : "#21DA5353");
                else if (row < 0)
                    stack.Children.Add(new TextBlock { Text = (col+1).ToString(), Opacity = .45,
                        VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Center });
                MarkThreat();
                return tile;
            }
            var unit = matches[0];
            if(select!=null) tile.PointerPressed+=(_,_)=>select(row,col);
            var op = _simulator!.Catalog!.Operators.FirstOrDefault(o => o.Name == unit.Name);
            var portrait = op == null ? null : _simulator.FindOperator(op.Id)?.Portrait;
            bool conflict = matches.Length > 1;
            tile.BorderBrush = Brush.Parse(conflict ? "#EB5252" : unit.Elite switch
                { true => "#DE9820", false => "#5486D9", _ => "#7790B0" });
            tile.BorderThickness = new Thickness(2);
            if (highlight == (row,col))
            {
                tile.BorderBrush = Brush.Parse("#13B99A");
                tile.BorderThickness = new Thickness(4);
            }
            if (!conflict && portrait != null)
                stack.Children.Add(new Image { Source = portrait, Stretch = Stretch.Uniform, Margin = new Thickness(0,0,0,13) });
            else stack.Children.Add(new TextBlock { Text = conflict ? "!" : "?", FontSize = 24, FontWeight = FontWeight.Bold,
                VerticalAlignment = VerticalAlignment.Center, HorizontalAlignment = HorizontalAlignment.Center, Margin = new Thickness(0,0,0,13) });
            void Label(string text, HorizontalAlignment alignment, VerticalAlignment vertical, string color)
            {
                stack.Children.Add(new Border { Background = Brush.Parse(color), HorizontalAlignment = alignment,
                    VerticalAlignment = vertical, Padding = new Thickness(3,0), CornerRadius = new CornerRadius(3),
                    Child = new TextBlock { Text = text, Foreground = Brushes.White, FontSize = 12,
                        TextAlignment = TextAlignment.Center, TextTrimming = TextTrimming.CharacterEllipsis, FontWeight = FontWeight.SemiBold } });
            }
            Label(conflict ? "重复" : unit.Name, HorizontalAlignment.Stretch, VerticalAlignment.Bottom, "#DF203451");
            if (unit.Elite == true) Label("精", HorizontalAlignment.Left, VerticalAlignment.Top, "#B26908");
            if (row >= 0) Label(unit.Direction switch { "up"=>"↑", "right"=>"→", "down"=>"↓", "left"=>"←", _=>"?" },
                HorizontalAlignment.Right, VerticalAlignment.Top, "#244FA8");
            ToolTip.SetTip(tile, string.Join(" · ", new[] { Location(row,col), unit.Name,
                unit.Elite switch { true => "精锐", false => "普通", _ => "待确认" } }.Concat(unit.Equipment ?? [])));
            MarkThreat();
            return tile;
        }
    }
}
