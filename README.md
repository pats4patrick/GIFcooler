![GIFcooler](gifcooler_helper_scripts/banner.png)

# GIFcooler: your GIFs on the darkFlash DV360S CPU cooler LCD (DF Space Station replacement)

**Play your own GIFs on a small square CPU cooler screen.** Free, for Windows 10 and 11.

**Made for the [darkFlash DV360S](https://www.amazon.com/dp/B0DSKNN8TG)** (3.2" 320x320 screen), tested on the white one. **Not** the DV360S MAX.

## ⬇️ [DOWNLOAD HERE: GIFcooler_Setup.exe](../../releases/latest/download/GIFcooler_Setup.exe)

**That is the only file you need.** Ignore the green "Code" button.

- Double-click it. Nothing to unzip
- "Windows protected your PC"? Click **More info** > **Run anyway**
- A setup window opens: pick who it is for, click **Install** (admin is recommended, not required)
- Open **GIFcooler**, drag in a GIF, press **Save and show on screen**

Download blocked? Get [GIFcooler.zip](../../releases/latest/download/GIFcooler.zip) instead: right-click > **Extract All**, then double-click **install_click_here_setup.bat**.

=========================

![GIFcooler in dark mode](gifcooler_helper_scripts/screenshot.png)

<details><summary>See light mode</summary>

![GIFcooler in light mode](gifcooler_helper_scripts/screenshot-light.png)

</details>

## Watch the install

From double-click to a GIF on the screen. Press play:

https://github.com/user-attachments/assets/ba34c8ad-cef7-4b3c-94f2-f9672a5cbeda

## Before you start

- You need internet. An **administrator** account is recommended, not required
- Nothing else to install. Setup downloads its own private copy of Python (free) into GIFcooler's folder. Your other programs are not touched
- Save the download in **Downloads**. The app still installs for everyone, outside your user folder

## Without admin rights

- Choose **Just me** in the setup window. Each account can install its own copy
- It installs for your account only, and the screen starts after you sign in
- It may not be able to turn off the screen maker's software. It warns you if so
- Only one account can drive the screen at a time: yours takes over when the other signs out, and stops when you sign out

## Everyone on this PC (with admin rights)

- Install **once** and every Windows account gets it
- It installs to `C:\Program Files\GIFcooler` (not in a user's folder), so the screen works for all users. Nothing to choose
- If you change the GIF folder, pick one outside `C:\Users` so everyone can edit the GIFs
- The screen starts playing when the PC starts, even before anyone signs in
- Everyone **shares the same GIFs and settings**, and can see and delete them
- If you pick a GIF folder only you can open, others cannot re-crop those GIFs

## What it does

- Drag and drop GIFs, videos, pictures and iPhone Live Photos
- Drag a box to crop, with zoom, or use **Fit** to show the whole picture
- Trim any video or GIF to the part you want (up to 30 seconds)
- Too big for the screen? Choose to lower the quality or shorten it
- Dark mode (default) and light mode
- Super slow pan for wide or tall GIFs
- Fill see-through backgrounds with a color or a flowing rainbow
- Shuffles through your GIFs on a timer you choose
- Can turn the screen off when the PC is off
- Lets you change the GIF folder (where your original files are kept)
- **Screen** drop-down at the top, to pick which cooler screen to use if more than one is plugged in (only tested with one)
- Delete a GIF from the `gif_gallery` folder and it leaves the app too

## Good to know

- **Screen wear:** the limit is unknown, so keep each GIF up for 15 minutes or longer (the creator uses 15)
- **Status line:** the top of the window says if the screen is connected, and what to do if not
- **Warnings:** smaller problems can be closed, and the other GIFs keep playing
- **Icon near the clock** (maybe under **^**): green = running, amber = needs attention, grey = not running
- **iPhone Live Photos:** tap **...** > **Save as Video**, then drag that video in (or drag the picture and its `.MOV` in together)
- **Flashing warning:** some see-through GIFs flash black and white, so pick a background color if anyone nearby is sensitive

## Will it work with my screen?

It was built and used on one screen:

- 320 x 320 pixels
- USB ID `VID_1D6B&PID_0102`
- Sold with the "DF space station" software

To check yours: open **Device Manager**, double-click the screen, then **Details** > **Hardware Ids**.
Other screens probably speak a different language and will not work without changes.

**Different screen?** [See how this one was figured out, with a prompt you can give Claude](gifcooler_helper_scripts/OTHER_SCREENS.md).

- Made by consumer who was frustrated with the original software, no data is collected from this install. All created via Claude. Feel free to modify

## If something goes wrong

- **No admin rights:** choose **Just me** in the setup window
- **Setup will not run:** right-click the download > **Properties** > tick **Unblock**, try again, and check your antivirus
- **Cannot reach the internet:** connect, turn off any VPN, run setup again
- **Python could not be downloaded:** check your internet, turn off any VPN, then run setup again
- **Screen not found:** check the cooler's USB cable, then run setup again
- **Screen does not change:** close "DF space station" (also near the clock), turn it off in **Task Manager** > **Startup apps**, then **Restart** (not Shut down)

## Update or uninstall

- **Update:** download again and run it. Your GIFs stay
- **Uninstall:** in the app under **Settings**, or Windows **Settings** > **Apps** > **Installed apps** (Windows 10: **Apps & features**) > **GIFcooler**
- It asks before removing anything, then asks about your GIFs (**Enter** keeps them)
- It deletes everything in `gif_gallery`. In other folders, only files GIFcooler added

## Does it send anything out?

- No. GIFcooler uploads nothing
- Only the installer uses the internet, to download what the app needs
- A GIF folder inside OneDrive or Dropbox will be synced by that program
- Check yourself: **Resource Monitor** > **Network** > **TCP Connections**. Any `pythonw.exe` line should only point to `127.0.0.1` or "IPv4 loopback"

## For programmers

| Folder | What is in it |
| --- | --- |
| `gif_gallery` | Your screen-ready GIFs and pictures |
| `display_type` | One file per screen model. The only thing to add for a new screen |
| `gifcooler_helper_scripts` | Everything else: the app, its window, install and uninstall scripts |

The installed app is in `C:\Program Files\GIFcooler`. Your screen-ready GIFs are in its `gif_gallery` folder. Originals, settings and logs are in `C:\ProgramData\GIFcooler`. A just-for-you install uses `%LOCALAPPDATA%` instead. If you change the GIF folder, your original files move there.
Want to change something? See [MODIFYING.md](gifcooler_helper_scripts/MODIFYING.md).

## License

Free for personal and other noncommercial use: [PolyForm Noncommercial 1.0.0](LICENSE). Selling it or using it in a business needs the creator's OK. The installer also downloads other software with its own licenses: ffmpeg (inside `imageio-ffmpeg`), `hidapi`, `Pillow`, `pillow-heif` (which includes LGPL and GPL image and video libraries), `pystray`, and its own copy of Python.
