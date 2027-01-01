# Removes GIFcooler (the copy for everyone, or the copy just for you). Asks with pop-up boxes first.
param([switch]$Elevated)

$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")
$script:notes = @()

trap {
    $null = Show-Message "Uninstall failed: $($_.Exception.Message)`n`nRestart the PC and uninstall again." "OK" "Error"
    exit 1
}

# which copy: the one this script sits in, otherwise whichever is installed
$justMe = Test-Path -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) "just_me.txt")
if ($justMe -and $PSScriptRoot -notlike "$justMeDir\*") {
    $null = Show-Message "This copy belongs to another account. Sign in to that account and uninstall it normally, without 'Run as administrator'." "OK" "Warning"
    exit 1
}
if (-not $justMe -and $PSScriptRoot -notlike "$allUsersDir\*") {
    $justMe = -not (Test-Installed $allUsersDir) -and (Test-Installed $justMeDir)
}
. Set-InstallMode $justMe

if (-not $perUser -and -not (Test-Admin)) {
    if ($Elevated) {
        $null = Show-Message "Removing the copy for everyone needs an administrator account." "OK" "Warning"
        exit 1
    }
    try {
        Start-Process $consoleHost -Verb RunAs -WorkingDirectory $env:SystemRoot -ArgumentList "`"$powershellExe`" -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" -Elevated"
    } catch {
        $null = Show-Message "Windows did not give permission, so nothing was changed." "OK" "Warning"
    }
    exit 0
}

# a folder in use as the current folder cannot be deleted
[Environment]::CurrentDirectory = $env:SystemRoot
Set-Location $env:SystemRoot

function Test-Folder($path) {
    try { return Test-Path -LiteralPath $path -PathType Container } catch { return $false }
}

# Folders you picked in the app, each with the records of the files GIFcooler put there.
# Any user can edit meta.json, so only a plain GIF, video or picture name is accepted.
function Get-PickedFolders {
    $folders = @{}
    try {
        $chosen = (Get-Content -LiteralPath (Join-Path $dataDir "settings.json") -Raw | ConvertFrom-Json).originals_folder
        if ($chosen) { $folders["$chosen"] = @() }
    } catch {
        if (Test-Path -LiteralPath (Join-Path $dataDir "settings.json")) { $script:notes += "settings.json cannot be read." }
    }
    $metaFile = Join-Path $dataDir "library\meta.json"
    if (-not (Test-Path -LiteralPath $metaFile)) { return $folders }
    try {
        $meta = Get-Content -LiteralPath $metaFile -Raw | ConvertFrom-Json
    } catch {
        $script:notes += "The GIF list (meta.json) cannot be read, so no files in a picked folder were deleted."
        return $folders
    }
    $types = ".gif", ".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".jpg", ".jpeg", ".png", ".bmp", ".webp"
    foreach ($item in $meta.PSObject.Properties) {
        $folder = "$($item.Value.folder)"
        $name = "$($item.Value.original)"
        if ($folder -notmatch '^([A-Za-z]:\\|\\\\)') { continue }
        if (-not $name -or $name -match '[\\/:*?"<>|\x00-\x1f]') { continue }
        if ([IO.Path]::GetExtension($name).ToLower() -notin $types) { continue }
        if ([IO.Path]::GetFileNameWithoutExtension($name) -ne $item.Name) { continue }
        if (-not $folders.ContainsKey($folder)) { $folders[$folder] = @() }
        $folders[$folder] += $item.Value
    }
    return $folders
}

# Deletes only the listed files, and only while each is still exactly what GIFcooler put there.
# The folder itself and everything else in it stay.
function Remove-PickedFiles($folders) {
    $removed = 0
    foreach ($folder in $folders.Keys) {
        foreach ($record in $folders[$folder]) {
            $path = "$folder\$($record.original)"
            try {
                $path = [IO.Path]::Combine($folder, "$($record.original)")
                if (-not (Test-Folder $folder)) { throw "folder not available" }
                if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { continue }
                $file = Get-Item -LiteralPath $path -Force
                $unchanged = -not ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -and
                    $file.Length -eq $record.size -and
                    (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -eq "$($record.sha256)"
                if (-not $unchanged) { throw "changed" }
                Remove-Item -LiteralPath $path -Force
                $removed++
            } catch {
                $script:notes += "Left in place (changed, or cannot be opened): $path"
            }
        }
    }
    if ($removed) { $script:notes += "Deleted $removed GIF files from the folder you picked." }
}

if ((Show-Message "Would you like to uninstall GIFcooler?" "YesNo" "Question") -ne "Yes") { exit 0 }

$pickedFolders = Get-PickedFolders
$gallery = "$installDir\gif_gallery"
$where = @()
if (Test-Folder $gallery) { $where += "$gallery  (your screen-ready GIFs)" }
if (Test-Folder $dataDir) { $where += "$dataDir  (GIFcooler's own folder, with your settings)" }
foreach ($folder in $pickedFolders.Keys) {
    $where += "$folder  (a folder you picked, $($pickedFolders[$folder].Count) files added by GIFcooler)"
}
$shared = if ($perUser) { "" } else { " They are shared by everyone on this PC." }
$question = "Would you like your GIFs deleted as well?$shared`n`nThey are in:`n$($where -join "`n")`n`nEverything in gif_gallery is removed. In any other folder, only files GIFcooler added."
$deleteData = (Show-Message $question "YesNo" "Question" "Button2") -eq "Yes"

Stop-GifProcesses
if (-not $perUser) {
    Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue | Unregister-ScheduledTask -Confirm:$false -ErrorAction Stop
}
foreach ($vendorTask in @($drivers | ForEach-Object { $_.MAKER_APP_TASKS } | Where-Object { $_ })) {
    try {
        $null = Get-ScheduledTask -TaskName $vendorTask -ErrorAction SilentlyContinue | Enable-ScheduledTask -ErrorAction Stop
    } catch {
        if (-not $perUser) { throw }
        $script:notes += "$vendorTask could not be turned back on without admin rights."
    }
}
foreach ($path in $desktopLink, $menuLink, $uninstallLink, $trayLink, $playerLink) {
    if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path -Force }
}
if (Test-Path -LiteralPath $appsKey) { Remove-Item -LiteralPath $appsKey -Recurse -Force }

$toDelete = @($installDir)
if (Test-Path -LiteralPath $installDir) {
    try {
        $keepGallery = (Test-Path -LiteralPath $gallery) -and -not $deleteData
        if ($keepGallery) {
            $toDelete = @("$installDir\gifcooler_helper_scripts", "$installDir\display_type", "$installDir\.venv", "$installDir\python")
        } elseif (Test-Path -LiteralPath $gallery) {
            # first, and with rmdir: anyone can put things in it, and rmdir never follows a link
            $isLink = (Get-Item -LiteralPath $gallery -Force).Attributes -band [IO.FileAttributes]::ReparsePoint
            if ($isLink) { & cmd.exe /d /c rmdir $gallery } else { & cmd.exe /d /c rmdir /s /q $gallery }
        }
        Get-ChildItem -LiteralPath $installDir -Force | Where-Object { $_.Name -ne "gif_gallery" } | Remove-Item -Recurse -Force
        if (-not $keepGallery) { Remove-Item -LiteralPath $installDir -Force }
    } catch {
        # reported below
    }
}
if ($deleteData) {
    Remove-PickedFiles $pickedFolders
    $toDelete += $dataDir
    # Any user can put things in this folder. rmdir removes a linked folder itself,
    # never what it points to (Remove-Item in Windows PowerShell can follow the link).
    if (Test-Path -LiteralPath $dataDir) {
        $isLink = (Get-Item -LiteralPath $dataDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint
        if ($isLink) { & cmd.exe /d /c rmdir $dataDir } else { & cmd.exe /d /c rmdir /s /q $dataDir }
    }
}

$leftOver = @($toDelete | Where-Object { Test-Path -LiteralPath $_ })
if ($leftOver) {
    $result = "Not finished. GIFcooler is switched off, but these folders could not be deleted:`n$($leftOver -join "`n")`n`nRestart the PC, then delete them."
    $icon = "Warning"
} else {
    $result = "GIFcooler was removed."
    $icon = "Information"
}
if (-not $deleteData) { $result += "`nYour GIFs and settings were kept." }
if (-not $deleteData -and (Test-Folder $gallery)) { $result += " gif_gallery is still at $gallery" }
$result += "`nIf you had the screen maker's software, it starts again after a restart."
if ($script:notes) { $result += "`n`n" + (($script:notes | Select-Object -First 12) -join "`n") }
$null = Show-Message $result "OK" $icon
