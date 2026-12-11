using System.ComponentModel;
using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed class PreferenceChoice : ObservableState
{
    private bool _checked;
    public PreferenceChoice(OperatorCard op)
    {
        Operator = op;
        _checked = op.Preferred;
    }
    public OperatorCard Operator { get; }
    public bool Checked { get => _checked; set => Set(ref _checked, value); }
}

public sealed partial class PreferenceDialog : Window, INotifyPropertyChanged
{
    private readonly PreferenceChoice[] _choices;
    private readonly Func<string[], Task> _save;
    private PreferenceChoice[] _visible = [];
    private bool _busy;
    private string _status = "";

    public PreferenceDialog() : this([], _ => Task.CompletedTask) { }

    public PreferenceDialog(IEnumerable<OperatorCard> operators, Func<string[], Task> save)
    {
        _choices = operators.OrderBy(op => op.Tier).ThenBy(op => op.Name, StringComparer.CurrentCulture)
            .Select(op => new PreferenceChoice(op)).ToArray();
        _save = save;
        InitializeComponent();
        DataContext = this;
        foreach (var choice in _choices)
            choice.PropertyChanged += (_, e) =>
            {
                if (e.PropertyName == nameof(PreferenceChoice.Checked))
                    Filter();
            };
        Filter();
    }

    public new event PropertyChangedEventHandler? PropertyChanged;
    private bool _onlyPreferred;
    public bool OnlyPreferred
    {
        get => _onlyPreferred;
        set { if (_onlyPreferred != value) { _onlyPreferred = value; Changed(nameof(OnlyPreferred)); Filter(); } }
    }
    public PreferenceChoice[] Visible
    {
        get => _visible;
        private set { _visible = value; Changed(nameof(Visible)); }
    }
    public string Summary => $"本赛季已选 {_choices.Count(choice => choice.Checked)} 名";
    public string Status
    {
        get => _status;
        private set { _status = value; Changed(nameof(Status)); }
    }
    public bool Busy
    {
        get => _busy;
        private set { _busy = value; Changed(nameof(Busy)); }
    }

    private void Filter()
    {
        var query = SearchBox?.Text?.Trim() ?? "";
        Visible = _choices.Where(choice =>
            (!OnlyPreferred || choice.Checked) &&
            (query.Length == 0 || choice.Operator.Name.Contains(query, StringComparison.CurrentCultureIgnoreCase)
                || choice.Operator.BondLabel.Contains(query, StringComparison.CurrentCultureIgnoreCase))).ToArray();
        Changed(nameof(Summary));
    }

    private void SearchChanged(object? sender, TextChangedEventArgs e) => Filter();
    private void FilterChanged(object? sender, RoutedEventArgs e) => Filter();

    private async void Save(object? sender, RoutedEventArgs e)
    {
        if (Busy)
            return;
        Busy = true;
        try
        {
            await _save(_choices.Where(choice => choice.Checked).Select(choice => choice.Operator.Id).ToArray());
            Close(true);
        }
        catch (Exception error) { Status = $"保存偏好失败：{error.Message}"; }
        finally { Busy = false; }
    }

    private void Cancel(object? sender, RoutedEventArgs e) => Close(false);

    private void Changed(string name) => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(name));
}
