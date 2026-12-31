using System.Net.Http.Headers;
using System.Net.Http.Json;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal static class CoachDecision
{
    private static readonly HttpClient Client = new(new HttpClientHandler { AllowAutoRedirect = false })
        { Timeout = TimeSpan.FromSeconds(9), MaxResponseContentBufferSize = 65536 };

    internal static string Instruction(AdviceCard card) => card.Kind switch
    {
        "buy" when card.Names.Length > 0 =>
            (card.Action.StartsWith("奖励") ? "选择" : "购买") + card.Names[0],
        "buy" => card.Action.Replace("买装备 ", "购买装备"),
        "refresh" => card.Cost == 0 ? "免费刷新一次" : "刷新一次",
        "end" => "核对装备和站位",
        _ => card.Action
    };

    internal sealed record Opening(int Number, string[] Bans, string[] PreferredLost, int Excluded);

    internal static Opening[] RankOpening(LiveBans[] choices, HashSet<string> preferred) =>
        choices.Select((choice,i) =>
        {
            var lost = choice.Exclusions?.Values.SelectMany(names => names).Distinct().ToArray() ?? [];
            return new Opening(i+1,choice.Names,lost.Where(preferred.Contains).ToArray(),lost.Length);
        }).OrderBy(c => c.PreferredLost.Length).ThenBy(c => c.Excluded).ToArray();

    internal static Task<int> SelectOpeningAsync(Opening[] choices, string model, string key, CancellationToken token) =>
        ChooseAsync(new { phase="选择禁用组，尽量保留偏好干员和可用人数",
            options=choices.Select((c,i) => new { id=i,c.Bans,c.PreferredLost,c.Excluded }) },
            choices.Length,model,key,token,null);

    internal static int Parse(string content, int count)
    {
        using var json = JsonDocument.Parse(content);
        var root = json.RootElement;
        if (root.ValueKind != JsonValueKind.Object || root.EnumerateObject().Count() != 1 ||
            !root.TryGetProperty("choice",out var choice) || choice.ValueKind != JsonValueKind.Number ||
            !choice.TryGetInt32(out var i) || i < 0 || i >= count)
            throw new InvalidDataException();
        return i;
    }

    internal static Task<int> SelectAsync(CurrentRoster live, AdviceReport report,
        string model, string key, CancellationToken token, HttpClient? transport = null)
    {
        var scene = new {
            live.Round, live.Shop!.Gold, live.Shop.Level, live.Loose,
            units = live.Units.Select(u => new { u.Name,u.Elite,u.Equipment,u.Row,u.Col }),
            target = report.Plan?.Target,
            options = report.Cards.Select((c,i) => new { id=i, action=Instruction(c), c.Cost,c.Left,c.Intents,c.Weight })
        };
        return ChooseAsync(scene,report.Cards.Length,model,key,token,transport);
    }

    private static async Task<int> ChooseAsync(object scene,int count,string model,string key,
        CancellationToken token,HttpClient? transport)
    {
        using var req = new HttpRequestMessage(HttpMethod.Post,"https://api.deepseek.com/chat/completions");
        req.Headers.Authorization = new AuthenticationHeaderValue("Bearer",key);
        req.Content = JsonContent.Create(new {
            model, stream=false, thinking=new { type="disabled" }, response_format=new { type="json_object" },
            messages=new[] {
                new { role="system", content="你是卫戍协议单人教练。仅从 options 中选择当前一步，兼顾精锐、目标阵容和余钱，优先参考本地模型权重。只输出 JSON，例如 {\"choice\":0}，值为候选 id。" },
                new { role="user", content=JsonSerializer.Serialize(scene) }
            }
        });
        using var response = await (transport ?? Client).SendAsync(req,token);
        response.EnsureSuccessStatusCode();
        using var result = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(token));
        return Parse(result.RootElement.GetProperty("choices")[0].GetProperty("message")
            .GetProperty("content").GetString() ?? "",count);
    }
}
