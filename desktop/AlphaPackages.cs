using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed record AlphaInfo(string Channel,long Revision,string Economy,string Placement,string Engine,
    string Season,string Digest,int Size,Dictionary<string,string> Files)
{
    internal string Label => $"经济 {Economy} · 站位 {Placement} · 试战 {Engine} · 赛季 {Season} · #{Revision}";
}

internal sealed record AlphaPreferences(bool Check=true,bool Install=true,string? Active=null,string? Previous=null,
    long Highest=0,DateTimeOffset Checked=default);

internal sealed class AlphaPackages(string directory,string? publicKey=null)
{
    internal const string Channel="alpha-win-v1";
    private const string Url="https://github.com/CookieEatingChampion/StrongholdAssistant/releases/download/"+Channel+"/";
    private string Settings => Path.Combine(directory,"settings.json");
    internal AlphaPreferences State {get; private set;} = new();
    internal string Notice {get; private set;}="";
    internal string? Root {get; private set;}
    internal string Label {get; private set;}="";
    internal static readonly string[] Required=["alpha_snapshot.exe","econ-v0.3.2","econ-v0.3.2.json",
        "placement-v0.2.0.genrs","training/econ/versions/v3_1_1/cycle_dps2.json","season/chess.json",
        "season/stages.json","engine/tables_v3_1_1.json","data/simdata_v3_1_1_diy_p1.json"];
    internal static bool Complete(string root)=>Required.All(f=>File.Exists(Path.Combine(root,"alphaark",f)));

    internal AlphaInfo Verify(byte[] envelope)
    {
        using var json=JsonDocument.Parse(envelope);
        var payload=json.RootElement.GetProperty("payload").GetBytesFromBase64();
        using var key=ECDsa.Create();
        using var pem=new StreamReader(typeof(AlphaPackages).Assembly.GetManifestResourceStream("update-public.pem")!);
        key.ImportFromPem(publicKey??pem.ReadToEnd());
        if(!key.VerifyData(payload,json.RootElement.GetProperty("signature").GetBytesFromBase64(),
            HashAlgorithmName.SHA256,DSASignatureFormat.Rfc3279DerSequence)) throw new InvalidDataException("模型签名无效");
        var info=JsonSerializer.Deserialize<AlphaInfo>(payload)??throw new InvalidDataException();
        if(info.Channel!=Channel || info.Revision<1 || info.Season!="V3_1_1" || info.Size is <=0 or >100_000_000 ||
            info.Digest.Length!=64 || !info.Digest.All(Uri.IsHexDigit) || !Required.All(info.Files.ContainsKey) ||
            info.Files.Keys.Any(n=>n.Split('/').Any(p=>p is "" or "." or ".." || p.Contains('\\') || p.Contains(':'))))
            throw new InvalidDataException("模型包不兼容或缺少组件");
        return info;
    }

    private static void Validate(string root,AlphaInfo info)
    {
        foreach(var (name,hash) in info.Files)
        {
            using var file=File.OpenRead(Path.Combine(root,"alphaark",name));
            if(Convert.ToHexString(SHA256.HashData(file))!=hash) throw new InvalidDataException("组件校验失败 "+name);
        }
    }

    private (string,AlphaInfo) Read(string id)
    {
        var root=Path.Combine(directory,Guid.ParseExact(id,"N").ToString("N"));
        var info=Verify(File.ReadAllBytes(Path.Combine(root,"manifest.json")));
        Validate(root,info);
        return (root,info);
    }

    internal void Load()
    {
        if(File.Exists(Settings)) State=JsonSerializer.Deserialize<AlphaPreferences>(File.ReadAllBytes(Settings))??new();
        if(State.Active==null) return;
        foreach(var id in new[]{State.Active,State.Previous}.OfType<string>())
        {
            try
            {
                var (path,info)=Read(id);
                if(id!=State.Active) Save(State with {Active=id,Previous=null,Install=false});
                Root=path;
                Label=info.Label;
                return;
            }
            catch(Exception e){ Notice="模型损坏，已回退 · "+e.Message; }
        }
        Save(State with {Active=null,Previous=null,Install=false});
    }

    internal void Save(AlphaPreferences next)
    {
        Directory.CreateDirectory(directory);
        File.WriteAllBytes(Settings+".tmp",JsonSerializer.SerializeToUtf8Bytes(next));
        File.Move(Settings+".tmp",Settings,true);
        State=next;
    }

    internal void Rollback()
    {
        var previous=State.Previous;
        var (path,info)=previous==null ? (null,null) : Read(previous);
        Save(State with {Active=previous,Previous=null,Install=false});
        Root=path;
        Label=info?.Label??"";
    }

    internal string Stage(byte[] envelope,byte[] zip)
    {
        var info=Verify(envelope);
        if(info.Revision<State.Highest || zip.Length!=info.Size || Convert.ToHexString(SHA256.HashData(zip))!=info.Digest)
            throw new InvalidDataException("模型包过旧或下载不完整");
        var id=Guid.NewGuid().ToString("N");
        var root=Path.Combine(directory,id);
        var folder=Path.Combine(root,"alphaark");
        Directory.CreateDirectory(folder);
        try
        {
            using var archive=new ZipArchive(new MemoryStream(zip));
            if(archive.Entries.Count!=info.Files.Count || archive.Entries.Sum(e=>e.Length)>400_000_000)
                throw new InvalidDataException("模型文件数量或大小异常");
            foreach(var entry in archive.Entries)
            {
                if(!info.Files.ContainsKey(entry.FullName)) throw new InvalidDataException("未知组件");
                var path=Path.Combine(folder,entry.FullName);
                Directory.CreateDirectory(Path.GetDirectoryName(path)!);
                entry.ExtractToFile(path);
            }
            Validate(root,info);
            File.WriteAllBytes(Path.Combine(root,"manifest.json"),envelope);
            return id;
        }
        catch { Directory.Delete(root,true); throw; }
    }

    internal void Activate(string id,AlphaInfo info)
    {
        Save(State with {Active=id,Previous=State.Active,Highest=info.Revision});
        Root=Path.Combine(directory,id);
        Label=info.Label;
    }

    internal async Task<string> Update(bool force,bool automatic)
    {
        using var http=new HttpClient { Timeout=TimeSpan.FromMinutes(3),MaxResponseContentBufferSize=100_000_000 };
        var envelope=await http.GetByteArrayAsync(Url+"manifest.json");
        var info=Verify(envelope);
        Save(State with {Checked=DateTimeOffset.UtcNow});
        if(info.Revision<State.Highest) throw new InvalidDataException("服务器版本低于已验证版本");
        if(!force && info.Revision==State.Highest)
            return Root!=null && Label==info.Label?"已是最新版本":"当前保留回退版本，可点重新下载";
        if(automatic && !State.Install) return "可安装 "+info.Label;
        var zip=await http.GetByteArrayAsync(Url+info.Digest+".zip");
        var id=await Task.Run(()=>Stage(envelope,zip));
        if(automatic && !State.Install) return "自动安装已关闭，保留现有模型";
        Activate(id,info);
        return "已安装 "+Label;
    }
}
