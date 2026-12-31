using System.Runtime.InteropServices;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed partial class SettingsView
{
    internal string? SavedCoachModel { get; private set; }

    private void LoadCoach()
    {
        try
        {
            SavedCoachModel = CoachVault.Read().Model;
            CoachModel.Text = SavedCoachModel ?? "deepseek-flash";
            CoachMessage.Text = SavedCoachModel == null ? "等待配置 DeepSeek" : $"已保存 {SavedCoachModel} · 密钥已隐藏";
        }
        catch { CoachMessage.Text = "无法读取 Windows 凭据，请检查凭据管理器。"; }
    }

    private void SaveCoach(object? sender, RoutedEventArgs args)
    {
        var model = CoachModel.Text?.Trim() ?? "";
        var key = CoachKey.Text?.Trim() ?? "";
        try
        {
            if (model.Length is 0 or > 100 || model.StartsWith("sk-", StringComparison.OrdinalIgnoreCase)
                || model.Any(c => !char.IsAsciiLetterOrDigit(c) && c is not ('-' or '_' or '.')))
            {
                CoachMessage.Text = "请填写模型名称，例如 deepseek-flash。";
                return;
            }
            if (key.Length == 0) key = CoachVault.Read().Key ?? "";
            if (!key.StartsWith("sk-") || key.Length is < 9 or > 512 || key.Any(c => c < 33 || c > 126))
            {
                CoachMessage.Text = "请填写有效的 DeepSeek API 密钥。";
                return;
            }
            CoachVault.Save(model,key);
            CoachKey.Clear();
            LoadCoach();
        }
        catch { CoachMessage.Text = "保存失败，请检查 Windows 凭据管理器。"; }
    }

    private void ClearCoach(object? sender, RoutedEventArgs args)
    {
        CoachKey.Clear();
        try { CoachVault.Clear(); LoadCoach(); }
        catch { CoachMessage.Text = "清除失败，请检查 Windows 凭据管理器。"; }
    }
}

internal static class CoachVault
{
    private const string Target = "StrongholdAssistant/DeepSeek";
    [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
    private struct Credential
    {
        public uint Flags, Type;
        public string TargetName;
        public IntPtr Comment;
        public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
        public uint Size;
        public IntPtr Blob;
        public uint Persist, Count;
        public IntPtr Attributes, Alias;
        public string UserName;
    }

    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern bool CredWrite(ref Credential credential, uint flags);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern bool CredRead(string target, uint type, uint flags, out IntPtr result);
    [DllImport("advapi32.dll", CharSet=CharSet.Unicode, SetLastError=true)]
    private static extern bool CredDelete(string target, uint type, uint flags);
    [DllImport("advapi32.dll")]
    private static extern void CredFree(IntPtr result);

    internal static void Save(string model, string key)
    {
        var value = new Credential { TargetName=Target, Type=1, Persist=2, UserName=model,
            Size=(uint)key.Length*2, Blob=Marshal.StringToCoTaskMemUni(key) };
        try { if (!CredWrite(ref value,0)) throw new IOException(); }
        finally { Marshal.ZeroFreeCoTaskMemUnicode(value.Blob); }
    }

    internal static (string? Model,string? Key) Read()
    {
        if (!OperatingSystem.IsWindows()) return default;
        if (!CredRead(Target,1,0,out var ptr))
        {
            if (Marshal.GetLastWin32Error() == 1168) return default;
            throw new IOException();
        }
        try
        {
            var data = Marshal.PtrToStructure<Credential>(ptr);
            return (data.UserName,Marshal.PtrToStringUni(data.Blob,checked((int)data.Size)/2));
        }
        finally { CredFree(ptr); }
    }

    internal static void Clear()
    {
        if (!CredDelete(Target,1,0) && Marshal.GetLastWin32Error()!=1168) throw new IOException();
    }
}
