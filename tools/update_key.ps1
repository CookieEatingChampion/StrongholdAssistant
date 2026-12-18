# PowerShell 7 on the publisher's Windows machine. Never print the private key.
param([switch]$PublishSecret)
$ErrorActionPreference = 'Stop'
$dir = Join-Path $env:LOCALAPPDATA 'StrongholdAssistantPublisher'
$secret = Join-Path $dir 'signing-key.dpapi'
$public = Join-Path $PSScriptRoot '../desktop/update-public.pem'
$key = [System.Security.Cryptography.ECDsa]::Create([System.Security.Cryptography.ECCurve+NamedCurves]::nistP256)
try {
    if (Test-Path -LiteralPath $secret) {
        $bytes = [System.Security.Cryptography.ProtectedData]::Unprotect([IO.File]::ReadAllBytes($secret), $null, 'CurrentUser')
        $read = 0
        $key.ImportPkcs8PrivateKey($bytes, [ref]$read)
    } else {
        if (Test-Path -LiteralPath $public) { throw 'Public key already exists. Restore the original signing key instead of rotating it.' }
        [IO.Directory]::CreateDirectory($dir) | Out-Null
        $bytes = $key.ExportPkcs8PrivateKey()
        [IO.File]::WriteAllBytes($secret, [System.Security.Cryptography.ProtectedData]::Protect($bytes, $null, 'CurrentUser'))
    }
    $pem = $key.ExportSubjectPublicKeyInfoPem()
    if (!(Test-Path -LiteralPath $public)) { [IO.File]::WriteAllText($public, $pem + "`n") }
    if ([IO.File]::ReadAllText($public).Replace("`r","").Trim() -cne $pem.Trim()) { throw 'Public key mismatch' }
    if ($PublishSecret) {
        $repo = 'CookieEatingChampion/StrongholdAssistant'
        if ((git remote get-url origin) -cne "https://github.com/$repo.git") { throw 'Unexpected repository' }
        $url = "https://api.github.com/repos/$repo/actions/secrets"
        $name = 'DESKTOP_UPDATE_SIGNING_KEY'
        $auth = "url=https://github.com/$repo.git`n`n" | git credential fill |
            Where-Object { $_.StartsWith('password=') } | Select-Object -First 1
        if (!$auth) { throw 'Repository login required' }
        $headers = @{Authorization = 'Bearer ' + $auth.Substring(9); Accept = 'application/vnd.github+json'}
        $http = @{Headers=$headers; MaximumRedirection=0; TimeoutSec=25; SkipHttpErrorCheck=$true}
        $list = Invoke-RestMethod @http -Uri "${url}?per_page=100" -StatusCodeVariable status
        if ($status -ne 200 -or $null -eq $list.total_count) { throw "Cannot check repository secrets (HTTP $status)" }
        if ($name -in $list.secrets.name) { Write-Output 'Secret already exists, unchanged'; return }
        $recipient = Invoke-RestMethod @http -Uri "$url/public-key" -StatusCodeVariable status
        if ($status -ne 200 -or !$recipient.key_id) { throw "Cannot get repository public key (HTTP $status)" }
        $encrypt = 'from nacl.public import PublicKey,SealedBox; import sys,base64; box=SealedBox(PublicKey(base64.b64decode(sys.argv[1]))); print(base64.b64encode(box.encrypt(sys.stdin.buffer.read())).decode())'
        $sealed = $key.ExportPkcs8PrivateKeyPem() | python -P -c $encrypt $recipient.key
        if ($LASTEXITCODE -ne 0 -or !$sealed) { throw 'Encryption failed' }
        $null = Invoke-RestMethod @http -Uri "$url/$name" -StatusCodeVariable status
        if ($status -eq 200) { Write-Output 'Secret already exists, unchanged'; return }
        if ($status -ne 404) { throw "Cannot confirm absence (HTTP $status)" }
        # GitHub rejects conditional PUT (412). Check for absence immediately before creation.
        $body = @{key_id=$recipient.key_id; encrypted_value=$sealed} | ConvertTo-Json -Compress
        $null = Invoke-RestMethod @http -Uri "$url/$name" -Method Put -ContentType 'application/json' -Body $body -StatusCodeVariable status
        if ($status -ne 201) { throw "Cannot create repository secret (HTTP $status)" }
        Write-Output 'Created repository signing secret'
    }
} finally {
    if ($bytes) { [Array]::Clear($bytes, 0, $bytes.Length) }
    $key.Dispose()
}
