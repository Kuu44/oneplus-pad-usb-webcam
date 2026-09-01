$ErrorActionPreference = 'Stop'

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$csc = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$source = Join-Path $repoRoot 'app\VideoCamApp.cs'
$manifest = Join-Path $repoRoot 'app\VideoCamApp.manifest'
$distRoot = Join-Path $repoRoot 'dist\VideoCam'
$output = Join-Path $distRoot 'VideoCam.exe'
$pdb = Join-Path $distRoot 'VideoCam.pdb'
$framework = 'C:\Windows\Microsoft.NET\Framework64\v4.0.30319'

if (-not (Test-Path -LiteralPath $csc -PathType Leaf)) {
    throw "The .NET Framework C# compiler was not found at $csc."
}
if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
    throw 'The native VideoCam app source is missing.'
}
if (-not (Test-Path -LiteralPath $manifest -PathType Leaf)) {
    throw 'The VideoCam application manifest is missing.'
}
if (-not (Test-Path -LiteralPath (Join-Path $repoRoot 'src\videocam.py') -PathType Leaf)) {
    throw 'The Python source tree is missing.'
}
if (-not (Test-Path -LiteralPath (Join-Path $repoRoot 'runtime\.venv\Scripts\python.exe') -PathType Leaf)) {
    throw 'The installed Python runtime is missing. Run Install.cmd first.'
}

New-Item -ItemType Directory -Path $distRoot -Force | Out-Null
if (Test-Path -LiteralPath $output) { Remove-Item -LiteralPath $output -Force }
if (Test-Path -LiteralPath $pdb) { Remove-Item -LiteralPath $pdb -Force }

$references = @(
    (Join-Path $framework 'System.dll'),
    (Join-Path $framework 'System.Core.dll'),
    (Join-Path $framework 'System.Drawing.dll'),
    (Join-Path $framework 'System.Windows.Forms.dll'),
    (Join-Path $framework 'System.IO.MemoryMappedFiles.dll')
)
$arguments = @(
    '/nologo',
    '/target:winexe',
    '/platform:x64',
    '/optimize+',
    '/debug:pdbonly',
    '/warn:4',
    ('/out:' + $output),
    ('/win32manifest:' + $manifest),
    ('/reference:' + ($references -join ';')),
    $source
)

& $csc @arguments
if ($LASTEXITCODE -ne 0) {
    throw "Native VideoCam compilation failed with exit code $LASTEXITCODE."
}

$selfTest = Start-Process -FilePath $output -ArgumentList '--self-test' -Wait -PassThru -WindowStyle Hidden
if ($selfTest.ExitCode -ne 0) {
    throw "VideoCam self-test failed with exit code $($selfTest.ExitCode)."
}

$size = (Get-Item -LiteralPath $output).Length
Write-Host "VideoCam build complete: $output ($size bytes)" -ForegroundColor Green
