using System.ComponentModel;
using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed record RecommendationCard(string Id, string Title, string Source, string SourceKind,
    string Url, string Author, string Updated, string Season, string Difficulty, int Likes,
    int Comments, string[] Bonds, string[] RequiredBonds, string[] Operators,
    string Summary, string Tempo, string Equipment,
    RecommendationStageData[] Stages, string[] PrepZone, string ClusterLabel = "") : INotifyPropertyChanged
{
    private RecommendationStageView[]? _activeStages;
    private string _openError = "";
    public bool HasClusterLabel => !string.IsNullOrWhiteSpace(ClusterLabel);
    public string OpenError
    {
        get => _openError;
        set { _openError = value; PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(OpenError))); PropertyChanged?.Invoke(this, new(nameof(HasError))); }
    }
    private RecommendationStageView[] _displayStages = [];
    public RecommendationStageView[] DisplayStages
    {
        get => _displayStages;
        set
        {
            _displayStages = value;
            PropertyChanged?.Invoke(this, new(nameof(Preview)));
        }
    }
    public RecommendationUnitView[] Preview => DisplayStages.LastOrDefault(s => s.Units.Length > 0)?.Units ?? [];
    public bool Expanded => ActiveStages != null;
    public string Credit => string.Join(" · ", new[] { SourceKind == "online" ? "PRTS" : "本地", Author,
        Difficulty }.Where(s => !string.IsNullOrWhiteSpace(s)));
    public string StageCount => Stages.Length == 0 ? "成型阵容" : $"{Stages.Length} 阶段";
    public string Popularity => SourceKind == "online" ? $"{Likes} 赞 · {Comments} 评" : $"{Likes} 条评分";
    public string Cluster => ClusterLabel.Split(" · ")[0];
    public string[] Highlights => RequiredBonds.Concat(Bonds).Distinct().Take(3).ToArray();
    public bool HasSummary => !string.IsNullOrWhiteSpace(Summary);
    public bool HasError => !string.IsNullOrWhiteSpace(OpenError);
    public RecommendationStageView[]? ActiveStages
    {
        get => _activeStages;
        set
        {
            _activeStages = value;
            PropertyChanged?.Invoke(this, new(nameof(Expanded)));
            PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(ActiveStages)));
            PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(StageButtonLabel)));
        }
    }
    public string StageButtonLabel => ActiveStages == null ? "展开  ﹀" : "收起  ︿";
    public event PropertyChangedEventHandler? PropertyChanged;
    public string Metadata => $"{Author} · {Difficulty} · 赞 {Likes} · 评论 {Comments} · {Updated[..Math.Min(10, Updated.Length)]}";
    public string BondsLabel => Bonds.Length == 0 ? "盟约：未标注" : "盟约：" + string.Join("、", Bonds);
    public string OperatorsLabel => Operators.Length == 0 ? "干员：未标注" : "干员：" + string.Join("、", Operators);
    public bool HasDetails => !string.IsNullOrWhiteSpace(Tempo) || !string.IsNullOrWhiteSpace(Equipment);
    public bool HasSourceUrl => Uri.TryCreate(Url, UriKind.Absolute, out var uri) &&
        (uri.Scheme == Uri.UriSchemeHttps || uri.Scheme == Uri.UriSchemeHttp);
}

internal sealed record RecommendationResponse(RecommendationCard[] Items, string OnlineError, int OnlineCount,
    string SyncedAt = "", bool NeedsSync = false);

public sealed partial class RecommendationTemplate : UserControl, System.ComponentModel.INotifyPropertyChanged
{
    private RecommendationCard[] _all = [];
    private RecommendationCard[] _visible = [];
    private string[] _banned = [];
    private RecommendationContext _context = new([], "", [], "");
    private RecommendationContext? _pendingContext;
    private Dictionary<string, OperatorCard> _operatorsByName = new(StringComparer.Ordinal);
    private Dictionary<string, EquipmentCard> _gear = new();
    private bool _loaded;
    private DateTime _loadedDay;
    private DateTime _cacheWrite;
    private static DateTime CacheWrite => File.GetLastWriteTimeUtc(Path.Combine(GameBridge.ConfigDirectory, "plaza-cache.json"));
    private bool _busy;
    private string _status = "切换到此页后读取阵容";

    private RecommendationCard[] sessionCards = [];
    internal void SetSessionCards(RecommendationCard[] cards, bool open = false)
    {
        sessionCards = cards;
        if (open)
        {
            SearchBox.Text = "";
            BondFilter.SelectedIndex = 0;
            SourceFilter.SelectedItem = "本局推荐";
        }
        Filter();
    }

    public RecommendationTemplate()
    {
        InitializeComponent();
        DataContext = this;
        SourceFilter.ItemsSource = new[] { "全部来源", "在线阵容", "本地阵容", "本局推荐" };
        SourceFilter.SelectedIndex = 0;
        BondFilter.ItemsSource = new[] { "全部盟约" };
        BondFilter.SelectedIndex = 0;
        SortFilter.ItemsSource = new[] { "综合排序", "点赞最多", "评论最多", "最近更新" };
        SortFilter.SelectedIndex = 0;
    }

    internal void AttachCatalog(GameCatalog catalog, SimulatorViewModel simulator)
    {
        _gear = simulator.Equipment.DistinctBy(item => item.Name).ToDictionary(item => item.Name);
        _operatorsByName = catalog.Operators
            .Select(data => (data.Name, Card: simulator.FindOperator(data.Id)))
            .Where(item => item.Card != null)
            .GroupBy(item => item.Name, StringComparer.Ordinal)
            .ToDictionary(group => group.Key, group => group.First().Card!, StringComparer.Ordinal);
        foreach (var card in _all)
        {
            var expanded = card.ActiveStages != null;
            card.DisplayStages = BuildStages(card);
            if (expanded)
                card.ActiveStages = card.DisplayStages;
        }
    }

    internal RecommendationCard[] PrepareCards(RecommendationCard[] cards)
    {
        foreach (var card in cards)
            card.DisplayStages = BuildStages(card);
        return cards;
    }

    private RecommendationUnitView Unit(RecommendationUnitData data) =>
        new(data, _operatorsByName.GetValueOrDefault(data.Name))
        {
            Gear = (data.Equipment ?? []).Select(name => _gear.GetValueOrDefault(name))
                .OfType<EquipmentCard>().Where(item => item.Icon != null).Take(2).ToArray()
        };

    private RecommendationStageView[] BuildStages(RecommendationCard card)
    {
        if (card.Stages is not { Length: > 0 })
        {
            var units = card.Operators.Select(name => Unit(new RecommendationUnitData(
                name, _operatorsByName.GetValueOrDefault(name)?.Tier ?? 0, 0, 0, false, [], ""))).ToArray();
            return units.Length == 0 ? [] :
                [new RecommendationStageView("推荐干员清单", "未提供分阶段站位", "", "", units, [])];
        }
        return card.Stages.Select(stage =>
        {
            var onStage = stage.Units.Select(unit => unit.Name).ToHashSet(StringComparer.Ordinal);
            var bench = card.PrepZone.Where(name => !onStage.Contains(name)).Distinct(StringComparer.Ordinal)
                .Select(name => Unit(new RecommendationUnitData(
                    name, _operatorsByName.GetValueOrDefault(name)?.Tier ?? 0, 0, 0, false, [], ""))).ToArray();
            var round = stage.StartRound > 0 && stage.EndRound >= stage.StartRound
                ? $"{stage.StartRound}–{stage.EndRound} 回合" : "阶段参考";
            if (stage.Level > 0)
                round += $" · 建议 {stage.Level} 本";
            return new RecommendationStageView(stage.Name, round, stage.Note, stage.GearNote,
                stage.Units.Select(Unit).ToArray(), bench);
        }).ToArray();
    }

    public new event System.ComponentModel.PropertyChangedEventHandler? PropertyChanged;
    public RecommendationCard[] VisibleCards
    {
        get => _visible;
        private set
        {
            _visible = value;
            Changed(nameof(VisibleCards), nameof(IsEmpty), nameof(EmptyMessage));
        }
    }
    public string Status
    {
        get => _status;
        private set { _status = value; Changed(nameof(Status)); }
    }
    public string OpeningSummary { get; private set; } = "本局未选择禁用盟约";

    private void SetOpeningContext(RecommendationContext context)
    {
        _context = context;
        var details = new List<string>
        {
            context.BannedBonds.Length > 0
                ? "禁用盟约：" + string.Join("、", context.BannedBonds)
                : "未选择禁用盟约"
        };
        if (!string.IsNullOrWhiteSpace(context.Boss))
            details.Add("Boss：" + context.Boss);
        if (context.Training.Length > 0)
            details.Add("特训：" + string.Join("、", context.Training));
        if (!string.IsNullOrWhiteSpace(context.Map))
            details.Add("地图：" + context.Map);
        OpeningSummary = "本局条件 · " + string.Join(" · ", details);
        Changed(nameof(OpeningSummary));
    }
    public bool IsEmpty => !_busy && VisibleCards.Length == 0;
    public bool CanRefresh => !_busy;
    private async void RefreshPrts(object? sender, RoutedEventArgs e) => await LoadAsync(_context, true);
    public string EmptyMessage => _loaded ? "当前筛选条件下无阵容" : "当前无阵容";

    internal async Task LoadAsync(RecommendationContext context, bool force = false)
    {
        SetOpeningContext(context);
        var banned = context.BannedBonds.Order(StringComparer.Ordinal).ToArray();
        if (_busy)
        {
            _pendingContext = banned.SequenceEqual(_banned) ? null : context;
            return;
        }
        if (!force && _loaded && _loadedDay == DateTime.Today && CacheWrite == _cacheWrite && banned.SequenceEqual(_banned))
            return;
        var showCache = !_loaded || !banned.SequenceEqual(_banned) || CacheWrite != _cacheWrite;
        _banned = banned;
        _busy = true;
        Changed(nameof(IsEmpty), nameof(CanRefresh));
        void Show(RecommendationResponse response)
        {
            _all = PrepareCards(response.Items ?? []);
            _loaded = true;
            _loadedDay = response.NeedsSync ? default : DateTime.Today;
            _cacheWrite = CacheWrite;
            var currentBond = BondFilter.SelectedItem as string ?? "全部盟约";
            BondFilter.ItemsSource = new[] { "全部盟约" }.Concat(_all.SelectMany(card => card.Bonds)
                .Where(bond => !string.IsNullOrWhiteSpace(bond)).Distinct().Order(StringComparer.CurrentCulture)).ToArray();
            BondFilter.SelectedItem = ((string[])BondFilter.ItemsSource).Contains(currentBond) ? currentBond : "全部盟约";
            Filter();
            Status = $"PRTS {response.OnlineCount} 套 · 本地 {_all.Length - response.OnlineCount} 套" +
                (string.IsNullOrEmpty(response.SyncedAt) ? "" : $" · 同步于 {response.SyncedAt}") +
                (string.IsNullOrEmpty(response.OnlineError) ? "" : $" · {response.OnlineError}");
        }
        try
        {
            if (showCache)
            {
                Status = "正在读取本地阵容和缓存…";
                var cached = await GameBridge.RunAsync<RecommendationResponse>(
                    new { action = "recommendations", banned, cacheOnly = true }, seconds: 40);
                Show(cached);
                if (!force && !cached.NeedsSync) return;
            }
            Status = "正在同步 PRTS，已有阵容可继续查看…";
            Show(await GameBridge.RunAsync<RecommendationResponse>(
                new { action = "recommendations", banned, refreshPrts = force }, seconds: 40));
        }
        catch (Exception error)
        {
            Status = $"推荐数据加载失败：{error.Message}";
        }
        finally
        {
            _busy = false;
            Changed(nameof(IsEmpty), nameof(CanRefresh));
            if (_pendingContext is { } pending)
            {
                _pendingContext = null;
                _ = LoadAsync(pending);
            }
        }
    }

    private void FilterChanged(object? sender, Avalonia.Controls.TextChangedEventArgs e) => Filter();
    private void SelectionChanged(object? sender, Avalonia.Controls.SelectionChangedEventArgs e) => Filter();

    private void Filter()
    {
        if (SearchBox == null || SourceFilter == null || BondFilter == null || SortFilter == null)
            return;
        var search = SearchBox.Text?.Trim() ?? "";
        var source = SourceFilter.SelectedItem as string;
        var bond = BondFilter.SelectedItem as string;
        var cards = (source == "本局推荐" ? sessionCards : _all).Where(card =>
            (source is not "在线阵容" || card.SourceKind == "online") &&
            (source is not "本地阵容" || card.SourceKind == "local") &&
            (bond is null or "全部盟约" || card.Bonds.Contains(bond)) &&
            (search.Length == 0 || new[] { card.Title, card.Author, card.Summary }
                .Concat(card.Bonds).Concat(card.Operators)
                .Concat(card.Stages.SelectMany(stage => new[] { stage.Name, stage.Note }
                    .Concat(stage.Units.Select(unit => unit.Name))))
                .Any(text => text.Contains(search, StringComparison.CurrentCultureIgnoreCase))));
        VisibleCards = (SortFilter.SelectedItem as string) switch
        {
            "点赞最多" => cards.OrderByDescending(card => card.Likes).ThenByDescending(card => card.Updated).ToArray(),
            "评论最多" => cards.OrderByDescending(card => card.Comments).ThenByDescending(card => card.Updated).ToArray(),
            "最近更新" => cards.OrderByDescending(card => card.Updated).ToArray(),
            _ => cards.OrderByDescending(card => card.RequiredBonds.Length)
                .ThenByDescending(card => card.Likes).ThenByDescending(card => card.Updated).ToArray(),
        };
    }

    private void Changed(params string[] names)
    {
        foreach (var name in names)
            PropertyChanged?.Invoke(this, new System.ComponentModel.PropertyChangedEventArgs(name));
    }
}
