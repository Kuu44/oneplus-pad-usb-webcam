$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$runtimeRoot = Join-Path $repoRoot 'runtime'
$downloads = Join-Path $runtimeRoot 'downloads'
$wheels = Join-Path $runtimeRoot 'wheels'
$scrcpyRoot = Join-Path $runtimeRoot 'scrcpy'
$venvRoot = Join-Path $runtimeRoot '.venv'
$userAgent = 'OpenAI File Downloader, XaiImageApiFetch/1.0'

function Fail([string]$Message) {
    Write-Error "VideoCam install failed: $Message"
    exit 1
}

function Get-Sha256([string]$Path) {
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [System.IO.File]::OpenRead($Path)
        try {
            return ([BitConverter]::ToString($sha.ComputeHash($stream)) -replace '-', '').ToLowerInvariant()
        } finally {
            $stream.Dispose()
        }
    } finally {
        $sha.Dispose()
    }
}

function Assert-Hash([string]$Path, [string]$Expected) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        Fail "Downloaded file is missing: $Path"
    }
    $actual = Get-Sha256 $Path
    if ($actual -ne $Expected.ToLowerInvariant()) {
        Fail "SHA-256 mismatch for $([IO.Path]::GetFileName($Path)). Expected $Expected."
    }
}

function Test-ScrcpyRuntimeComplete([string]$SourceRoot, [string]$TargetRoot) {
    if (-not (Test-Path -LiteralPath $TargetRoot -PathType Container)) {
        return $false
    }
    $sourceRootPath = (Get-Item -LiteralPath $SourceRoot -ErrorAction Stop).FullName.TrimEnd('\')
    $sourceFiles = @(Get-ChildItem -LiteralPath $SourceRoot -File -Recurse -ErrorAction Stop)
    if ($sourceFiles.Count -eq 0) {
        return $false
    }
    foreach ($sourceFile in $sourceFiles) {
        $relative = $sourceFile.FullName.Substring($sourceRootPath.Length).TrimStart([char]'\', [char]'/')
        $targetFile = Join-Path $TargetRoot $relative
        if (-not (Test-Path -LiteralPath $targetFile -PathType Leaf)) {
            return $false
        }
        try {
            if ((Get-Sha256 $sourceFile.FullName) -ne (Get-Sha256 $targetFile)) {
                return $false
            }
        } catch [System.IO.IOException] {
            return $false
        } catch [System.UnauthorizedAccessException] {
            return $false
        }
    }
    return $true
}

function Test-ScrcpyRuntimeWritable([string]$SourceRoot, [string]$TargetRoot) {
    $sourceRootPath = (Get-Item -LiteralPath $SourceRoot -ErrorAction Stop).FullName.TrimEnd('\')
    $sourceFiles = @(Get-ChildItem -LiteralPath $SourceRoot -File -Recurse -ErrorAction Stop)
    foreach ($sourceFile in $sourceFiles) {
        $relative = $sourceFile.FullName.Substring($sourceRootPath.Length).TrimStart([char]'\', [char]'/')
        $targetFile = Join-Path $TargetRoot $relative
        if (-not (Test-Path -LiteralPath $targetFile)) {
            continue
        }
        if (-not (Test-Path -LiteralPath $targetFile -PathType Leaf)) {
            return $false
        }
        $stream = $null
        try {
            $stream = [IO.File]::Open($targetFile, [IO.FileMode]::Open, [IO.FileAccess]::ReadWrite, [IO.FileShare]::None)
        } catch [System.IO.IOException] {
            return $false
        } catch [System.UnauthorizedAccessException] {
            return $false
        } finally {
            if ($null -ne $stream) {
                $stream.Dispose()
            }
        }
    }
    return $true
}

function Get-VerifiedDownload([string]$Name, [string]$Url, [string]$Sha256) {
    $target = Join-Path $downloads $Name
    if (Test-Path -LiteralPath $target -PathType Leaf) {
        try {
            Assert-Hash $target $Sha256
            return $target
        } catch {
            Remove-Item -LiteralPath $target -Force
        }
    }
    Write-Host "Downloading pinned $Name..."
    & curl.exe --fail --location --silent --show-error --retry 3 --user-agent $userAgent --output $target $Url
    if ($LASTEXITCODE -ne 0) {
        Fail "curl could not download $Name from the official origin."
    }
    Assert-Hash $target $Sha256
    return $target
}

New-Item -ItemType Directory -Path $downloads,$wheels,$scrcpyRoot -Force | Out-Null
if (-not (Get-Command curl.exe -ErrorAction SilentlyContinue)) {
    Fail 'curl.exe is required. Install Windows curl or use a current Windows 10/11 image.'
}

$pythonLauncher = Get-Command py.exe -ErrorAction SilentlyContinue
$pythonInvoke = $null
$pythonArgs = @()
if ($pythonLauncher) {
    $candidate = (& $pythonLauncher.Source -3.12 -c 'import sys; print(sys.executable)' 2>$null | Select-Object -Last 1)
    if ($LASTEXITCODE -eq 0 -and $candidate) {
        $pythonInvoke = $pythonLauncher.Source
        $pythonArgs = @('-3.12')
    }
}
if (-not $pythonInvoke) {
    $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($pythonCommand) {
        $candidate = (& $pythonCommand.Source -c 'import sys; print(sys.executable)' 2>$null | Select-Object -Last 1)
        if ($LASTEXITCODE -eq 0 -and $candidate) {
            $pythonInvoke = $pythonCommand.Source
        }
    }
}
if (-not $pythonInvoke) {
    Fail 'Python 3.12 x64 was not found. Install Python 3.12 and enable the py launcher.'
}

$pythonCheck = & $pythonInvoke @pythonArgs -c 'import struct,sys; print(sys.version_info[:2]); print(struct.calcsize(chr(80)) * 8)' 2>&1
$pythonCheckText = $pythonCheck -join "`n"
if ($LASTEXITCODE -ne 0 -or ($pythonCheckText -notmatch '3, 12') -or ($pythonCheckText -notmatch '64')) {
    Fail 'VideoCam currently requires 64-bit CPython 3.12 because the pinned PyAV wheel targets cp312.'
}

$scrcpyZip = Get-VerifiedDownload `
    'scrcpy-win64-v3.3.3.zip' `
    'https://github.com/Genymobile/scrcpy/releases/download/v3.3.3/scrcpy-win64-v3.3.3.zip' `
    '4b458d33d0436688c69875cd267cae6fa8be08aa3c17772edf3a940a3dc4b17e'

$wheelSpecs = @(
    @{ Name='av-15.0.0-cp312-cp312-win_amd64.whl'; Url='https://files.pythonhosted.org/packages/bd/30/40452705dffbfef0f5505d36218970dfeff0a86048689910219c8717b310/av-15.0.0-cp312-cp312-win_amd64.whl'; Sha256='383f1b57520d790069d85fc75f43cfa32fca07f5fb3fb842be37bd596638602c' },
    @{ Name='numpy-2.2.6-cp312-cp312-win_amd64.whl'; Url='https://files.pythonhosted.org/packages/36/fa/8c9210162ca1b88529ab76b41ba02d433fd54fecaf6feb70ef9f124683f1/numpy-2.2.6-cp312-cp312-win_amd64.whl'; Sha256='c1f9540be57940698ed329904db803cf7a402f3fc200bfe599334c9bd84a40b2' },
    @{ Name='pyvirtualcam-0.14.0-cp312-cp312-win_amd64.whl'; Url='https://files.pythonhosted.org/packages/f5/fd/3bb7dde461da4ca60c0033220ae9c2d32014662b59b2d4e6136f98086ee2/pyvirtualcam-0.14.0-cp312-cp312-win_amd64.whl'; Sha256='7191e7ed01494962b263e5b2f044b7bf15de19b7d2213d67595adcdc8cd5a1f5' }
)
foreach ($wheel in $wheelSpecs) {
    $wheelPath = Get-VerifiedDownload $wheel.Name $wheel.Url $wheel.Sha256
    Copy-Item -LiteralPath $wheelPath -Destination (Join-Path $wheels $wheel.Name) -Force
}

$extractRoot = Join-Path ([IO.Path]::GetTempPath()) ('videocam-scrcpy-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $extractRoot -Force | Out-Null
try {
    Expand-Archive -LiteralPath $scrcpyZip -DestinationPath $extractRoot -Force
    $archiveDir = Get-ChildItem -LiteralPath $extractRoot -Directory | Select-Object -First 1
    if (-not $archiveDir) { Fail 'The scrcpy archive did not contain a top-level directory.' }
    $serverFile = Join-Path $archiveDir.FullName 'scrcpy-server'
    Assert-Hash $serverFile '7e70323ba7f259649dd4acce97ac4fefbae8102b2c6d91e2e7be613fd5354be0'
    $clientFile = Join-Path $archiveDir.FullName 'scrcpy.exe'
    Assert-Hash $clientFile '0dddd69d062c112034c17e685cfa6f9d160938483ae6a318e163b87dd6c94575'
    if (Test-ScrcpyRuntimeComplete $archiveDir.FullName $scrcpyRoot) {
        Write-Host 'Pinned scrcpy runtime is already complete and hash-verified; skipping replacement.'
    } else {
        if (-not (Test-ScrcpyRuntimeWritable $archiveDir.FullName $scrcpyRoot)) {
            Fail 'The installed scrcpy runtime is incomplete or mismatched, and a runtime file is locked. Close VideoCam or other ADB clients, then rerun Install.cmd. The global ADB server was not stopped.'
        }
        try {
            Copy-Item -Path (Join-Path $archiveDir.FullName '*') -Destination $scrcpyRoot -Recurse -Force
        } catch {
            Fail 'The scrcpy runtime could not be repaired safely. Close VideoCam or other ADB clients, then rerun Install.cmd. The global ADB server was not stopped.'
        }
    }
} finally {
    if (Test-Path -LiteralPath $extractRoot) {
        Remove-Item -LiteralPath $extractRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

$venvPython = Join-Path $venvRoot 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
    & $pythonInvoke @pythonArgs -m venv $venvRoot
    if ($LASTEXITCODE -ne 0) { Fail 'Python could not create runtime\.venv.' }
}
& $venvPython -m pip install --disable-pip-version-check --no-index --find-links $wheels --require-hashes -r (Join-Path $repoRoot 'requirements.lock')
if ($LASTEXITCODE -ne 0) {
    Fail 'Offline wheel installation failed. The downloaded wheels were not accepted.'
}
Write-Host 'Checking installed runtime imports...'
& $venvPython -c 'import av,numpy,pyvirtualcam; print(av.__version__, numpy.__version__, pyvirtualcam.__version__)'
if ($LASTEXITCODE -ne 0) { Fail 'The installed runtime failed its import check.' }

Write-Host ''
Write-Host 'VideoCam install complete.' -ForegroundColor Green
Write-Host 'The OBS virtual-camera driver was not elevated, registered, or started.'
Write-Host 'Run Check-OBSVirtualCamera.cmd before VideoCam.cmd.'
