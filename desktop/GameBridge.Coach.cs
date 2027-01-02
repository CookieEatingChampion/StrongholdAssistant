using System.Diagnostics;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal static partial class GameBridge
{
    private static readonly SemaphoreSlim CoachGate=new(1);
    private static Process? service;
    private static string? engineRoot;

    internal static void StopCoach()
    {
        var process=Interlocked.Exchange(ref service,null);
        if(process==null) return;
        try { if(!process.HasExited) process.Kill(true); }
        catch(InvalidOperationException) {}
        finally { process.Dispose(); }
    }

    internal static async Task<T> CoachCall<T>(object request,int seconds=15,CancellationToken cancel=default)
    {
        await CoachGate.WaitAsync(cancel);
        try
        {
            var start=Worker("--coach-service");
            var root=start.Environment["STRONGHOLD_ALPHA_ROOT"];
            if(service==null || service.HasExited || engineRoot!=root)
            {
                StopCoach();
                service=Process.Start(start)??throw new IOException("无法启动教练后端");
                engineRoot=root;
                _=ReadDiagnosticsAsync(service);
            }
            using var limit=CancellationTokenSource.CreateLinkedTokenSource(cancel);
            limit.CancelAfter(TimeSpan.FromSeconds(seconds));
            await service.StandardInput.WriteLineAsync(JsonSerializer.Serialize(request,JsonOptions).AsMemory(),limit.Token);
            await service.StandardInput.FlushAsync(limit.Token);
            var line=await service.StandardOutput.ReadLineAsync(limit.Token)??throw new IOException("教练后端退出");
            using var json=JsonDocument.Parse(line);
            if(json.RootElement.TryGetProperty("failure",out var error)) throw new InvalidDataException(error.GetString());
            return json.RootElement.GetProperty("data").Deserialize<T>(JsonOptions)??throw new InvalidDataException();
        }
        catch { StopCoach(); throw; }
        finally { CoachGate.Release(); }
    }
}
