[CmdletBinding()]
param([ValidateSet('install','check','up','down','restore-test')][string]$Action='install')
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
$sha=git -C $root rev-parse --verify HEAD
if ($LASTEXITCODE -or $sha -notmatch '^[0-9a-f]{40}$') { throw 'Invalid checkout' }
if ($Action -eq 'install') {
    $file = "cosa-stage-$([Guid]::NewGuid().ToString('N')).tar"
    $archive = Join-Path ([IO.Path]::GetTempPath()) $file
    try {
        git -C $root archive --format=tar "--output=$archive" $sha -- Cargo.toml Cargo.lock memory native Dockerfile .dockerignore compose.yaml ops/stage.py tests/memory_contract.py tests/restore_contract.py
        if ($LASTEXITCODE) { throw 'Archive failed' }
        $hash = (Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash.ToLowerInvariant()
        scp $archive "cosa:~/$file"
        if ($LASTEXITCODE) { throw 'Upload failed' }
        $remote = "set -eu; cd ~; umask 077; echo '$hash  $file' | sha256sum -c -; mkdir cosa-stage; tar --no-same-owner -xf $file -C cosa-stage; rm -- $file; cd cosa-stage; python3 -I -B ops/stage.py install"
    } finally {
        if (Test-Path -LiteralPath $archive) { Remove-Item -LiteralPath $archive }
    }
} else {
    $remote = "cd ~/cosa-stage && python3 -I -B ops/stage.py $Action"
}
ssh -t cosa $remote
if ($LASTEXITCODE) { throw 'Stage action failed. Check output before retrying.' }
