# Spanish Practice: setup (and update) on Windows.
#
# The easy way: double-click setup_windows.cmd in this folder. It runs this
# script and keeps the window open at the end. From PowerShell you can also run
#   powershell -NoProfile -ExecutionPolicy Bypass -File .\setup_windows.ps1 [-RunTests] [-NoShortcuts]
#
# What it does. Running it again is safe, and it is how you update after
# downloading a newer copy of this folder:
#   - checks this PC (64-bit Windows; warns if the folder is inside OneDrive)
#   - installs uv (the tool that installs Python) if it is missing
#   - installs Python 3.12 and the exact packages in requirements.lock into .venv
#   - downloads the two Kokoro voice model files into models\ (SHA-256 checked,
#     same files and hashes as setup_mac.sh)
#   - downloads the Whisper "small" speech model that scores what you say
#   - runs the unit tests only if you ask for them with -RunTests
#   - makes a "Spanish Practice" shortcut on the Desktop and in the Start menu
#     that runs .venv\Scripts\pythonw.exe gui.py (skip with -NoShortcuts)
#
# Exit code: 0 = done, 1 = stopped (nothing usable yet, or the app is open),
# 2 = finished, but with the problems it lists (setup_windows.cmd says so).
#
# Keep this file Windows PowerShell 5.1 compatible (that is what double-click
# runs) and pure ASCII: 5.1 reads a file without a BOM as ANSI.
#
# Windows on ARM (e.g. Snapdragon laptops): ctranslate2, which faster-whisper
# needs, has no win_arm64 wheel, so on ARM64 this installs the x86_64 Python
# and Windows 11 runs it under emulation. Everything else has ARM64 wheels.
#
# assets\icon.ico was made from assets\icon.png on a Mac with:
#   .venv/bin/python -c "from PIL import Image; Image.open('assets/icon.png').save('assets/icon.ico', sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])"

param(
    [switch]$RunTests,
    [switch]$SkipTests,   # old switch, still accepted: tests are off by default now
    [switch]$NoShortcuts
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with its progress bar
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch { }

$Repo = $PSScriptRoot
if (-not $Repo) { $Repo = (Get-Location).ProviderPath }
Set-Location -LiteralPath $Repo
[Environment]::CurrentDirectory = $Repo

$VenvDir = [IO.Path]::Combine($Repo, '.venv')
$VenvPython = [IO.Path]::Combine($VenvDir, 'Scripts\python.exe')
$VenvPythonw = [IO.Path]::Combine($VenvDir, 'Scripts\pythonw.exe')
$ModelsDir = [IO.Path]::Combine($Repo, 'models')
$IconPath = [IO.Path]::Combine($Repo, 'assets\icon.ico')
$GuiPy = [IO.Path]::Combine($Repo, 'gui.py')

$KokoroBase = 'https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0'
$KokoroFiles = @(
    @{ Name = 'kokoro-v1.0.onnx'; Sha256 = '7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5' },
    @{ Name = 'voices-v1.0.bin'; Sha256 = 'bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d' }
)
$VcRedistUrls = @(
    'https://aka.ms/vc14/vc_redist.x64.exe',
    'https://aka.ms/vs/17/release/vc_redist.x64.exe'
)

# Python output: UTF-8 (Spanish text) and unbuffered, so it shows up right away.
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
$env:HF_HUB_DISABLE_SYMLINKS_WARNING = '1'

$script:Step = 0
$script:TotalSteps = 5
if ($RunTests) { $script:TotalSteps++ }
if (-not $NoShortcuts) { $script:TotalSteps++ }
$script:StopMessage = $null
$Problems = New-Object System.Collections.Generic.List[string]


function Write-Step([string]$Text) {
    $script:Step++
    Write-Host ''
    Write-Host ('Step {0} of {1}: {2}' -f $script:Step, $script:TotalSteps, $Text) -ForegroundColor Cyan
}

function Write-Note([string]$Text) {
    Write-Host ('  ' + $Text)
}

function Write-Warn([string]$Text) {
    Write-Host ('  WARNING: ' + $Text) -ForegroundColor Yellow
}

function Stop-Setup([string]$Text) {
    $script:StopMessage = $Text
    throw $Text
}

function Invoke-Native {
    # Runs a program and returns its exit code. Its output goes to this window.
    # Windows PowerShell 5.1 can turn a program's stderr lines into errors, and
    # uv and Python print progress there, so only the exit code counts.
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @()
    )
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $global:LASTEXITCODE = 9999
    $code = 9999
    try {
        & $FilePath @ArgumentList | Out-Host
        $code = $LASTEXITCODE
    } catch {
        Write-Host ('  ' + $_.Exception.Message) -ForegroundColor Red
        $code = 9999
    } finally {
        $ErrorActionPreference = $saved
    }
    if ($null -eq $code) { $code = 9999 }
    return $code
}

function Invoke-Checked {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$ArgumentList = @(),
        [Parameter(Mandatory = $true)][string]$FailMessage
    )
    $code = Invoke-Native -FilePath $FilePath -ArgumentList $ArgumentList
    if ($code -ne 0) {
        Stop-Setup ('{0} (error code {1})' -f $FailMessage, $code)
    }
}

function Get-Download {
    # Downloads a file, trying up to 3 times. OutFile may be relative to this folder.
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$OutFile
    )
    $tries = 3
    for ($i = 1; $i -le $tries; $i++) {
        try {
            Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing
            return
        } catch {
            if ($i -ge $tries) {
                Stop-Setup ('Could not download {0} ({1}). Check the internet connection, then run setup again.' -f $Url, $_.Exception.Message)
            }
            Write-Note ('The download was interrupted ({0}). Trying again...' -f $_.Exception.Message)
            Start-Sleep -Seconds 5
        }
    }
}

function Get-Sha256([string]$Path) {
    # Plain .NET, not Get-FileHash: started from PowerShell 7, Windows PowerShell 5.1
    # inherits a module path where Get-FileHash cannot load.
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($Path)
    try {
        $bytes = $sha.ComputeHash($stream)
    } finally {
        $stream.Dispose()
        $sha.Dispose()
    }
    return ([System.BitConverter]::ToString($bytes) -replace '-', '').ToLowerInvariant()
}

function Get-NativeArch {
    # The processor of this PC, even when this PowerShell runs under emulation.
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ($env:PROCESSOR_ARCHITEW6432) { $arch = $env:PROCESSOR_ARCHITEW6432 }
    try {
        $key = 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
        $value = (Get-ItemProperty -LiteralPath $key -Name 'PROCESSOR_ARCHITECTURE' -ErrorAction Stop).PROCESSOR_ARCHITECTURE
        if ($value) { $arch = $value }
    } catch { }
    return ([string]$arch).ToUpperInvariant()
}

function Test-InOneDrive([string]$Path) {
    $withSlash = $Path.TrimEnd('\') + '\'
    foreach ($root in @($env:OneDrive, $env:OneDriveConsumer, $env:OneDriveCommercial)) {
        if ($root) {
            $rootSlash = $root.TrimEnd('\') + '\'
            if ($withSlash.StartsWith($rootSlash, [StringComparison]::OrdinalIgnoreCase)) { return $true }
        }
    }
    return ($withSlash -match '\\OneDrive( - [^\\]*)?\\')
}

function Find-Uv {
    $cmd = Get-Command -Name 'uv.exe' -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($cmd) { return $cmd.Path }
    # Where the official installer puts it (it changes PATH only for new windows).
    $candidates = @()
    if ($env:UV_INSTALL_DIR) { $candidates += [IO.Path]::Combine($env:UV_INSTALL_DIR, 'uv.exe') }
    if ($env:XDG_BIN_HOME) { $candidates += [IO.Path]::Combine($env:XDG_BIN_HOME, 'uv.exe') }
    if ($env:XDG_DATA_HOME) { $candidates += [IO.Path]::Combine($env:XDG_DATA_HOME, '..\bin\uv.exe') }
    if ($env:USERPROFILE) {
        $candidates += [IO.Path]::Combine($env:USERPROFILE, '.local\bin\uv.exe')
        $candidates += [IO.Path]::Combine($env:USERPROFILE, '.cargo\bin\uv.exe')
    }
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c -PathType Leaf) { return $c }
    }
    return $null
}

function Install-Uv {
    # The official installer (https://docs.astral.sh/uv/), run in a separate
    # PowerShell so that its own "exit" cannot close this script.
    $psExe = [IO.Path]::Combine($PSHOME, 'powershell.exe')
    if (-not (Test-Path -LiteralPath $psExe -PathType Leaf)) { $psExe = 'powershell.exe' }
    $command = '[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12; ' +
        '$ProgressPreference = ''SilentlyContinue''; ' +
        'irm https://astral.sh/uv/install.ps1 | iex'
    $encoded = [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($command))
    $code = Invoke-Native -FilePath $psExe -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', $encoded)
    return $code
}

function Test-AppRunning {
    # True if Spanish Practice (this folder's .venv Python) is open right now.
    # Both ways of asking Windows: Get-Process cannot always read the path of a
    # process of another processor type (x64 Python under emulation on ARM).
    $prefix = $VenvDir.TrimEnd('\') + '\'
    $paths = New-Object System.Collections.Generic.List[string]
    try {
        foreach ($w in @(Get-CimInstance -ClassName Win32_Process -Filter "Name = 'python.exe' OR Name = 'pythonw.exe'" -ErrorAction Stop)) {
            if ($w.ExecutablePath) { $paths.Add([string]$w.ExecutablePath) }
        }
    } catch { }
    foreach ($p in @(Get-Process -Name 'python', 'pythonw' -ErrorAction SilentlyContinue)) {
        try {
            if ($p.Path) { $paths.Add([string]$p.Path) }
        } catch { }
    }
    foreach ($path in $paths) {
        if ($path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { return $true }
    }
    return $false
}

function Test-NativeLibraries {
    # onnxruntime (the partner's voice) and ctranslate2 (speech scoring) need
    # Microsoft's Visual C++ runtime (msvcp140.dll), which no package includes.
    param([switch]$ShowErrors)
    $saved = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $global:LASTEXITCODE = 9999
    $code = 9999
    try {
        if ($ShowErrors) {
            & $VenvPython -c 'import onnxruntime, ctranslate2' | Out-Host
        } else {
            & $VenvPython -c 'import onnxruntime, ctranslate2' 2>$null | Out-Null
        }
        $code = $LASTEXITCODE
    } catch {
        $code = 9999
    } finally {
        $ErrorActionPreference = $saved
    }
    return ($code -eq 0)
}

function Test-VcRuntimeCurrent {
    # A Visual C++ runtime older than 14.40 (Visual Studio 2022 17.10) can make
    # programs built with newer compilers crash (Microsoft changed std::mutex),
    # even though they import fine. So an old msvcp140.dll counts as missing.
    # Only checked on x64 Windows: on ARM the x64 Python runs under emulation
    # and the import test above is the check.
    if ($script:arch -ne 'AMD64') { return $true }
    try {
        $system = [Environment]::GetFolderPath([System.Environment+SpecialFolder]::System)
        if (-not [Environment]::Is64BitProcess) { $system = [IO.Path]::Combine($env:SystemRoot, 'Sysnative') }
        $dll = [IO.Path]::Combine($system, 'msvcp140.dll')
        if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) { return $false }
        $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($dll)
        return (($v.FileMajorPart -gt 14) -or (($v.FileMajorPart -eq 14) -and ($v.FileMinorPart -ge 40)))
    } catch {
        return $true
    }
}

function Install-VcRuntime {
    # Downloads and runs Microsoft's installer. Returns its exit code: 0 = installed,
    # 3010 = installed (finishes after a restart), 1638 = a newer version was
    # already installed, 1602 or 1223 = the Yes/No question was answered No,
    # 1618 = another installation is running; -1 = it did not download or start.
    $exe = [IO.Path]::Combine([IO.Path]::GetTempPath(), 'vc_redist.x64.exe')
    $downloaded = $false
    foreach ($url in $VcRedistUrls) {
        try {
            Write-Note ('Downloading the Microsoft Visual C++ Redistributable (about 25 MB) from ' + $url)
            Invoke-WebRequest -Uri $url -OutFile $exe -UseBasicParsing
            $downloaded = $true
            break
        } catch {
            Write-Note ('That download did not work: ' + $_.Exception.Message)
        }
    }
    if (-not $downloaded) { return -1 }
    Write-Note 'Installing it. Windows asks "Do you want to allow this app to make changes to your device?": click Yes.'
    $code = -1
    try {
        # /passive: a small progress window, no questions. The installer asks
        # Windows for administrator rights itself (the Yes/No prompt).
        $proc = Start-Process -FilePath $exe -ArgumentList '/install', '/passive', '/norestart' -Wait -PassThru
        if ($null -ne $proc.ExitCode) { $code = [int]$proc.ExitCode }
    } catch {
        Write-Note ('The installer did not run: ' + $_.Exception.Message)
    }
    Remove-Item -LiteralPath $exe -Force -ErrorAction SilentlyContinue
    return $code
}

function New-AppShortcut {
    param(
        [string]$Folder,
        [string]$Target
    )
    if (-not $Folder) { return $null }
    [IO.Directory]::CreateDirectory($Folder) | Out-Null
    $lnkPath = [IO.Path]::Combine($Folder, 'Spanish Practice.lnk')
    $shell = New-Object -ComObject WScript.Shell
    $lnk = $shell.CreateShortcut($lnkPath)
    $lnk.TargetPath = $Target
    $lnk.Arguments = '"' + $GuiPy + '"'
    $lnk.WorkingDirectory = $Repo
    if (Test-Path -LiteralPath $IconPath -PathType Leaf) { $lnk.IconLocation = $IconPath + ',0' }
    $lnk.Description = 'Spanish oral exam practice partner'
    $lnk.Save()
    return $lnkPath
}


try {
    Write-Host ''
    Write-Host 'Spanish Practice setup' -ForegroundColor Green
    Write-Host ('Folder: ' + $Repo)
    Write-Host 'The first time, this downloads about 1 GB and takes 5 to 20 minutes.'
    Write-Host 'Leave this window open until it says it is done.'

    # ---------------------------------------------------------------- 1
    Write-Step 'checking this computer...'
    foreach ($needed in @('requirements.lock', 'gui.py', 'tests')) {
        if (-not (Test-Path -LiteralPath ([IO.Path]::Combine($Repo, $needed)))) {
            Stop-Setup ('This folder is missing "' + $needed + '". If you opened the ZIP file directly, extract it first (right-click the ZIP > Extract All...), then run setup_windows.cmd from the extracted folder.')
        }
    }
    if (-not [Environment]::Is64BitOperatingSystem) {
        Stop-Setup 'This app needs 64-bit Windows 10 or 11, and this PC runs 32-bit Windows.'
    }
    $osVersion = [Environment]::OSVersion.Version
    if ($osVersion.Major -lt 10) {
        Write-Warn 'This app is made for Windows 10 or 11. Older Windows may not work.'
    }
    $arch = Get-NativeArch
    $PythonRequest = '3.12'
    if ($arch -eq 'ARM64') {
        # No Windows-on-ARM build of the speech scorer (ctranslate2): use x64 Python.
        $PythonRequest = 'cpython-3.12-windows-x86_64-none'
        Write-Note 'This PC has an ARM processor. The speech scorer has no ARM version for Windows,'
        Write-Note 'so setup installs the regular 64-bit (x64) Python, which Windows 11 runs through'
        Write-Note 'its built-in emulation. It works; it is just a little slower.'
        if ($osVersion.Build -lt 22000) {
            Write-Warn 'Windows 10 on ARM cannot run x64 programs. This app needs Windows 11 on an ARM PC.'
        }
    } elseif ($arch -ne 'AMD64') {
        Write-Warn ('Unknown processor type "' + $arch + '". Setup continues, but it may not work.')
    }
    if (Test-InOneDrive $Repo) {
        $suggest = [IO.Path]::Combine([Environment]::GetFolderPath([System.Environment+SpecialFolder]::UserProfile), 'spanish-oral')
        Write-Warn 'This folder is inside OneDrive. OneDrive keeps syncing the thousands of files'
        Write-Note '         setup creates (in .venv), which is slow and can break the app.'
        Write-Note ('         Better: move this whole folder to ' + $suggest)
        Write-Note '         (or any folder outside OneDrive) and run setup_windows.cmd there.'
        Write-Note '         Setup continues here anyway.'
    }
    try {
        $drive = New-Object -TypeName System.IO.DriveInfo -ArgumentList ([IO.Path]::GetPathRoot($Repo))
        $freeGB = [math]::Round($drive.AvailableFreeSpace / 1GB, 1)
        if ($freeGB -lt 3) {
            Write-Warn ('Only ' + $freeGB + ' GB free on this drive. Setup needs about 3 GB.')
        }
    } catch { }
    if ($env:KOKORO_MODELS) {
        Write-Note ('KOKORO_MODELS is set, so the app reads the voice models from ' + $env:KOKORO_MODELS + ', not models\.')
    }
    if ((Test-Path -LiteralPath $VenvDir) -and (Test-AppRunning)) {
        Stop-Setup 'Spanish Practice is open. Close its window, then run setup again.'
    }
    # Files from a downloaded ZIP are marked "from the internet"; unmark the
    # launchers in this folder so Windows stops warning about them.
    try {
        Get-ChildItem -LiteralPath $Repo -File -ErrorAction SilentlyContinue |
            Where-Object { $_.Extension -eq '.cmd' -or $_.Extension -eq '.ps1' } |
            Unblock-File -ErrorAction SilentlyContinue
    } catch { }
    Write-Note 'OK'

    # ---------------------------------------------------------------- 2
    Write-Step 'getting uv, the tool that installs Python...'
    $Uv = Find-Uv
    if (-not $Uv) {
        Write-Note 'uv is not installed yet. Installing it with the official installer from astral.sh...'
        $code = Install-Uv
        $Uv = Find-Uv
        if (-not $Uv) {
            Stop-Setup ('Installing uv did not work (error code ' + $code + '). Check the internet connection, then run setup again. More help: https://docs.astral.sh/uv/getting-started/installation/')
        }
    }
    Write-Note ('Using ' + $Uv)
    Invoke-Checked -FilePath $Uv -ArgumentList @('--version') -FailMessage ('uv does not run: ' + $Uv)

    # ---------------------------------------------------------------- 3
    Write-Step 'installing Python 3.12 and the app''s packages (about 150 MB)...'
    $fail = 'Installing Python 3.12 failed. Check the internet connection, then run setup again.'
    Invoke-Checked -FilePath $Uv -ArgumentList @('python', 'install', $PythonRequest) -FailMessage $fail
    # --allow-existing makes re-running safe; it repoints an existing .venv.
    $fail = 'Making the .venv folder failed. Close Spanish Practice if it is open, then run setup again. (If uv is old, update it with: uv self update)'
    Invoke-Checked -FilePath $Uv -ArgumentList @('venv', '--managed-python', '--allow-existing', '--python', $PythonRequest, '.venv') -FailMessage $fail
    $fail = 'Installing the packages failed. Check the internet connection, close Spanish Practice if it is open, then run setup again.'
    Invoke-Checked -FilePath $Uv -ArgumentList @('pip', 'install', '--python', '.venv\Scripts\python.exe', '-r', 'requirements.lock') -FailMessage $fail
    if (-not (Test-Path -LiteralPath $VenvPython -PathType Leaf)) {
        Stop-Setup ('Python was not found at ' + $VenvPython + ' after installing.')
    }
    $libsOk = Test-NativeLibraries
    $runtimeOk = Test-VcRuntimeCurrent
    if (-not ($libsOk -and $runtimeOk)) {
        if ($libsOk) {
            Write-Warn 'This PC has an old version of the Microsoft Visual C++ Redistributable, a free'
            Write-Note '         Microsoft component that many programs use. The app needs a newer one.'
        } else {
            Write-Warn 'Part of the app cannot start because this PC is missing the Microsoft Visual C++'
            Write-Note '         Redistributable, a free Microsoft component that many programs use.'
        }
        if ($env:CI) {
            if (-not $libsOk) { Test-NativeLibraries -ShowErrors | Out-Null }
            Stop-Setup 'The Visual C++ Redistributable is missing or old (not installing it automatically because CI is set).'
        }
        $vcCode = Install-VcRuntime
        $installed = @(0, 3010, 1638) -contains $vcCode
        $how = 'Run setup again with the internet connected and click Yes when Windows asks, or install it yourself from ' + $VcRedistUrls[0]
        if ($vcCode -eq 1618) {
            $how = 'Another installation is running on this PC (often Windows Update). Wait until it is done, or restart the PC, then run setup again.'
        }
        if (-not $installed) {
            Write-Warn ('The Visual C++ Redistributable was not installed (code ' + $vcCode + ').')
        }
        if (-not (Test-NativeLibraries -ShowErrors)) {
            if (-not $installed) { Stop-Setup ('The Visual C++ Redistributable is needed and was not installed. ' + $how) }
            Stop-Setup ('The app''s packages still cannot load (see the error above). Restart the PC and run setup again. If that does not help, install the Visual C++ Redistributable yourself from ' + $VcRedistUrls[0])
        }
        if (Test-VcRuntimeCurrent) {
            Write-Note 'The Visual C++ Redistributable is up to date now.'
        } elseif ($installed) {
            Write-Warn 'The Visual C++ Redistributable update finishes after a restart.'
            $Problems.Add('Restart the PC before you use the app, so the Visual C++ Redistributable update can finish.')
        } else {
            $Problems.Add('The Visual C++ Redistributable on this PC is old, so the app may crash. ' + $how)
        }
    }
    Write-Note 'OK'

    # ---------------------------------------------------------------- 4
    Write-Step 'downloading the voice models for your partner (about 340 MB)...'
    [IO.Directory]::CreateDirectory($ModelsDir) | Out-Null
    foreach ($f in $KokoroFiles) {
        $dest = [IO.Path]::Combine($ModelsDir, $f.Name)
        $part = $dest + '.part'
        if (Test-Path -LiteralPath $dest -PathType Leaf) {
            if ((Get-Sha256 $dest) -eq $f.Sha256) {
                Write-Note ($f.Name + ' is already here (checked).')
                continue
            }
            Write-Note ($f.Name + ' is incomplete or damaged; downloading it again.')
        }
        if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Force }
        Write-Note ('Downloading ' + $f.Name + '... (no progress bar: this can take a few minutes)')
        # Relative OutFile: Windows PowerShell 5.1 treats [ ] in -OutFile as wildcards.
        Get-Download -Url ($KokoroBase + '/' + $f.Name) -OutFile ('models\' + $f.Name + '.part')
        if ((Get-Sha256 $part) -ne $f.Sha256) {
            Remove-Item -LiteralPath $part -Force -ErrorAction SilentlyContinue
            Stop-Setup ('The download of ' + $f.Name + ' is damaged (its SHA-256 checksum does not match), so it was deleted. Run setup again.')
        }
        if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Force }
        [IO.File]::Move($part, $dest)
        Write-Note ($f.Name + ' OK')
    }

    # ---------------------------------------------------------------- 5
    Write-Step 'downloading the Whisper speech model that scores what you say (about 470 MB, only the first time)...'
    $code = Invoke-Native -FilePath $VenvPython -ArgumentList @('-c', "from faster_whisper import WhisperModel; WhisperModel('small', device='cpu', compute_type='int8')")
    if ($code -eq 0) {
        Write-Note 'OK'
    } else {
        Write-Warn 'The speech model did not download. The app tries again the first time you practice.'
        $Problems.Add('The Whisper speech model did not download (error code ' + $code + '). Run setup again later.')
    }

    # ---------------------------------------------------------------- 6
    if ($RunTests) {
        Write-Step 'checking that everything works (unit tests, about a minute)...'
        Write-Note 'If Windows asks whether Python may use the microphone, click Yes / Allow.'
        $code = Invoke-Native -FilePath $VenvPython -ArgumentList @('-m', 'unittest', 'discover', '-s', 'tests')
        if ($code -eq 0) {
            Write-Note 'All tests passed.'
        } else {
            Write-Warn 'Some tests failed (see above). The app may still work: try it.'
            $Problems.Add('Some unit tests failed (error code ' + $code + ').')
        }
    }

    # ---------------------------------------------------------------- 7
    if (-not $NoShortcuts) {
        Write-Step 'making the "Spanish Practice" shortcuts...'
        $target = $VenvPythonw
        if (-not (Test-Path -LiteralPath $target -PathType Leaf)) {
            Write-Warn 'pythonw.exe is missing, so the shortcut uses python.exe (a black window opens too).'
            $target = $VenvPython
        }
        $places = @(
            @{ Label = 'Desktop'; Folder = [Environment]::GetFolderPath([System.Environment+SpecialFolder]::Desktop) },
            @{ Label = 'Start menu'; Folder = [Environment]::GetFolderPath([System.Environment+SpecialFolder]::Programs) }
        )
        foreach ($place in $places) {
            try {
                $made = New-AppShortcut -Folder $place.Folder -Target $target
                if ($made) {
                    Write-Note ($place.Label + ': ' + $made)
                } else {
                    Write-Warn ('Windows did not say where the ' + $place.Label + ' folder is, so there is no shortcut there.')
                }
            } catch {
                Write-Warn ('Could not make the ' + $place.Label + ' shortcut: ' + $_.Exception.Message)
                $Problems.Add('The ' + $place.Label + ' shortcut could not be made.')
            }
        }
    }
} catch {
    Write-Host ''
    if ($script:StopMessage) {
        Write-Host ('Setup stopped: ' + $script:StopMessage) -ForegroundColor Red
    } else {
        Write-Host ('Setup stopped because of an unexpected error: ' + $_.Exception.Message) -ForegroundColor Red
        Write-Host ('(setup_windows.ps1, line ' + $_.InvocationInfo.ScriptLineNumber + ')')
    }
    Write-Host 'Running setup again is safe: double-click setup_windows.cmd.'
    exit 1
}

Write-Host ''
Write-Host '------------------------------------------------------------------'
if ($Problems.Count -eq 0) {
    Write-Host 'Done. Spanish Practice is installed.' -ForegroundColor Green
} else {
    Write-Host 'Setup finished, but with problems:' -ForegroundColor Yellow
    foreach ($p in $Problems) { Write-Host ('  - ' + $p) -ForegroundColor Yellow }
}
Write-Host ''
if ($NoShortcuts) {
    Write-Host 'To open it: in this folder run  .venv\Scripts\pythonw.exe gui.py'
    Write-Host '(or run setup again without -NoShortcuts to get a Desktop shortcut).'
} else {
    Write-Host 'To open it: double-click "Spanish Practice" on your Desktop, or find it in the Start menu.'
}
Write-Host 'In the window, choose who you are under "You are" in the sidebar (Trip is A, Owen is B),'
Write-Host 'then press "Start conversation".'
Write-Host ''
Write-Host 'Microphone: the first time, Windows may ask whether Python may use the microphone: allow it.'
Write-Host 'If the app hears nothing, open Settings > Privacy & security > Microphone and turn on'
Write-Host '"Microphone access" and "Let desktop apps access your microphone".'
Write-Host '(Quick way there: press Windows+R, type  ms-settings:privacy-microphone  and press Enter.)'
Write-Host ''
Write-Host 'To update later: get the newer copy of this folder and double-click setup_windows.cmd again.'

if ($Problems.Count -gt 0) { exit 2 }
exit 0
