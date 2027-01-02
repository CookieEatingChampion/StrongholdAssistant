using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using StrongholdAssistant.Desktop;

internal static class AlphaPackageTests
{
    internal static void Run()
    {
        using var key=ECDsa.Create();
        var home=GameBridge.ConfigDirectory;
        AlphaPackages New()=>new(home,key.ExportSubjectPublicKeyInfoPem());
        var packs=New();
        static void Assert(bool ok){if(!ok)throw new Exception("Alpha package regression");}
        static void Reject(Action action){try{action();}catch(InvalidDataException){return;}throw new Exception("Accepted invalid package");}
        using var stream=new MemoryStream();
        using(var zip=new ZipArchive(stream,ZipArchiveMode.Create,true))
            foreach(var name in AlphaPackages.Required){using var f=zip.CreateEntry(name).Open(); f.WriteByte(1);}
        var data=stream.ToArray();
        string Hash(byte[] bytes)=>Convert.ToHexString(SHA256.HashData(bytes));
        byte[] Sign(int revision)
        {
            var payload=JsonSerializer.SerializeToUtf8Bytes(new AlphaInfo("alpha-win-v1",revision,"v1","v2","v3","V3_1_1",
                Hash(data),data.Length,AlphaPackages.Required.ToDictionary(x=>x,x=>Hash([1]))));
            var signature=key.SignData(payload,HashAlgorithmName.SHA256,DSASignatureFormat.Rfc3279DerSequence);
            return JsonSerializer.SerializeToUtf8Bytes(new {payload,signature});
        }
        var one=Sign(1);
        Reject(()=>new AlphaPackages(home).Verify(one));
        Reject(()=>packs.Stage(one,[1]));
        void Install(byte[] manifest)=>packs.Activate(packs.Stage(manifest,data),packs.Verify(manifest));
        Install(one);
        var first=packs.Root;
        GameBridge.AlphaLabel=packs.Label;
        GameBridge.PinAlpha();
        Install(Sign(2));
        GameBridge.AlphaLabel=packs.Label;
        Assert(GameBridge.MatchLabel.EndsWith("#1"));
        GameBridge.EndAlpha();
        Assert(GameBridge.MatchLabel.EndsWith("#2"));
        Reject(()=>packs.Stage(one,data));
        packs.Rollback();
        Assert(packs.Root==first && !packs.State.Install);
        Install(Sign(3));
        File.WriteAllText(Path.Combine(packs.Root!,"alphaark","alpha_snapshot.exe"),"bad");
        var next=New();
        next.Load();
        Assert(next.Root==first && next.Notice.Contains("回退"));
        next.Rollback();
        Assert(next.Root==null);
        Console.WriteLine("PASS signature, digest, downgrade, pinning, rollback, corruption, built-in fallback");
    }
}
