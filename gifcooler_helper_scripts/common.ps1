# Names and helpers shared by install.ps1 and uninstall.ps1
$appName = "GIFcooler"
$allUsersDir = Join-Path $env:ProgramFiles $appName
$justMeDir = Join-Path $env:LOCALAPPDATA "Programs\$appName"
$taskName = "CPU GIF Screen"

# Every place that differs between "everyone on this PC" and "just me".
# Run it with a dot (. Set-InstallMode $true) so the names are set for the caller.
function Set-InstallMode($justMe) {
    $perUser = [bool]$justMe
    if ($perUser) {
        $installDir = $justMeDir
        $dataDir = Join-Path $env:LOCALAPPDATA $appName
        $desktop, $programs, $startup = "Desktop", "Programs", "Startup"
        $hive = "HKCU:"
    } else {
        $installDir = $allUsersDir
        $dataDir = Join-Path $env:ProgramData $appName
        $desktop, $programs, $startup = "CommonDesktopDirectory", "CommonPrograms", "CommonStartup"
        $hive = "HKLM:"
    }
    $desktopLink = Join-Path ([Environment]::GetFolderPath($desktop)) "$appName.lnk"
    $menuLink = Join-Path ([Environment]::GetFolderPath($programs)) "$appName.lnk"
    $uninstallLink = Join-Path ([Environment]::GetFolderPath($programs)) "Uninstall $appName.lnk"
    # starts the icon next to the clock at sign-in
    $trayLink = Join-Path ([Environment]::GetFolderPath($startup)) "$appName status icon.lnk"
    # "just me" starts the screen player from here; "everyone" uses a scheduled task
    $playerLink = Join-Path ([Environment]::GetFolderPath($startup)) "$appName screen player.lnk"
    # the entry in Settings > Apps > Installed apps
    $appsKey = "$hive\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\$appName"
}
. Set-InstallMode $false
$powershellExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
# the classic console host: it can be kept hidden, so no black window shows
$consoleHost = "$env:SystemRoot\System32\conhost.exe"
# The USB id and maker's software of each screen, read from the files in display_type
function Read-Drivers {
    $folder = Join-Path (Split-Path -Parent $PSScriptRoot) "display_type"
    if (-not (Test-Path -LiteralPath $folder)) { return }
    # the normal screen first: it is the one assumed when none is plugged in
    $order = @{ Expression = { $_.BaseName -ne "df_cooler_320" } }, "Name"
    $files = Get-ChildItem -LiteralPath $folder -Filter "*.py" | Where-Object { $_.Name -notlike "_*" } | Sort-Object $order
    foreach ($file in $files) {
        $facts = @{}
        foreach ($line in Get-Content -LiteralPath $file.FullName) {
            if ($line -match '^(VENDOR_ID|PRODUCT_ID|MAKER_APP\w*) = (.+)$') {
                $name = $matches[1]
                $facts[$name] = $matches[2] | ConvertFrom-Json
            }
        }
        $facts
    }
}

function Select-Driver($driver) {
    $script:vendorName = if ($driver.MAKER_APP) { $driver.MAKER_APP } else { "The screen maker's software" }
    # "(?!)" matches nothing. An empty pattern would match every program on the PC.
    $script:vendorPattern = if ($driver.MAKER_APP_PATTERN) { $driver.MAKER_APP_PATTERN } else { "(?!)" }
    $script:vendorTasks = @($driver.MAKER_APP_TASKS | Where-Object { $_ })
}

$drivers = @(Read-Drivers)
Select-Driver $drivers[0]

function Test-Admin {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    return ([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

# True if a screen GIFcooler knows is plugged in. Its maker's software is then the one looked for.
function Test-ScreenPresent {
    $devices = @(Get-CimInstance Win32_PnPEntity)
    foreach ($driver in $drivers) {
        $screenId = "VID_{0:X4}&PID_{1:X4}" -f [int]$driver.VENDOR_ID, [int]$driver.PRODUCT_ID
        if ($devices | Where-Object { $_.PNPDeviceID -like "*$screenId*" }) {
            Select-Driver $driver
            return $true
        }
    }
    return $false
}

# A finished install, not one that stopped half way
function Test-Installed($folder) {
    return ((Test-Path -LiteralPath "$folder\gifcooler_helper_scripts") -or (Test-Path -LiteralPath "$folder\app")) -and (Test-Path -LiteralPath "$folder\.venv\Scripts\pythonw.exe")
}

# Is the screen maker's software on this PC (running, starting by itself, or installed)?
function Test-VendorSoftware {
    if (Get-Process | Where-Object { $_.Name -match $vendorPattern }) { return $true }
    foreach ($vendorTask in $vendorTasks) {
        if (Get-ScheduledTask -TaskName $vendorTask -ErrorAction SilentlyContinue) { return $true }
    }
    $keys = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*", "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*", "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"
    try {
        $installed = Get-ItemProperty -Path $keys -ErrorAction SilentlyContinue | Where-Object { $_.DisplayName -match $vendorPattern }
    } catch {
        $installed = $null
    }
    return [bool]$installed -or (Test-VendorStartupEntry)
}

# Ways of starting with Windows that this installer does not turn off
function Test-VendorStartupEntry {
    $keys = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run", "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run", "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
    foreach ($key in $keys) {
        $item = Get-Item -Path $key -ErrorAction SilentlyContinue
        if (-not $item) { continue }
        foreach ($name in $item.GetValueNames()) {
            if ("$name $($item.GetValue($name))" -match $vendorPattern) { return $true }
        }
    }
    foreach ($folder in "Startup", "CommonStartup") {
        $path = [Environment]::GetFolderPath($folder)
        if (Get-ChildItem -LiteralPath $path -ErrorAction SilentlyContinue | Where-Object { $_.Name -match $vendorPattern }) { return $true }
    }
    return $false
}

# A message box. Returns the button that was clicked, for example "Yes".
function Show-Message($text, $buttons = "OK", $icon = "Information", $default = "Button1") {
    Add-Type -AssemblyName System.Windows.Forms
    # an invisible window on top, so the box cannot hide behind other windows
    $owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
    try {
        return [System.Windows.Forms.MessageBox]::Show($owner, $text, $appName, $buttons, $icon, $default).ToString()
    } finally {
        $owner.Dispose()
    }
}

# Stops the screen player, the clock icon and any open editor, for every user
function Stop-GifProcesses {
    if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    }
    Get-CimInstance Win32_Process |
        Where-Object {
            ($_.Name -like "python*" -and $_.CommandLine -match "-m\s+(gifcooler_helper_scripts\.(runner|server|tray)|app\.(screen\.runner|studio\.server|tray))|screen_runner\.py") -or
            ($_.ExecutablePath -and $_.ExecutablePath.StartsWith("$installDir\", [StringComparison]::OrdinalIgnoreCase))
        } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    # give Windows a moment to let go of the files
    Start-Sleep -Seconds 2
}
