# Got a different screen?

GIFcooler speaks the language of one screen. Yours may speak another. This page shows how that
language was worked out, and gives you a prompt so Claude can help you do the same.

## How it was figured out

1. **Found the screen's USB ID** in Device Manager (screen > Details > Hardware Ids).
2. **Recorded the USB traffic** with [USBPcap](https://desowin.org/usbpcap/) while the vendor app
   sent one small picture to the screen.
3. **Guessing did not work.** Made-up data formats were all rejected.
4. **Read the recording** next to the readable text inside the vendor app, to learn the command
   names and how the file is cut into blocks.
5. **Replayed it from Python** and checked that the picture showed up.
6. **Added the extras:** a heartbeat every 20 seconds, the screen-off timeout, and the editor.

## What this screen's language looks like

Everything is sent as 1024-byte USB HID reports.

**Commands** are short text requests with an optional JSON body. Most start with `POST`; the
heartbeat starts with `STATE all 1`:

```
POST conn 1
SeqNumber=0
Date=<time in milliseconds>
```

Each one is wrapped like this:

```
5A | length (2 bytes) | text | checksum (1 byte) | 5A
```

- length = size of the text + 5
- checksum = sum of the length bytes and the text, keeping the last byte
- inside the wrapper, `5A` is sent as `5B 01` and `5B` as `5B 02`

**Sending a file:** `transport` (name and size), then the data blocks, then `transported`.
Data blocks are sent as they are, without the `5A` wrapper or the swapping above. Each holds
up to `blockMaxSize - 24` bytes of the file, where the screen reports `blockMaxSize` in its
answer to `transport`. After each GIF, a blank overlay (`display_type/blank_320.osd`) is sent the same way.

```
5C | length (2 bytes) | header (21 bytes) | file data
header = file id (1), total blocks (2), block number (2), 01, then zeros
```

All of this is in one file, [`display_type/df_cooler_320.py`](../display_type/df_cooler_320.py):
USB ID, screen size, the maker's software and the language. A new screen gets its own file next
to it, and GIFcooler uses whichever screen is plugged in (one screen at a time).

## Ask Claude to adapt it

Download this project, open the folder in Claude Code, and paste this:

```
I want this app to work with my CPU cooler screen, which may be different from the one it was
built for. Read gifcooler_helper_scripts/OTHER_SCREENS.md and display_type/df_cooler_320.py first.

My cooler is: [brand and model]
Its software is: [vendor app name]
Screen size and shape: [for example 480x480, round]
Hardware ID from Device Manager: [paste it]

Please:
1. Check whether my screen uses the same protocol, without sending anything to it yet.
2. If it differs, help me record the USB traffic with USBPcap while the vendor app sends one
   small image, then work out the format from that recording.
3. Explain what you found before sending anything to my screen.
4. Only send commands that you saw the vendor app send. Never send firmware, update, reset or
   recovery commands, and do not guess.
5. Put my screen in a new file in display_type/, copied from df_cooler_320.py. Leave that file
   as it is. If my screen needs a different kind of picture or video file, tell me first.
6. Test with one small image and ask me what the screen shows.

Go one step at a time and tell me exactly what to click.
```

## Stay safe

- Sending the wrong data to a device can leave it stuck. You do this at your own risk.
- A USB recording can capture other devices, including what you type. Close private things
  while recording, and never upload the recording.
- Do not copy the vendor's files or code into this project.

Got another screen working? Share it so others can use it.
