# The setup window. Asks the questions, then runs install.ps1 hidden and shows how far it is.
param([switch]$Check, [switch]$Elevated, [switch]$DesktopIcon, [string]$SetupExe)

# the .bat runs this first, to find out whether Windows lets the script run
if ($Check) { exit 42 }

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
Add-Type -AssemblyName "System.Windows.Forms", "System.Drawing";
[System.Windows.Forms.Application]::EnableVisualStyles()

trap {
    $null = Show-Message "Setup could not start: $($_.Exception.Message)`n`nRestart the PC and try again." "OK" "Error"
    exit 1
}

$sourceDir = Split-Path -Parent $PSScriptRoot
$enginePath = Join-Path $PSScriptRoot "install.ps1"
$logPath = Join-Path ([IO.Path]::GetTempPath()) "GIFcooler-setup.log"
# do not hold the downloaded folder open, so it can be removed at the end
[Environment]::CurrentDirectory = $env:SystemRoot
Set-Location $env:SystemRoot

$hasAllUsers = Test-Installed $allUsersDir
$hasJustMe = Test-Installed $justMeDir
$startedAsAdmin = Test-Admin
$script:justMe = $false
$script:process = $null
$script:succeeded = $false
$script:screenMissing = $false
$script:canRemove = $false

# ---------------- building blocks
function Add-Control($parent, $type, $x, $y, $width, $height, $text) {
    $control = New-Object "System.Windows.Forms.$type"
    $control.SetBounds($x, $y, $width, $height)
    if ($text) { $control.Text = $text }
    $parent.Controls.Add($control)
    return $control
}

function Add-Title($page, $text) {
    $label = Add-Control $page "Label" 24 16 510 32 $text
    $label.Font = New-Object System.Drawing.Font("Segoe UI", 15, [System.Drawing.FontStyle]::Bold)
}

$form = New-Object System.Windows.Forms.Form
$form.Text = "GIFcooler Setup"
$form.ClientSize = New-Object System.Drawing.Size(560, 520)
$form.FormBorderStyle = "FixedDialog"
$form.MaximizeBox = $false
$form.StartPosition = "CenterScreen"
$form.Font = New-Object System.Drawing.Font("Segoe UI", 9.5)
$form.BackColor = [System.Drawing.Color]::White
$iconPath = Join-Path $PSScriptRoot "icon.ico"
if (Test-Path -LiteralPath $iconPath) { $form.Icon = New-Object System.Drawing.Icon($iconPath) }

$pages = @{}
foreach ($name in "welcome", "progress", "done") {
    $page = Add-Control $form "Panel" 0 0 560 465
    $page.Visible = $false
    $pages[$name] = $page
}
$nextButton = Add-Control $form "Button" 340 474 96 32 "Install"
$cancelButton = Add-Control $form "Button" 444 474 96 32 "Cancel"
$form.AcceptButton = $nextButton

function Show-Page($name) {
    foreach ($key in $pages.Keys) { $pages[$key].Visible = $key -eq $name }
    $script:pageName = $name
    $nextButton.Visible = $name -ne "progress"
    $cancelButton.Visible = $name -eq "welcome"
    $nextButton.Enabled = $true
    if ($name -eq "done") { $nextButton.Text = "Finish" } else { $nextButton.Text = "Install" }
    if ($name -eq "welcome" -and $script:screenMissing) { $nextButton.Enabled = $screenBox.Checked }
}

# ---------------- page 1: what gets installed, and for whom
$page = $pages["welcome"]
Add-Title $page "Install GIFcooler"
$null = Add-Control $page "Label" 26 52 510 22 "Plays your own GIFs on your CPU cooler screen."
$label = Add-Control $page "Label" 26 82 510 22 "This is everything setup adds to your PC:"
$label.Font = New-Object System.Drawing.Font("Segoe UI", 9.5, [System.Drawing.FontStyle]::Bold)
$null = Add-Control $page "Label" 34 106 500 112 ("- GIFcooler itself, a Start menu entry and an icon near the clock`n" +
    "- Its own private copy of Python (free, from the Python Software Foundation)`n" +
    "- Free add-ons from the Python library: hidapi (USB), Pillow,`n" +
    "   pillow-heif and ffmpeg (pictures and video), pystray (clock icon)`n" +
    "- A startup entry, so your screen plays by itself")
$null = Add-Control $page "Label" 26 222 510 22 "No ads. GIFcooler uploads nothing. Uninstall any time from Settings > Apps."

$group = Add-Control $page "GroupBox" 26 250 508 104 "Who is it for?"
$everyoneChoice = Add-Control $group "RadioButton" 14 22 480 22 "Everyone on this PC (recommended)"
$null = Add-Control $group "Label" 32 43 460 18 "Windows will ask for administrator permission."
$justMeChoice = Add-Control $group "RadioButton" 14 64 480 22 "Just me (no administrator needed)"
$null = Add-Control $group "Label" 32 84 460 18 "The screen starts after you sign in."
$everyoneChoice.Checked = $true
if ($startedAsAdmin) {
    $justMeChoice.Enabled = $false
    $justMeChoice.Text = "Just me (close setup and open it without 'Run as administrator')"
} elseif ($hasAllUsers) {
    $justMeChoice.Enabled = $false
    $justMeChoice.Text = "Just me (already installed for everyone)"
} elseif ($hasJustMe) {
    $justMeChoice.Checked = $true
}

$desktopBox = Add-Control $page "CheckBox" 28 362 300 22 "Add a Desktop icon"
$desktopBox.Checked = $true
$vendorLabel = Add-Control $page "Label" 26 388 510 40 ""
$vendorLabel.ForeColor = [System.Drawing.Color]::DarkOrange
$vendorLabel.Visible = $false
$screenBox = Add-Control $page "CheckBox" 28 432 510 24 "Your screen was not found (check its USB cable). Install anyway"
$screenBox.ForeColor = [System.Drawing.Color]::Firebrick
$screenBox.Visible = $false
$screenBox.Add_CheckedChanged({ $nextButton.Enabled = $screenBox.Checked })

$screenFound = $true
try {
    $screenFound = Test-ScreenPresent
    $script:screenMissing = -not $screenFound
    $screenBox.Visible = $script:screenMissing
    $vendorLabel.Text = "$vendorName (the screen maker's software) will be closed and stopped from starting with Windows. Uninstall turns it back on."
    $vendorLabel.Visible = $screenFound -and (Test-VendorSoftware)
} catch {
    # only used for these two notes; the installer checks again
}

# ---------------- page 2: progress
$page = $pages["progress"]
Add-Title $page "Installing..."
$stepLabel = Add-Control $page "Label" 26 66 508 40 "Starting"
$bar = Add-Control $page "ProgressBar" 28 112 504 20
$bar.Style = "Marquee"
$null = Add-Control $page "Label" 26 140 508 40 "This can take several minutes. You can leave this window open and wait."
$detailsBox = Add-Control $page "CheckBox" 28 190 200 24 "Show details"
$details = Add-Control $page "TextBox" 28 218 504 236
$details.Multiline = $true
$details.ReadOnly = $true
$details.ScrollBars = "Vertical"
$details.Font = New-Object System.Drawing.Font("Consolas", 8.5)
$details.Visible = $false
$detailsBox.Add_CheckedChanged({ $details.Visible = $detailsBox.Checked })

# ---------------- page 3: result
$page = $pages["done"]
$doneTitle = Add-Control $page "Label" 24 16 510 32
$doneTitle.Font = New-Object System.Drawing.Font("Segoe UI", 15, [System.Drawing.FontStyle]::Bold)
$doneText = Add-Control $page "TextBox" 28 60 504 300
$doneText.Multiline = $true
$doneText.ReadOnly = $true
$doneText.BorderStyle = "None"
$doneText.BackColor = [System.Drawing.Color]::White
$doneText.ScrollBars = "Vertical"
$openBox = Add-Control $page "CheckBox" 28 376 500 24 "Open GIFcooler now"
$removeBox = Add-Control $page "CheckBox" 28 404 510 24 "Move the downloaded setup files (folder and zip) to the Recycle Bin"
$logButton = Add-Control $page "Button" 28 410 140 30 "Open details"
$logButton.Add_Click({ Start-Process notepad.exe -ArgumentList "`"$logPath`"" })

# Only a folder holding nothing but what the download put there may be removed
function Test-SetupFolderOnly {
    if ((Split-Path -Leaf $sourceDir) -notlike "GIFcooler*") { return $false }
    $shipped = "install_click_here_setup.bat", "READ ME FIRST.txt", "display_type", "gif_gallery", "gifcooler_helper_scripts"
    $extra = Get-ChildItem -LiteralPath $sourceDir -Force | Where-Object { $shipped -notcontains $_.Name }
    # GIFs someone dropped into the download must not go to the Recycle Bin
    $added = Get-ChildItem -LiteralPath (Join-Path $sourceDir "gif_gallery") -Force -ErrorAction SilentlyContinue | Where-Object { $_.Name -ne "what goes here.txt" }
    return -not $extra -and -not $added
}

# The setup folder (with the empty-looking folder Extract All wraps around it) and the zip beside it
function Get-DownloadedFiles {
    $folder = $sourceDir
    $outer = Split-Path -Parent $sourceDir
    if ($outer -and (Split-Path -Leaf $outer) -like "GIFcooler*" -and @(Get-ChildItem -LiteralPath $outer -Force).Count -eq 1) {
        $folder = $outer
    }
    $zip = Join-Path (Split-Path -Parent $folder) "GIFcooler.zip"
    return [pscustomobject]@{ Folder = $folder; Zip = $(if (Test-Path -LiteralPath $zip -PathType Leaf) { $zip }) }
}

# ---------------- doing the work
function Read-Log {
    if (-not (Test-Path -LiteralPath $logPath)) { return @() }
    $stream = New-Object IO.FileStream($logPath, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
    try {
        $reader = New-Object IO.StreamReader($stream, [Text.Encoding]::Default)
        return @($reader.ReadToEnd() -split "`r`n|`n|`r" | Where-Object { $_.Trim().Length -gt 1 })
    } finally {
        $stream.Dispose()
    }
}

function Show-Result($lines) {
    $warnings = @($lines | Where-Object { $_ -like "##WARN *" } | ForEach-Object { $_.Substring(7) })
    $script:succeeded = $lines -contains "##DONE"
    if ($script:succeeded) {
        $doneTitle.Text = "All set!"
        $text = "GIFcooler is in the Start menu. Its icon is next to the clock (maybe under the ^ arrow)."
        if ($script:justMe) { $text += "`r`n`r`nInstalled for your account only. The screen starts after you sign in." }
    } else {
        $doneTitle.Text = "Setup did not finish"
        $fail = @($lines | Where-Object { $_ -like "##FAIL *" } | ForEach-Object { $_.Substring(7) })
        $hint = @($lines | Where-Object { $_ -like "##HINT *" } | ForEach-Object { $_.Substring(7) })
        if (-not $fail) { $fail = "The installer stopped unexpectedly." }
        $text = ($fail -join "`r`n") + "`r`n`r`nWhat to do: " + ($hint -join "`r`n")
    }
    foreach ($warning in $warnings) { $text += "`r`n`r`nWARNING: $warning" }
    $doneText.Text = $text
    $openBox.Visible = $script:succeeded
    $openBox.Checked = $script:succeeded
    # started from GIFcooler_Setup.exe there is only that one file to tidy away
    if ($SetupExe) {
        $removeBox.Text = "Move GIFcooler_Setup.exe to the Recycle Bin"
        $script:canRemove = $script:succeeded -and (Test-Path -LiteralPath $SetupExe -PathType Leaf)
    } else {
        $script:canRemove = $script:succeeded -and (Test-SetupFolderOnly)
    }
    $removeBox.Visible = $script:canRemove
    $removeBox.Checked = $script:canRemove
    $logButton.Visible = -not $script:succeeded
    Show-Page "done"
}

function Start-Install($justMe, $desktop) {
    $script:justMe = $justMe
    $mode = if ($justMe) { "JustMe" } else { "Everyone" }
    $arguments = "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$enginePath`" -Mode $mode"
    if ($desktop) { $arguments += " -DesktopIcon" }
    Show-Page "progress"
    # Windows itself writes everything the installer prints into the log
    $info = New-Object System.Diagnostics.ProcessStartInfo
    $info.FileName = "$env:SystemRoot\System32\cmd.exe"
    $info.Arguments = "/d /s /c `"`"$powershellExe`" $arguments > `"$logPath`" 2>&1`""
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.WorkingDirectory = $env:SystemRoot
    $script:process = [System.Diagnostics.Process]::Start($info)
    $timer.Start()
}

# Everyone needs administrator rights: carry the answers over to a window that has them
function Start-ElevatedSetup($desktop) {
    $arguments = "`"$powershellExe`" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$PSCommandPath`" -Elevated"
    if ($desktop) { $arguments += " -DesktopIcon" }
    if ($SetupExe) { $arguments += " -SetupExe `"$SetupExe`"" }
    try {
        Start-Process $consoleHost -Verb RunAs -WorkingDirectory $env:SystemRoot -ArgumentList $arguments
        $form.Close()
    } catch {
        $null = Show-Message "Windows did not give permission, so nothing was installed.`n`nTry again and click Yes, or choose 'Just me'." "OK" "Warning"
        Show-Page "welcome"
    }
}

function Start-Chosen($justMe) {
    if ($justMe -or $startedAsAdmin) {
        Start-Install $justMe $desktopBox.Checked
    } else {
        Start-ElevatedSetup $desktopBox.Checked
    }
}

$timer = New-Object System.Windows.Forms.Timer
$timer.Interval = 700
$timer.Add_Tick({
    try {
        $finished = $script:process.HasExited
        $lines = Read-Log
        $steps = @($lines | Where-Object { $_ -like "##STEP *" })
        if ($steps) { $stepLabel.Text = "Step $($steps.Count): $($steps[-1].Substring(7))" }
        if ($detailsBox.Checked) {
            # leave out the spinning and bar drawing of other programs
            $shown = $lines | Where-Object { $_ -notmatch "^\s*[-\\|/]\s*$" -and $_ -notmatch "[^\x20-\x7e]{3}" } | Select-Object -Last 200
            $text = ($shown -join "`r`n") -replace "##(STEP|WARN|FAIL|HINT) ", ""
            if ($details.Text -ne $text) {
                $details.Text = $text
                $details.SelectionStart = $details.TextLength
                $details.ScrollToCaret()
            }
        }
    } catch {
        # the log is being written right now: look again on the next tick
        return
    }
    if ($finished) {
        $timer.Stop()
        try { Show-Result $lines } catch { $null = Show-Message $_.Exception.Message "OK" "Error" }
    }
})

$cancelButton.Add_Click({ $form.Close() })
$nextButton.Add_Click({
    try {
        if ($script:pageName -eq "done") {
            . Set-InstallMode $script:justMe
            # through Explorer, so the app runs as you and not as administrator
            if ($openBox.Visible -and $openBox.Checked) { Start-Process explorer.exe -ArgumentList "`"$menuLink`"" }
            if ($script:canRemove -and $removeBox.Checked) {
                try {
                    Add-Type -AssemblyName Microsoft.VisualBasic
                    if ($SetupExe) {
                        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($SetupExe, "OnlyErrorDialogs", "SendToRecycleBin")
                    } elseif (Test-SetupFolderOnly) {
                        $downloaded = Get-DownloadedFiles
                        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory($downloaded.Folder, "OnlyErrorDialogs", "SendToRecycleBin")
                        if ($downloaded.Zip) {
                            [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile($downloaded.Zip, "OnlyErrorDialogs", "SendToRecycleBin")
                        }
                    }
                } catch {
                    $null = Show-Message "The setup files could not be moved. You can delete them yourself."
                }
            }
            $form.Close()
            return
        }

        $justMe = $justMeChoice.Checked
        . Set-InstallMode $justMe
        if ($justMe -and $hasAllUsers) { throw "GIFcooler is already installed for everyone, so you have it too." }
        if (-not $justMe -and $hasJustMe) { throw "You have your own copy. Uninstall it first (Settings > Apps > GIFcooler (just me)), or choose 'Just me' to update it." }

        Start-Chosen $justMe
    } catch {
        $null = Show-Message $_.Exception.Message "OK" "Warning"
    }
})

$form.Add_FormClosing({
    param($who, $closing)
    if ($script:process -and -not $script:process.HasExited) {
        $closing.Cancel = $true
        $null = Show-Message "Setup is still working. Please wait for it to finish."
    }
})

$form.Add_Shown({
    $form.Activate()
    if (-not $Elevated) { return }
    try {
        if (-not $startedAsAdmin) { throw "Installing for everyone needs an administrator account." }
        . Set-InstallMode $false
        Start-Install $false ([bool]$DesktopIcon)
    } catch {
        $null = Show-Message $_.Exception.Message "OK" "Warning"
        $form.Close()
    }
})

Show-Page "welcome"
$null = $form.ShowDialog()
