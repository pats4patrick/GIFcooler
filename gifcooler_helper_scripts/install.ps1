# Does the installing. The setup window (setup_window.ps1) asks the questions and runs this hidden,
# showing the lines below. Lines starting with ## are read by the window.
param(
    [ValidateSet("Everyone", "JustMe")][string]$Mode = "Everyone",
    [switch]$DesktopIcon
)

$ErrorActionPreference = "Stop"

# anything not handled below
trap {
    if ($staging -and (Test-Path -LiteralPath $staging)) { Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction Continue }
    Write-Host "##FAIL $($_.Exception.Message)"
    Write-Host "##HINT Restart the PC and run setup again. If it keeps happening, check your antivirus."
    exit 1
}

. (Join-Path $PSScriptRoot "common.ps1")
. Set-InstallMode ($Mode -eq "JustMe")

if (-not $perUser -and -not (Test-Admin)) { throw "Installing for everyone needs administrator permission." }
if ($perUser -and (Test-Installed $allUsersDir)) { throw "GIFcooler is already installed for everyone, so you have it too." }
if (-not $perUser -and (Test-Installed $justMeDir)) { throw "Uninstall your own copy of GIFcooler first (Settings > Apps > GIFcooler (just me))." }

function Assert-LastCommand($what) {
    if ($LASTEXITCODE -ne 0) { throw "$what failed. The messages above say why." }
}

function Test-Internet {
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $null = Invoke-WebRequest -Uri "https://pypi.org/simple/hidapi/" -UseBasicParsing -TimeoutSec 20
        return $true
    } catch {
        return $false
    }
}

# GIFcooler runs on its own private copy of Python inside its folder, so nothing done to any other
# Python on this PC can break it. It is the official 64-bit one from the Python Software Foundation,
# downloaded from nuget.org (Microsoft's package site). To move to a newer Python, change this number.
$pythonBranch = "3.14"

# Downloads that Python into $staging, checks it, and returns the folder that holds python.exe
function Get-PrivatePython($staging) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    # drawing the progress bar makes downloads very slow
    $ProgressPreference = "SilentlyContinue"
    $feed = "https://api.nuget.org/v3-flatcontainer/python"
    $versions = (Invoke-RestMethod -Uri "$feed/index.json" -UseBasicParsing -TimeoutSec 30).versions
    $pattern = "^" + [regex]::Escape($pythonBranch) + "\.\d+$"
    $newest = $versions | Where-Object { $_ -match $pattern } | Sort-Object { [version]$_ } | Select-Object -Last 1
    if (-not $newest) { throw "The Python download site has no version $pythonBranch." }

    Write-Host "Downloading Python $newest (a private copy, just for GIFcooler)"
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    $null = New-Item -ItemType Directory -Path $staging -Force
    Invoke-WebRequest -Uri "$feed/$newest/python.$newest.nupkg" -OutFile "$staging\python.zip" -UseBasicParsing -TimeoutSec 900

    Write-Host "Unpacking and checking it"
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory("$staging\python.zip", "$staging\unpacked")
    $folder = "$staging\unpacked\tools"
    foreach ($exe in "python.exe", "pythonw.exe") {
        $signature = Get-AuthenticodeSignature -LiteralPath "$folder\$exe"
        if ($signature.Status -ne "Valid" -or $signature.SignerCertificate.Subject -notmatch "Python Software Foundation") {
            throw "The downloaded Python is not signed by the Python Software Foundation ($exe, $($signature.Status)), so it was not used."
        }
    }
    return $folder
}

# Downloads the app's parts with this Python and sets $script:partsOk
function Install-Parts($python) {
    # other programs print notes as "errors"; their exit codes are checked instead
    $ErrorActionPreference = "Continue"
    $script:partsOk = $false
    $venvPython = "$installDir\.venv\Scripts\python.exe"
    & $python -I -m venv --clear "$installDir\.venv"
    if ($LASTEXITCODE -ne 0) { return }
    & $venvPython -I -m pip install --no-cache-dir --disable-pip-version-check "--only-binary=:all:" --progress-bar off -r "$installDir\gifcooler_helper_scripts\requirements.txt"
    if ($LASTEXITCODE -ne 0) { return }
    & $venvPython -I -c "import subprocess, sys, hid, PIL, pystray, pillow_heif, imageio_ffmpeg; sys.exit(subprocess.call([imageio_ffmpeg.get_ffmpeg_exe(), '-version'], stdout=subprocess.DEVNULL))"
    if ($LASTEXITCODE -ne 0) { return }
    # normal users cannot write here, so compile the app now
    & $venvPython -I -m compileall -q "$installDir\gifcooler_helper_scripts" "$installDir\display_type"
    $script:partsOk = $LASTEXITCODE -eq 0
}

# Any user can create folders in ProgramData, so one may be there before this install.
# Only keep a real folder that an administrator owns.
function Initialize-DataFolder {
    if (Test-Path -LiteralPath $dataDir) {
        $item = Get-Item -LiteralPath $dataDir -Force
        $trusted = $item.PSIsContainer -and -not ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)
        if ($trusted) {
            $owner = (Get-Acl -LiteralPath $dataDir).GetOwner([Security.Principal.SecurityIdentifier]).Value
            $trusted = $owner -in "S-1-5-32-544", "S-1-5-18"
        }
        if ($trusted) { return }
        $newName = "$appName.old-" + (Get-Date -Format "yyyyMMdd-HHmmss")
        Rename-Item -LiteralPath $dataDir -NewName $newName
        Write-Host "A data folder that this installer did not make was already there."
        Write-Host "For safety it was renamed to $env:ProgramData\$newName"
    }
    $null = New-Item -ItemType Directory -Path $dataDir
    try {
        # owned by Administrators; all users and the screen player can change what is inside
        $ErrorActionPreference = "Continue"
        & icacls.exe $dataDir /setowner "*S-1-5-32-544"
        Assert-LastCommand "Setting the owner of the data folder"
        & icacls.exe $dataDir /grant "*S-1-5-32-545:(OI)(CI)M" "*S-1-5-19:(OI)(CI)M"
        Assert-LastCommand "Sharing the data folder"
    } catch {
        Remove-Item -LiteralPath $dataDir -Force
        throw
    }
}

# gif_gallery sits in the main folder. Everyone may add to it; the rest of the folder stays locked.
function Initialize-Gallery($source) {
    $gallery = "$installDir\gif_gallery"
    # anyone can change this folder, so never follow it if it was swapped for a link
    if ((Test-Path -LiteralPath $gallery) -and ((Get-Item -LiteralPath $gallery -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        & cmd.exe /d /c rmdir $gallery
    }
    $null = New-Item -ItemType Directory -Path $gallery -Force
    if (-not $perUser) {
        $ErrorActionPreference = "Continue"
        & icacls.exe $gallery /grant "*S-1-5-32-545:(OI)(CI)M"
        Assert-LastCommand "Sharing gif_gallery"
        $ErrorActionPreference = "Stop"
    }
    $note = Join-Path $source "gif_gallery\what goes here.txt"
    if ((Test-Path -LiteralPath $note) -and -not (Test-Path -LiteralPath "$gallery\what goes here.txt")) {
        Copy-Item -LiteralPath $note -Destination $gallery
    }
    # GIFs an earlier version kept in the data folder
    $old = "$dataDir\output"
    if ((Test-Path -LiteralPath $old) -and -not ((Get-Item -LiteralPath $old -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        foreach ($file in Get-ChildItem -LiteralPath $old -File -Force) {
            if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
            if (-not (Test-Path -LiteralPath (Join-Path $gallery $file.Name))) {
                Copy-Item -LiteralPath $file.FullName -Destination $gallery
                Remove-Item -LiteralPath $file.FullName -Force
            }
        }
    }
}

# what to tell the person if the current step fails
$whatToDo = "Restart the PC and run setup again. If it keeps happening, check your antivirus."

try {
    $source = Split-Path -Parent $PSScriptRoot
    if ($source.TrimEnd("\") -eq $installDir) { throw "Run setup from the downloaded folder, not from $installDir" }
    $items = "display_type", "gifcooler_helper_scripts"
    foreach ($item in $items) {
        if (-not (Test-Path -LiteralPath (Join-Path $source $item))) {
            $whatToDo = "Right-click the zip, choose Extract All, and run install_click_here_setup.bat from the new folder. If a file is still missing, your antivirus may have removed it."
            throw "'$item' is missing."
        }
    }

    Write-Host "##STEP Checking your PC"
    if (-not (Test-Internet)) {
        $whatToDo = "Connect to the internet, turn off any VPN, then run setup again."
        throw "Cannot reach the internet, which is needed to download the parts."
    }
    $screenFound = Test-ScreenPresent
    $hasVendor = Test-VendorSoftware
    Write-Host "##STEP Downloading Python"
    $whatToDo = "Check your internet connection and turn off any VPN, then run setup again. If it still fails, your antivirus may be blocking the download."
    # inside the install folder, where only the person installing (or an administrator) can write
    $staging = "$installDir\download"
    $newPython = Get-PrivatePython $staging

    Write-Host "##STEP Copying GIFcooler"
    Write-Host "To $installDir"
    if (-not $perUser) { Write-Host "    This is outside every user's folder, so the screen works for all users." }
    $whatToDo = "Close GIFcooler for every user (or restart the PC), then run setup again. Your antivirus may also be blocking the copy."
    Stop-GifProcesses
    $null = New-Item -ItemType Directory -Path $installDir -Force
    foreach ($item in $items) {
        $target = Join-Path $installDir $item
        if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
        Copy-Item -LiteralPath (Join-Path $source $item) -Destination $target -Recurse
    }
    # swapped in now that nothing is running from the old one
    if (Test-Path -LiteralPath "$installDir\python") { Remove-Item -LiteralPath "$installDir\python" -Recurse -Force }
    Move-Item -LiteralPath $newPython -Destination "$installDir\python"
    Remove-Item -LiteralPath $staging -Recurse -Force
    # folders an earlier version used
    foreach ($old in "app", "assets", "setup") {
        $target = Join-Path $installDir $old
        if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
    }
    if ($perUser) {
        # tells the app to keep GIFs and settings in your own folder
        Set-Content -LiteralPath (Join-Path $installDir "just_me.txt") -Value "Installed for one account."
    }

    # listed in Windows and in the Start menu from here on, so it can always be removed
    $uninstallArguments = "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$installDir\gifcooler_helper_scripts\uninstall.ps1`""
    $null = New-Item -Path $appsKey -Force
    $entry = @{
        DisplayName = if ($perUser) { "$appName (just me)" } else { $appName }
        DisplayIcon = "$installDir\gifcooler_helper_scripts\icon.ico"
        UninstallString = "`"$consoleHost`" `"$powershellExe`" $uninstallArguments"
        InstallLocation = $installDir
        Publisher = "$appName contributors"
    }
    foreach ($name in $entry.Keys) {
        $null = New-ItemProperty -Path $appsKey -Name $name -Value $entry[$name] -PropertyType String -Force
    }
    foreach ($name in "NoModify", "NoRepair") {
        $null = New-ItemProperty -Path $appsKey -Name $name -Value 1 -PropertyType DWord -Force
    }
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut($uninstallLink)
    $link.TargetPath = $consoleHost
    $link.Arguments = "`"$powershellExe`" $uninstallArguments"
    $link.WorkingDirectory = $env:SystemRoot
    $link.IconLocation = "$installDir\gifcooler_helper_scripts\icon.ico"
    $link.Save()

    Write-Host "##STEP Downloading the add-ons GIFcooler needs (the longest step)"
    $whatToDo = "Check your internet connection and turn off any VPN, then run setup again. If it still fails, your antivirus may be blocking the download."
    Install-Parts "$installDir\python\python.exe"
    if (-not $script:partsOk) { throw "Setting up the parts failed. The messages above say why." }

    Write-Host "##STEP Making the folder for your GIFs"
    $whatToDo = "Restart the PC and run setup again."
    if ($perUser) {
        $null = New-Item -ItemType Directory -Path $dataDir -Force
    } else {
        Initialize-DataFolder
    }
    Initialize-Gallery $source

    $stillOn = @()
    if ($hasVendor -and $screenFound) {
        Write-Host "##STEP Turning off $vendorName"
        $whatToDo = "Close $vendorName from the icons near the clock, restart the PC, and run setup again."
        Get-Process | Where-Object { $_.Name -match $vendorPattern } | Stop-Process -Force -ErrorAction SilentlyContinue
        foreach ($vendorTask in $vendorTasks) {
            try {
                $null = Get-ScheduledTask -TaskName $vendorTask -ErrorAction SilentlyContinue | Disable-ScheduledTask -ErrorAction Stop
            } catch {
                # only an administrator may be allowed to; "for everyone" must not carry on past that
                if (-not $perUser) { throw }
                $stillOn += $vendorName
            }
        }
    }

    Write-Host "##STEP Setting up the screen to start by itself"
    $whatToDo = "Restart the PC and run setup again. On a work or school PC, a policy may block this."
    $pythonw = "$installDir\.venv\Scripts\pythonw.exe"
    if ($perUser) {
        # an older copy may have left a task that would fight for the screen
        try {
            $null = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue | Disable-ScheduledTask -ErrorAction Stop
        } catch {
            $stillOn += "An older GIF screen task"
        }
        $link = $shell.CreateShortcut($playerLink)
        $link.TargetPath = $pythonw
        $link.Arguments = "-m gifcooler_helper_scripts.runner"
        $link.WorkingDirectory = $installDir
        $link.Save()
    } else {
        $action = New-ScheduledTaskAction -Execute $pythonw -Argument "-m gifcooler_helper_scripts.runner" -WorkingDirectory $installDir
        $triggers = @((New-ScheduledTaskTrigger -AtStartup), (New-ScheduledTaskTrigger -AtLogOn))
        # S-1-5-19 is LOCAL SERVICE: a built-in account with very few rights, not tied to any user
        $principal = New-ScheduledTaskPrincipal -UserId "S-1-5-19" -LogonType ServiceAccount -RunLevel Limited
        $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
        $null = Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Force -ErrorAction Stop
    }

    Write-Host "##STEP Creating the icons"
    $appLinks = @($menuLink)
    if ($DesktopIcon) {
        $appLinks += $desktopLink
    } elseif (Test-Path -LiteralPath $desktopLink) {
        Remove-Item -LiteralPath $desktopLink -Force
    }
    foreach ($path in $appLinks + $trayLink) {
        $link = $shell.CreateShortcut($path)
        $link.TargetPath = $pythonw
        $link.Arguments = if ($path -eq $trayLink) { "-m gifcooler_helper_scripts.tray" } else { "-m gifcooler_helper_scripts.server" }
        $link.WorkingDirectory = $installDir
        $link.IconLocation = "$installDir\gifcooler_helper_scripts\icon.ico"
        $link.Save()
    }

    if ($perUser) {
        Start-Process explorer.exe -ArgumentList "`"$playerLink`""
        Start-Sleep -Seconds 5
        $running = [bool](Get-CimInstance Win32_Process | Where-Object { $_.Name -like "python*" -and $_.CommandLine -match "gifcooler_helper_scripts\.runner" })
    } else {
        Start-ScheduledTask -TaskName $taskName -ErrorAction Stop
        Start-Sleep -Seconds 5
        $running = (Get-ScheduledTask -TaskName $taskName -ErrorAction Stop).State -eq "Running"
    }
    # through Explorer, so it runs as you and not as administrator
    Start-Process explorer.exe -ArgumentList "`"$trayLink`""

    if (-not $running) {
        Write-Host "##WARN The screen player did not stay running. Restart the PC. If it still fails, see $dataDir\logs\runner.log"
    }
    if (-not $screenFound) {
        Write-Host "##WARN Your screen was not found. Plug it in, then run setup again."
    }
    foreach ($thing in $stillOn | Select-Object -Unique) {
        Write-Host "##WARN $thing could not be turned off without admin rights. Turn it off in Task Manager > Startup apps, then restart."
    }
    if ($hasVendor -and $screenFound -and ((Get-Process | Where-Object { $_.Name -match $vendorPattern }) -or (Test-VendorStartupEntry))) {
        Write-Host "##WARN $vendorName may still start and take over the screen. Turn it off in Task Manager > Startup apps, then restart."
    }
    if (-not $perUser) {
        # their own copy stays quiet while this one is installed, but they should know
        $others = @(Get-ChildItem -LiteralPath "$env:SystemDrive\Users" -Directory -ErrorAction SilentlyContinue |
            Where-Object { Test-Path -LiteralPath "$($_.FullName)\AppData\Local\Programs\$appName\just_me.txt" -ErrorAction SilentlyContinue } |
            ForEach-Object { $_.Name })
        if ($others) {
            Write-Host "##WARN These accounts have their own copy, which will no longer be used: $($others -join ', '). They can uninstall it from Settings > Apps."
        }
    }
    Write-Host "##DONE"
    exit 0
} catch {
    Write-Host "##FAIL $($_.Exception.Message)"
    Write-Host "##HINT $whatToDo"
    exit 1
}
