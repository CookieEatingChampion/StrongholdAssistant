using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.VisualTree;
using System.Diagnostics;
using System.Text.Json;
using StrongholdAssistant.Desktop;

internal static class DiagnosticTests
{
    public static void Run(Action<Func<bool>> until)
    {
        var endpoint = DiagnosticTransport.Endpoint(DiagnosticTransport.Local);
        try { DiagnosticTransport.Endpoint("http://example.org"); throw new Exception("accepted plaintext"); }
        catch (ArgumentException) { }
        var settings = new SettingsView();
        var owner = new Window { Content = settings };
        owner.Show();
        using var worker = Process.Start(GameBridge.Worker("--feedback-server"))!;
        try
        {
            var line = worker.StandardOutput.ReadLine();
            if (line == null) throw new Exception(worker.StandardError.ReadToEnd());
            using var credentials = JsonDocument.Parse(line);
            var key = credentials.RootElement.GetProperty("upload").GetString()!;
            settings.Report(new(new("pc", "PrintWindow", "NativePrintWindow", 1600, 900), "截图测试", new { ok = true }));
            until(() => owner.OwnedWindows.Any());
            var dialog = owner.OwnedWindows.Single();
            var controls = dialog.GetVisualDescendants();
            var boxes = controls.OfType<TextBox>().ToArray();
            var password = boxes.Single(b => b.PasswordChar == '●');
            var send = controls.OfType<Button>().Single(b => Equals(b.Content, "确认上传并重试队列"));
            password.Text = new string('A', 43);
            send.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            until(() => send.IsEnabled);
            var queued = File.ReadAllText(DiagnosticTransport.Pending(endpoint).Single());
            if (queued.Contains(password.Text) || DiagnosticTransport.Pending(DiagnosticTransport.Endpoint("https://example.org")).Any())
                throw new Exception("queue not isolated");
            password.Text = key;
            send.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
            until(() => dialog.GetVisualDescendants().OfType<TextBlock>().Any(t => t.Text == "上传完成"));
            if (DiagnosticTransport.Pending(endpoint).Length != 0) throw new Exception("pending after receipt");
            using var client = new HttpClient();
            client.DefaultRequestHeaders.Authorization = new("Bearer", key);
            var denied = client.PostAsync(DiagnosticTransport.Local + "/admin", new StringContent("{}")).Result;
            if ((int)denied.StatusCode != 403) throw new Exception("upload key can administer");
            client.DefaultRequestHeaders.Authorization = new("Bearer", credentials.RootElement.GetProperty("admin").GetString());
            var response = client.PostAsync(DiagnosticTransport.Local + "/admin", new StringContent("{\"action\":\"list\"}")).Result;
            using var items = JsonDocument.Parse(response.Content.ReadAsStringAsync().Result);
            if (items.RootElement.GetArrayLength() != 1 ||
                items.RootElement[0].GetProperty("actual").GetString() != "NativePrintWindow") throw new Exception("source or duplicates");
            dialog.Close();
            Console.WriteLine("Diagnostic preview, submission, receipt and actual source OK");
        }
        finally
        {
            owner.Close();
            if (!worker.HasExited) worker.StandardInput.Close();
            worker.WaitForExit(5000);
        }
    }
}
