$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$compiler = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $PSScriptRoot 'Launcher.cs'
$environmentSource = Join-Path $PSScriptRoot 'SciEnvironment.cs'
$icon = Join-Path $root 'icon.ico'
$output = Join-Path $root 'Ablate.exe'

foreach ($file in @($compiler, $source, $environmentSource, $icon)) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
        throw "Missing build input: $file"
    }
}

& $compiler /nologo /target:winexe /optimize+ /codepage:65001 /reference:System.Windows.Forms.dll `
    /platform:x64 "/win32icon:$icon" "/out:$output" $source $environmentSource
if ($LASTEXITCODE -ne 0) {
    throw "Failed to build Ablate.exe (csc exit code $LASTEXITCODE)."
}
Write-Output $output

$setup = Join-Path $root 'SciSetup.exe'
$setupSource = Join-Path $PSScriptRoot 'SciSetup.cs'
& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.IO.Compression.dll "/win32icon:$icon" "/out:$setup" $setupSource $environmentSource
if ($LASTEXITCODE -ne 0) { throw "Failed to build SciSetup.exe ($LASTEXITCODE)." }
Write-Output $setup
