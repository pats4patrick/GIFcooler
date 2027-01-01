# Changing things

Everyday options, including the GIF folder, are in the app. You do not need to edit any file for them.

## Advanced settings (only for a different screen)

These are in `%ProgramData%\GIFcooler\settings.json` (`%LOCALAPPDATA%\GIFcooler` for a **Just me** install). Add only the ones you want to change
(create the file if it is not there).
Then choose **Restart** (not Shut down) so they take effect.

| Name | Normal value | What it is |
| --- | --- | --- |
| `max_file_mb` | `5` | Largest file to send to the screen |
| `port` | `47653` | How the editor talks to the screen player on this PC |

The file may already hold settings the app saved. Keep them, and separate entries with commas:

```
{
  "interval_minutes": 15,
  "fps": 15
}
```

## Changing the code

| I want to... | Edit |
| --- | --- |
| Change colors or layout | `gifcooler_helper_scripts/style.css` and `index.html` |
| Change what the buttons do | `gifcooler_helper_scripts/app.js` |
| Change default settings | `gifcooler_helper_scripts/settings.py` |
| Change quality or length limits | `ATTEMPTS` in `gifcooler_helper_scripts/convert.py` |
| Move to a newer Python | `$pythonBranch` in `gifcooler_helper_scripts/install.ps1` |
| Support another screen | A new file in `display_type/`, copied from `df_cooler_320.py`. Start with [OTHER_SCREENS.md](OTHER_SCREENS.md) |

Edit the files in your downloaded folder, then double-click `install_click_here_setup.bat` again.
The installed copy (`C:\Program Files\GIFcooler`, or `%LOCALAPPDATA%\Programs\GIFcooler` for **Just me**) is replaced each time, so do not edit it.

## Making the download zip

Put these in one folder named `GIFcooler`, zip that folder, and name it `GIFcooler.zip`:
`install_click_here_setup.bat`, `gifcooler_helper_scripts/READ ME FIRST.txt` (moved to the top), `gif_gallery` (only `what goes here.txt`), `display_type`, `gifcooler_helper_scripts`
(without the `test_` files, the pictures other than `icon.ico`, and the `.md` files), and `LICENSE`
(inside `gifcooler_helper_scripts`, as `LICENSE.txt`).

## Running it by hand

Install it once first (that creates the shared data folder). Then, in your downloaded folder:

```
py -m venv .venv
.venv\Scripts\python.exe -m pip install -r gifcooler_helper_scripts\requirements.txt
.venv\Scripts\python.exe -m gifcooler_helper_scripts.server
.venv\Scripts\python.exe -m gifcooler_helper_scripts.runner --probe
.venv\Scripts\python.exe -m gifcooler_helper_scripts.runner
```

`--probe` only checks whether the screen answers. Before running the player by hand,
stop the installed one in an administrator PowerShell:

```
Stop-ScheduledTask -TaskName "CPU GIF Screen"
```

## How the screen is driven

The editor saves a square H.264 video (or JPG) into the `gif_gallery` folder. The player only sends files that fit the screen.
The player sends it over USB HID in 1024-byte reports, sends a heartbeat every 20 seconds,
and listens on `127.0.0.1:47653` so the editor can tell it to switch right away.
For everyone, it runs as the scheduled task `CPU GIF Screen` under the Windows `LOCAL SERVICE` account. For **Just me**, a shortcut in your Startup folder starts it (to stop it, end `pythonw.exe` in Task Manager).
