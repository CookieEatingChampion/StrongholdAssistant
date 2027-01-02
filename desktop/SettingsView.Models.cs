using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

public sealed partial class SettingsView
{
    private readonly AlphaPackages packages=new(Path.Combine(GameBridge.ConfigDirectory,"alpha-models"));
    private string? custom;
    private bool updating;
    private readonly DispatcherTimer modelTimer=new(){Interval=TimeSpan.FromHours(1)};

    private void InitModels()
    {
        try { packages.Load(); AlphaMessage.Text=packages.Notice; }
        catch(Exception ex){AlphaMessage.Text="使用内置模型 · "+ex.Message;}
        AlphaCheck.IsChecked=packages.State.Check;
        AlphaInstall.IsChecked=packages.State.Install;
        AlphaCheck.IsCheckedChanged+=ModelPreferencesChanged;
        AlphaInstall.IsCheckedChanged+=ModelPreferencesChanged;
    }

    private void StartModels()
    {
        if(!File.Exists(Path.Combine(AppContext.BaseDirectory,"backend","StrongholdWorker.exe"))) return;
        modelTimer.Tick+=async (_,_)=>await UpdateAlpha(automatic:true);
        modelTimer.Start();
        _=UpdateAlpha(automatic:true);
    }

    private void ModelPreferencesChanged(object? sender,RoutedEventArgs e)
    {
        try { packages.Save(packages.State with {Check=AlphaCheck.IsChecked==true,Install=AlphaInstall.IsChecked==true}); }
        catch(Exception ex){AlphaMessage.Text=ex.Message;}
    }

    private async Task UpdateAlpha(bool force=false,bool automatic=false)
    {
        if(updating || automatic && (!packages.State.Check || GameBridge.AlphaRoot!=packages.Root ||
            DateTimeOffset.UtcNow-packages.State.Checked<TimeSpan.FromHours(6))) return;
        updating=true;
        AlphaButtons.IsEnabled=AlphaCheck.IsEnabled=AlphaInstall.IsEnabled=false;
        AlphaMessage.Text="正在检查签名模型包…";
        try
        {
            AlphaMessage.Text=await packages.Update(force,automatic);
            ShowAlphaRoot();
        }
        catch(Exception ex){ AlphaMessage.Text="更新失败，保留现有模型 · "+ex.Message; }
        finally { updating=false; AlphaButtons.IsEnabled=AlphaCheck.IsEnabled=AlphaInstall.IsEnabled=true; }
    }

    private async void CheckAlpha(object? sender,RoutedEventArgs e)=>await UpdateAlpha();
    private async void DownloadAlpha(object? sender,RoutedEventArgs e)=>await UpdateAlpha(true);
    private void RollbackAlpha(object? sender,RoutedEventArgs e)
    {
        try
        {
            packages.Rollback();
            AlphaInstall.IsChecked=false;
            ShowAlphaRoot();
            AlphaMessage.Text="已回退，自动安装已关闭。对局结束后切换。";
        }
        catch(Exception ex){AlphaMessage.Text=ex.Message;}
    }
}
