param([string]$ExePath = (Join-Path $PSScriptRoot 'dist\SayItForMe.exe'))

$ErrorActionPreference = 'Stop'
$sourceFiles = @('app_info.py', 'bg_app.py', 'README.md', 'README.zh-CN.md', 'run.bat', 'SayItForMe.spec')
$legacyConfig = 'LEGACY_CONFIG_PATH = APPDATA_DIR / "MiniMaxVoice" / "config.json"'
$oldNames = 'MiniMax\s+\u8bed\u97f3\u52a9\u624b|MiniMaxVoice|minimax-tts-gui|minimax-voice'
foreach ($name in $sourceFiles) {
    $path = Join-Path $PSScriptRoot $name
    foreach ($match in Select-String -LiteralPath $path -Pattern $oldNames) {
        if ($name -ne 'bg_app.py' -or $match.Line -cne $legacyConfig) {
            throw "Old project name in $($name):$($match.LineNumber)"
        }
    }
}

$exe = Get-Item -LiteralPath $ExePath
$version = $exe.VersionInfo
if ($exe.Name -cne 'SayItForMe.exe' -or $version.OriginalFilename -cne $exe.Name -or
    $version.ProductName -cne 'SayItForMe' -or $version.FileDescription -cne 'SayItForMe' -or
    $version.ProductVersion -notmatch '^\d+\.\d+\.\d+$' -or $version.FileVersion -cne $version.ProductVersion) {
    throw 'The executable has incorrect branding or version metadata.'
}

$selftest = Start-Process -FilePath $exe.FullName -ArgumentList '--selftest' -WindowStyle Hidden -Wait -PassThru
if ($selftest.ExitCode -ne 0) {
    throw "Packaged self-test failed with exit code $($selftest.ExitCode)."
}
Write-Output "SayItForMe $($version.ProductVersion) passed the release checks."
Get-FileHash -LiteralPath $exe.FullName -Algorithm SHA256
