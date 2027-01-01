"""Everything about one screen: the 320x320 CPU cooler sold with "DF space station".

Got another screen? Copy this file, give the copy a new name, and change it. GIFcooler and its
setup find every .py file in this folder and use the one whose screen is plugged in.

Setup also reads the lines in capitals, so keep each on one line: NAME = "text", 123 or ["a", "b"]
"""
import json
import time
from pathlib import Path


# what the Screen drop-down calls it
NAME = "320x320 CPU cooler"
# USB ID VID_1D6B&PID_0102, written as normal numbers
VENDOR_ID = 7531
PRODUCT_ID = 258
# width and height of the square screen, in pixels
SIZE = 320
# the screen maker's own software, which fights for the screen
MAKER_APP = "DF space station"
MAKER_APP_PATTERN = "DF[ _-]*space[ _-]*station"
MAKER_APP_PROGRAM = "df*space*"
MAKER_APP_TASKS = ["DF space station", "StartDF_SPACE_STATION"]

# a see-through picture sent after each GIF, made for this screen size
BLANK_OVERLAY = Path(__file__).with_name("blank_320.osd")

REPORT_SIZE = 1024


class Screen:
    def __init__(self):
        self.device = None
        # set when one screen was picked in the drop-down; None means the first one found
        self.path = None
        self.sequence = 0
        self.blank_after = 60

    def open(self):
        import hid
        device = hid.device()
        if self.path:
            device.open_path(self.path)
        else:
            device.open(VENDOR_ID, PRODUCT_ID)
        self.device = device

    def is_plugged_in(self):
        import hid
        found = hid.enumerate(VENDOR_ID, PRODUCT_ID)
        if self.path:
            return any(entry.get("path") == self.path for entry in found)
        return bool(found)

    def close(self):
        if self.device is not None:
            device, self.device = self.device, None
            device.close()

    def write(self, frame):
        # hidapi reports a lost screen by returning -1, it does not raise
        if self.device.write(b"\x00" + frame) < 0:
            raise OSError("could not write to the screen")

    @staticmethod
    def escape(data):
        return data.replace(b"\x5b", b"\x5b\x02").replace(b"\x5a", b"\x5b\x01")

    @staticmethod
    def unescape(data):
        out = bytearray()
        index = 0
        while index < len(data):
            if data[index] == 0x5B and index + 1 < len(data) and data[index + 1] in (1, 2):
                out.append(0x5A if data[index + 1] == 1 else 0x5B)
                index += 2
            else:
                out.append(data[index])
                index += 1
        return bytes(out)

    @staticmethod
    def build_frame(payload):
        length_bytes = (len(payload) + 5).to_bytes(2, "big")
        checksum = (sum(length_bytes) + sum(payload)) & 0xFF
        return b"\x5a" + Screen.escape(length_bytes + payload + bytes([checksum])) + b"\x5a"

    @staticmethod
    def parse_frame(raw):
        if not raw or raw[0] != 0x5A:
            return None
        end = raw.find(b"\x5a", 1)
        if end < 0:
            return None
        body = Screen.unescape(raw[1:end])
        if len(body) < 3:
            return None
        payload = body[2:-1]
        if (sum(body[:2]) + sum(payload)) & 0xFF != body[-1]:
            return None
        return payload

    def request(self, command, body=None, method="POST"):
        text = f"{method} {command} 1\r\nSeqNumber={self.sequence}\r\nDate={int(time.time() * 1000)}\r\n"
        data = b""
        if body is not None:
            data = json.dumps(body, separators=(",", ":")).encode()
            text += f"ContentType=json\r\nContentLength={len(data)}\r\n"
        payload = text.encode() + b"\r\n" + data
        self.sequence += 1
        frame = self.build_frame(payload).ljust(REPORT_SIZE, b"\x00")
        self.write(frame)
        return self.read_response()

    def read_response(self, timeout_ms=1000):
        raw = bytes(self.device.read(REPORT_SIZE, timeout_ms))
        while raw and raw[0] == 0x5A and raw.find(b"\x5a", 1) < 0:
            more = bytes(self.device.read(REPORT_SIZE, timeout_ms))
            if not more:
                break
            raw += more
        payload = self.parse_frame(raw)
        if payload is None:
            return None
        head, _, body = payload.partition(b"\r\n\r\n")
        try:
            return json.loads(body) if body else {}
        except ValueError:
            return {"raw": body.decode(errors="replace")}

    def handshake(self):
        return self.request("conn")

    BLOCK_HEADER_SIZE = 21
    BLOCK_DATA_SIZE = 1000

    def set_blank_after(self, seconds):
        self.blank_after = seconds
        self.request("timeout", {"value": seconds})

    def heartbeat(self):
        stats = {"network": {"upload": 0, "download": 0}, "cpu": {"load": 0, "temperature": 0}, "timestamp": int(time.time() * 1000)}
        self.request("all", stats, method="STATE")

    def start_session(self):
        self.sequence = 0
        self.request("conn")
        self.request("power", {"event": "resume"})
        self.request("timeout", {"value": self.blank_after})

    def build_block(self, file_id, total_blocks, block_index, data):
        header = bytes([file_id]) + total_blocks.to_bytes(2, "big") + block_index.to_bytes(2, "big") + b"\x01"
        body = header.ljust(self.BLOCK_HEADER_SIZE, b"\x00") + data
        return b"\x5c" + len(body).to_bytes(2, "big") + body

    def upload(self, path, kind="media"):
        path = Path(path)
        content = path.read_bytes()
        name = path.name
        reply = self.request("transport", {"type": kind, "fileSize": len(content), "fileName": name})
        if not reply or reply.get("state") != "success":
            raise RuntimeError(f"screen refused the upload: {reply}")
        block_size = int(reply.get("blockMaxSize", 1024)) - 24
        total_blocks = -(-len(content) // block_size)
        file_id = int(time.time()) % 60
        for block_index in range(total_blocks):
            chunk = content[block_index * block_size:(block_index + 1) * block_size]
            frame = self.build_block(file_id, total_blocks, block_index, chunk).ljust(REPORT_SIZE, b"\x00")
            self.write(frame)
        self.read_response(timeout_ms=3000)
        done = self.request("transported", {"md5": "todo", "fileName": name})
        if not done or done.get("state") != "success":
            raise RuntimeError(f"screen did not confirm the upload: {done}")
        return total_blocks

    def show(self, path):
        self.start_session()
        blocks = self.upload(path)
        if BLANK_OVERLAY.exists():
            self.upload(BLANK_OVERLAY)
        return blocks
