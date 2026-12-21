#!/usr/bin/env python3
"""
CT1105-SB (Hi3798CV200, SCS=1, OTP SelfBoot=0) Zero-Flash UART0 Cold-Boot Launcher v3
=====================================================================================

Cold-boots ARM32 LineageOS 23.2 (Android 16 TV) on ARM64 ACK Linux 6.12.96 from an
external FAT32 USB flash drive on KT GiGA Genie TableTV CT1105-SB using ONLY the
4-pin UART0 header (115200 8N1). The supported path uses external storage and
requires successful internal-eMMC isolation before handoff. It is not a restore tool.

Historical November 27 hardware path (the hardened launcher is tested offline;
its stricter checks still require a separately authorized hardware rehearsal):
  1. LibBootrom power-on catch: tight 2.0ms `HEAD(0,0)` (`fe 00 ff 01 00...00 b8 a0`,
     zero `0xAA` bytes -> immune to unpowered ESD crosstalk) + `TYPE(notBareBurn=1, to_ddr=0)`
     so Mask BootROM sets `0xF80000B0 = "DOWN"` and `0xF8000088 = 1` (UART download).
  2. Uploads untouched genuine RSA-signed `fastboot.bin` (300,032 B: `head` 0x3000 +
     `aux` 0x3400 -> `DDRS` + full `0x49400` image -> `download_process()` @ `0x00C0EEC4`).
  3. Unmutes U-Boot `printf` in RAM (`0x00C17664 -> b 0x00C17670` + D/I-cache sync),
     initializes 1920x1080 VDP G0 + RTD2313E 11.6" FHD LCD + backlight (`Logo_Main`),
     loads `recovery.img` (`30.7 MiB`) from `usb 0:1` to `0x01000000`, halts U-Boot EHCI
     (`usb stop`), patches in-RAM FDT (`0x02D3E2F0`) with `/chosen` (`bootargs`,
     `linux,initrd-start = 0x09800000`, `linux,initrd-end = 0x0996C308`) plus Live-USB
     internal-eMMC & raw-IR isolation, and boots 64-bit Linux 6.12.96 (`bootm 0x01000000`).
"""

from __future__ import annotations

import argparse
import binascii
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import threading
import time
from typing import Optional

if os.name == "nt":
    import ctypes
    from ctypes import wintypes
else:
    import errno
    import fcntl
    import glob
    import select
    import termios

BAUDRATE = 115200

FRAME_TYPE = 0xBD
FRAME_HEAD = 0xFE
FRAME_DATA = 0xDA
FRAME_TAIL = 0xED
FRAME_BOARD = 0xCE

XHEAD = 0xAB
XCMD = 0xCD

ACK = 0xAA
NAK = 0x55

EXPECTED_FASTBOOT_LEN = 300032
EXPECTED_FASTBOOT_SHA256 = "c4461947bdeebe3d81dfb0c0162e4d257397c93866518486bd178f8cd139cf26"
EXPECTED_TYPE = (0x08, 1, 0x37980200)
MAX_BOOT_BYTES = 32 * 1024 * 1024
LEGACY_OVERLAY_SHA256 = "164d7519724f36c84e983cd83982f776501e722951cdf27489efce0a5ade65d5"

# Default RAM layout of recovery.img loaded at 0x01000000 (auto-updated from boot.img header if present)
USB_LOAD_ADDR = 0x01000000
DEFAULT_DTB_RAM_ADDR = 0x02D3E2F0
DEFAULT_INITRD_START = 0x09800000
DEFAULT_INITRD_END = 0x0996C308  # 0x09800000 + 1,491,720 B (exact #BOOTCONFIG\n trailer end)

VERBOSE_LIVEUSB_BOOTARGS = (
    "mem=1983M console=ttyAMA0,115200n8 earlycon=pl011,0xf8b00000 "
    "loglevel=7 printk.devkmsg=on rdinit=/init clk_ignore_unused "
    "stack_depot_disable=on cgroup_disable=pressure kasan.stacktrace=off bootconfig "
    "androidboot.selinux=permissive androidboot.hardware=bigfish "
    "androidboot.fstab_suffix=bigfish_liveusb androidboot.verifiedbootstate=orange "
    "androidboot.serialno=EXAMPLE0001"
)
# loglevel=5 emits levels 0..4 (emergency through warning), not NOTICE(5),
# INFO(6), or DEBUG(7). Keep console/earlycon, timestamps, and the printk buffer.
# The preserved kernel CONFIG_CMDLINE_EXTEND prefix contains devkmsg=on. Merely
# omitting it here would retain unlimited userspace logging: explicitly restore
# the kernel's ratelimit policy in the appended DT command line instead.
# This changes log transport only; it does not disable audit or SELinux.
DEFAULT_LIVEUSB_BOOTARGS = VERBOSE_LIVEUSB_BOOTARGS.replace(
    "loglevel=7 printk.devkmsg=on", "loglevel=5 printk.devkmsg=ratelimit"
)

def crc16_hisi(data: bytes) -> int:
    return binascii.crc_hqx(data, 0) & 0xFFFF


def make_frame(ftype: int, seq: int, payload: bytes) -> bytes:
    s = seq & 0xFF
    body = struct.pack(">3B", ftype, s, (~s) & 0xFF) + payload
    return body + struct.pack(">H", crc16_hisi(body))


def make_head_req(size: int, addr: int) -> bytes:
    return make_frame(FRAME_HEAD, 0, struct.pack(">B2I", 1, size, addr))


def make_type_req_fastboot_download() -> bytes:
    # TypeRequest(not_bare_burn=1, to_ddr=0): enters fastboot download_process() in RAM
    return make_frame(FRAME_TYPE, 0, struct.pack(">B2I", 1, 1, 0))


def make_board_req() -> bytes:
    return make_frame(FRAME_BOARD, 0, b"\x01" + b"\x00" * 8)


def build_xhead_xcmd(cmd: str) -> tuple[bytes, bytes]:
    validate_command(cmd)
    b = cmd.encode("ascii")
    if len(b) + 3 >= 1024:
        raise ValueError(f"U-Boot command exceeds 1024B buffer ({len(b)} B)")
    xh_body = bytes([XHEAD, (len(b) >> 8) & 0xFF, len(b) & 0xFF])
    xc_body = bytes([XCMD]) + b
    return (
        xh_body + struct.pack(">H", crc16_hisi(xh_body)),
        xc_body + struct.pack(">H", crc16_hisi(xc_body)),
    )


def validate_bootargs(value: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_.,:=/+ -]+", value):
        raise ValueError("bootargs contains unsupported shell characters")
    keys = [v.split("=", 1)[0] for v in value.split()]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate bootargs keys are not allowed")
    required = {"mem=1983M", "rdinit=/init", "androidboot.hardware=bigfish",
                "androidboot.fstab_suffix=bigfish_liveusb"}
    if not required.issubset(value.split()) or {"root", "init"}.intersection(keys):
        raise ValueError("The launcher requires the external Live-USB init configuration")


def resolve_bootargs(explicit: str | None, verbose: bool = False) -> str:
    """An explicit command line wins over the selected built-in log profile."""
    value = explicit if explicit is not None else (
        VERBOSE_LIVEUSB_BOOTARGS if verbose else DEFAULT_LIVEUSB_BOOTARGS
    )
    validate_bootargs(value)
    return value


def validate_image_name(name: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.img", name):
        raise ValueError("USB image must be a plain .img basename")
    return name


def validate_command(cmd: str) -> None:
    """Allow only the generated RAM/read-only protocol; never a general shell."""
    if any(c in cmd for c in "\r\n\x00\t|&$`<>\\\"'"):
        raise ValueError("Unsupported U-Boot command characters")
    parts = cmd.split("; ")
    if len(parts) > 1 and not all(p.startswith("mw.l ") for p in parts):
        raise ValueError("Only bounded RAM word-write batches may contain separators")
    for part in parts:
        word = re.fullmatch(r"mw\.l (0x[0-9a-fA-F]+) (0x[0-9a-fA-F]+)", part)
        if word:
            address, value = (int(v, 16) for v in word.groups())
            if value > 0xffffffff or address % 4 or not (
                address in (0x00c17664, USB_LOAD_ADDR + 16)
                or 0x02000000 <= address < 0x02000148
                or 0x02eb0148 <= address < 0x02eb4000
            ):
                raise ValueError("Word write outside approved RAM patch ranges")
            continue
        if part.startswith("setenv bootargs "):
            validate_bootargs(part[len("setenv bootargs "):]); continue
        if part in ("version", "usb reset", "usb stop", "usb stop force", "setenv bootargs_2G mem=1983M",
                    "go 0x02000000", "go 0x02000100", "md.l 0xf8001000 16",
                    "md.l 0x01000010 1", "md.l 0xf8a220b8 2", "fdt print /chosen"):
            continue
        if re.fullmatch(r"fatls usb [01]:1", part): continue
        if re.fullmatch(r"fatload usb [01]:1 0x01000000 [A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.img 0x[0-9a-f]+", part): continue
        if re.fullmatch(r"crc32 0x01000000 0x[0-9a-f]+", part): continue
        if re.fullmatch(r"fdt addr 0x[0-9a-f]+ 0x5000", part): continue
        if re.fullmatch(r"fdt chosen 0x[0-9a-f]+ 0x[0-9a-f]+", part): continue
        if re.fullmatch(r"fdt (?:set /soc@f0000000/(?:mmc@9830000|ir@8001000) status disabled|print /soc@f0000000/(?:mmc@9830000|ir@8001000))", part): continue
        if part == "bootm 0x01000000": continue
        raise ValueError(f"Command is not in the RAM-only launcher protocol: {part!r}")


def write_all(ser, data: bytes) -> None:
    if ser.write(data) != len(data):
        raise OSError("Short serial write; device state is uncertain, stopping")


def control_ack(rx: bytes, transmitted: bytes) -> int | None:
    """ACK must lead a response, never occur inside echo, payload, or log text."""
    if not rx:
        return None
    if rx.startswith(transmitted):
        raise RuntimeError("Serial loopback/echo detected; refusing to treat it as ACK")
    if transmitted.startswith(rx):
        return None
    if rx[0] in (ACK, NAK):
        return rx[0]
    raise RuntimeError("Unexpected serial response before ACK; stopping without retransmitting commands")


def verify_type_reply(payload: bytes | None) -> None:
    # Both status 00 (Nov 30 hardware trace) and FF are observed vendor forms.
    if not payload or len(payload) != 10 or payload[0] not in (0x00, 0xff):
        raise RuntimeError("BootROM TYPE response failed validation")
    if struct.unpack_from(">B2I", payload, 1) != EXPECTED_TYPE:
        raise RuntimeError("BootROM TYPE is not the measured CT1105-SB profile")


class Win32Serial:
    def __init__(self, port: str, baud: int = BAUDRATE) -> None:
        self.k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        self.k32.CreateFileW.restype = wintypes.HANDLE
        for name in ("ClearCommBreak", "GetCommState", "SetCommState", "SetCommTimeouts",
                     "PurgeComm", "EscapeCommFunction", "SetupComm", "ReadFile", "WriteFile", "CloseHandle"):
            getattr(self.k32, name).restype = wintypes.BOOL
        dev = port if port.startswith("\\\\.\\") else f"\\\\.\\{port}"
        self.handle = self.k32.CreateFileW(
            dev, 0x80000000 | 0x40000000, 0, None, 3, 0, None
        )
        if self.handle in (-1, 0xFFFFFFFFFFFFFFFF, wintypes.HANDLE(-1).value, None):
            err = ctypes.get_last_error()
            raise OSError(
                f"시리얼 포트 {port} 열기 실패 (WinError {err}). "
                f"다른 터미널 프로그램이 점유 중이면 먼저 닫아 주세요."
            )
        # Preserve pointer width even on 64-bit Python when passing the handle.
        self.handle = wintypes.HANDLE(self.handle)

        self.k32.ClearCommBreak(self.handle)
        self.k32.EscapeCommFunction(self.handle, 6)  # CLRDTR
        self.k32.EscapeCommFunction(self.handle, 4)  # CLRRTS
        self.k32.SetupComm(self.handle, 65536, 65536)

        class DCB(ctypes.Structure):
            _fields_ = [
                ("DCBlength", wintypes.DWORD),
                ("BaudRate", wintypes.DWORD),
                ("fFlags", wintypes.DWORD),
                ("wReserved", wintypes.WORD),
                ("XonLim", wintypes.WORD),
                ("XoffLim", wintypes.WORD),
                ("ByteSize", wintypes.BYTE),
                ("Parity", wintypes.BYTE),
                ("StopBits", wintypes.BYTE),
                ("XonChar", ctypes.c_char),
                ("XoffChar", ctypes.c_char),
                ("ErrorChar", ctypes.c_char),
                ("EofChar", ctypes.c_char),
                ("EvtChar", ctypes.c_char),
                ("wReserved1", wintypes.WORD),
            ]

        dcb = DCB()
        dcb.DCBlength = ctypes.sizeof(DCB)
        if not self.k32.GetCommState(self.handle, ctypes.byref(dcb)):
            self.close(); raise ctypes.WinError(ctypes.get_last_error())
        dcb.BaudRate = baud
        dcb.fFlags = 0x0001
        dcb.ByteSize = 8
        dcb.Parity = 0
        dcb.StopBits = 0
        if not self.k32.SetCommState(self.handle, ctypes.byref(dcb)):
            self.close(); raise ctypes.WinError(ctypes.get_last_error())

        class COMMTIMEOUTS(ctypes.Structure):
            _fields_ = [
                ("ReadIntervalTimeout", wintypes.DWORD),
                ("ReadTotalTimeoutMultiplier", wintypes.DWORD),
                ("ReadTotalTimeoutConstant", wintypes.DWORD),
                ("WriteTotalTimeoutMultiplier", wintypes.DWORD),
                ("WriteTotalTimeoutConstant", wintypes.DWORD),
            ]

        ct = COMMTIMEOUTS(0xFFFFFFFF, 0, 0, 0, 1000)
        if not self.k32.SetCommTimeouts(self.handle, ctypes.byref(ct)):
            self.close(); raise ctypes.WinError(ctypes.get_last_error())
        self.purge()

    def purge(self) -> None:
        if self.handle:
            self.k32.PurgeComm(self.handle, 0x000F)

    def write(self, data: bytes) -> int:
        written = wintypes.DWORD(0)
        if not self.k32.WriteFile(self.handle, data, len(data), ctypes.byref(written), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return written.value

    def drain(self) -> None:
        pass

    def read_avail(self, max_len: int = 4096) -> bytes:
        buf = ctypes.create_string_buffer(max_len)
        got = wintypes.DWORD(0)
        if not self.k32.ReadFile(self.handle, buf, max_len, ctypes.byref(got), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return buf.raw[: got.value]

    def close(self) -> None:
        if self.handle:
            self.k32.CloseHandle(self.handle)
            self.handle = None


class PosixSerial:
    """Zero-dependency macOS (/dev/cu.*) & Linux (/dev/ttyUSB*) raw 8N1 serial port."""

    def __init__(self, port: str, baud: int = BAUDRATE) -> None:
        if sys.platform == "darwin" and port.startswith("/dev/tty."):
            cu_alt = "/dev/cu." + port[len("/dev/tty.") :]
            if os.path.exists(cu_alt):
                port = cu_alt
        self.port = port
        self.fd: Optional[int] = None
        try:
            self.fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        except OSError as e:
            raise OSError(
                f"시리얼 포트 {port} 열기 실패 ({e}). "
                f"케이블 연결 상태나 다른 터미널(screen/minicom 등) 점유 여부를 확인해 주세요."
            ) from e

        # Acquire exclusive lock if supported (macOS TIOCEXCL=0x2000740d, Linux=0x540c)
        tiocexcl = 0x2000740D if sys.platform == "darwin" else 0x540C
        try:
            fcntl.ioctl(self.fd, tiocexcl)
        except OSError as e:
            if e.errno == errno.EBUSY:
                os.close(self.fd)
                self.fd = None
                raise OSError(
                    f"시리얼 포트 {port} 가 이미 다른 프로세스에서 사용 중입니다 (EBUSY)."
                ) from e

        baud_map = {
            9600: termios.B9600,
            19200: termios.B19200,
            38400: termios.B38400,
            57600: termios.B57600,
            115200: termios.B115200,
            230400: termios.B230400,
        }
        bconst = baud_map.get(baud, termios.B115200)
        attrs = termios.tcgetattr(self.fd)
        attrs[0] = 0  # raw 8-bit RX (do not drop break/framing bytes so RX line state is visible)
        attrs[1] = 0
        attrs[2] = termios.CS8 | termios.CREAD | termios.CLOCAL
        if hasattr(termios, "CRTSCTS"):
            attrs[2] &= ~termios.CRTSCTS
        attrs[3] = 0
        attrs[4] = bconst
        attrs[5] = bconst
        attrs[6][termios.VMIN] = 0
        attrs[6][termios.VTIME] = 0
        termios.tcsetattr(self.fd, termios.TCSANOW, attrs)

        # Deassert DTR & RTS (macOS TIOCMBIC=_IOW('t',107,int)=0x8004746b, Linux=0x5417)
        tiocmbic = 0x8004746B if sys.platform == "darwin" else 0x5417
        try:
            fcntl.ioctl(self.fd, tiocmbic, struct.pack("I", 0x0002 | 0x0004))
        except OSError:
            pass
        self.purge()

    def purge(self) -> None:
        if self.fd is not None:
            try:
                termios.tcflush(self.fd, termios.TCIOFLUSH)
            except OSError:
                pass

    def write(self, data: bytes) -> int:
        if self.fd is None or not data:
            return 0
        mv = memoryview(data)
        total = 0
        deadline = time.monotonic() + 2.0
        while total < len(mv):
            if time.monotonic() >= deadline:
                break
            try:
                n = os.write(self.fd, mv[total:])
                if n > 0:
                    total += n
                else:
                    select.select([], [self.fd], [], 0.005)
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    break
                select.select([], [self.fd], [], 0.005)
            except OSError as e:
                if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                    if time.monotonic() >= deadline:
                        break
                    select.select([], [self.fd], [], 0.005)
                else:
                    raise
        return total

    def drain(self) -> None:
        if self.fd is not None:
            try:
                termios.tcdrain(self.fd)
            except OSError:
                pass

    def read_avail(self, max_len: int = 4096) -> bytes:
        if self.fd is None:
            return b""
        try:
            return os.read(self.fd, max_len)
        except BlockingIOError:
            return b""
        except OSError as e:
            if e.errno in (errno.EAGAIN, errno.EWOULDBLOCK):
                return b""
            raise

    def close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


SerialPort = Win32Serial if os.name == "nt" else PosixSerial


def open_serial(port: str, baud: int = BAUDRATE):
    return Win32Serial(port, baud) if os.name == "nt" else PosixSerial(port, baud)


def list_serial_ports() -> list[tuple[str, str]]:
    if os.name == "nt":
        import winreg

        ports: list[tuple[str, str]] = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DEVICEMAP\SERIALCOMM") as key:
                idx = 0
                while True:
                    try:
                        val_name, port_name, _ = winreg.EnumValue(key, idx)
                        ports.append((str(port_name), str(val_name)))
                        idx += 1
                    except OSError:
                        break
        except OSError:
            pass
        ports.sort(key=lambda x: int(x[0][3:]) if x[0].upper().startswith("COM") and x[0][3:].isdigit() else 999)
        return ports

    if sys.platform == "darwin":
        ignore_tokens = ("bluetooth", "wlan-debug", "debug-console", "iphone", "ipad", "airpods")
        candidates = sorted(glob.glob("/dev/cu.*"))
        usb_first: list[tuple[str, str]] = []
        others: list[tuple[str, str]] = []
        for dev in candidates:
            low = dev.lower()
            if any(tok in low for tok in ignore_tokens):
                continue
            if any(k in low for k in ("usbserial", "wchusbserial", "slab_usbtouart", "usbmodem")):
                usb_first.append((dev, "macOS USB-UART"))
            else:
                others.append((dev, "macOS Serial"))
        return usb_first + others

    ports_linux: list[tuple[str, str]] = []
    for pat in ("/dev/ttyUSB*", "/dev/ttyACM*"):
        for dev in sorted(glob.glob(pat)):
            ports_linux.append((dev, "Linux USB-UART"))
    return ports_linux


def select_port(requested: Optional[str]) -> str:
    if requested:
        return requested
    ports = list_serial_ports()
    if not ports:
        hint = "--port /dev/cu.usbserial-XXXX" if sys.platform == "darwin" else "--port COM3"
        raise RuntimeError(f"연결된 USB-UART 시리얼 포트를 찾지 못했습니다. `{hint}` 처럼 지정해 주세요.")
    if len(ports) == 1:
        print(f"[*] 시리얼 포트 자동 선택: {ports[0][0]} ({ports[0][1]})", flush=True)
        return ports[0][0]
    raise RuntimeError("여러 시리얼 포트가 있습니다. 연결한 어댑터를 확인하고 --port로 지정해 주세요.")


def log_msg(fp, msg: str) -> None:
    ts = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    fp.write((line + "\n").encode("utf-8"))
    fp.flush()


def send_and_expect(
    ser: Win32Serial,
    fp,
    frame: bytes,
    reply_type: int | None = None,
    seq: int = 0,
    timeout_s: float = 3.0,
    retransmit_s: float = 0.25,
) -> bytes | None:
    deadline = time.monotonic() + timeout_s
    rx = bytearray()
    next_tx = 0.0
    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_tx:
            write_all(ser, frame)
            next_tx = now + retransmit_s
        chunk = ser.read_avail(1024)
        if not chunk:
            time.sleep(0.0005)
            continue
        rx.extend(chunk)
        if len(rx) > 65536:
            raise RuntimeError("Serial response exceeded bounded receive buffer")
        if reply_type is None:
            state = control_ack(bytes(rx), frame)
            if state == ACK:
                return bytes(rx)
            if state == NAK:
                rx.clear()
                next_tx = 0.0
        else:
            hdr = bytes([reply_type, seq & 0xFF])
            if frame in rx:
                raise RuntimeError("TYPE request echoed instead of a device response")
            if reply_type == FRAME_TYPE:
                # TYPE has a fixed 15-byte wire reply. Scan complete candidates
                # after power-on noise; a later partial retry must not hide an
                # earlier complete reply. Never accept AA without frame CRC.
                offset = 0
                while (idx := rx.find(hdr, offset)) >= 0:
                    sub = bytes(rx[idx:idx + 15])
                    if (len(sub) == 15 and sub[-1] == ACK
                            and crc16_hisi(sub[:-3]) == int.from_bytes(sub[-3:-1], "big")):
                        if sub[2] not in (0x00, (~seq) & 0xff):
                            raise RuntimeError("Invalid TYPE response status")
                        return sub[2:-3]
                    offset = idx + 1
                continue
            idx = rx.rfind(hdr)
            if idx >= 0 and rx[-1] == ACK and len(rx) - idx >= 7:
                sub = bytes(rx[idx:-1])
                if crc16_hisi(sub[:-2]) == int.from_bytes(sub[-2:], "big"):
                    if sub[2] not in (0x00, (~seq) & 0xff):
                        raise RuntimeError("Invalid response sequence complement")
                    return sub[2:-2]
        if len(rx) > 65536:
            raise RuntimeError("Serial response exceeded bounded receive buffer")
    log_msg(fp, f"[!] Timeout waiting for reply (reply_type={reply_type}, rx={rx.hex()})")
    return None


def probe_bootrom_profile(ser, fp, timeout_s: float = 3.0) -> bool:
    """A power-transition AA is only a candidate until a valid TYPE follows."""
    payload = send_and_expect(ser, fp, make_type_req_fastboot_download(),
                              FRAME_TYPE, 0, timeout_s, 0.20)
    if payload is None:
        log_msg(fp, "[*] TYPE 미확인: 전원 노이즈/응답 지연일 수 있어 제한시간 내 BootROM 대기를 계속합니다.")
        ser.purge()
        return False
    verify_type_reply(payload)
    return True


def send_region(ser: Win32Serial, fp, addr: int, data: bytes, name: str) -> bool:
    size = len(data)
    log_msg(fp, f"[*] {name} 전송 중: addr={addr:#x}, size={size:#x} ({size:,d} B)...")
    if send_and_expect(ser, fp, make_head_req(size, addr), None, 0, 3.0, 0.25) is None:
        log_msg(fp, f"[!] {name}: HEAD 응답 없음")
        return False
    n = (size + 1023) // 1024
    t0 = time.monotonic()
    for i in range(n):
        part = data[i * 1024 : min((i + 1) * 1024, size)]
        dframe = make_frame(FRAME_DATA, i + 1, part)
        if send_and_expect(ser, fp, dframe, None, i + 1, 3.0, 0.30) is None:
            log_msg(fp, f"[!] {name}: DATA 청크 {i+1}/{n} 실패")
            return False
        if n > 15 and ((i + 1) % 50 == 0 or i + 1 == n):
            el = max(0.01, time.monotonic() - t0)
            kbps = (len(data[: (i + 1) * 1024]) / 1024.0) / el
            log_msg(fp, f"    -> {name}: {i+1}/{n} 청크 ({(i+1)*100.0/n:5.1f}%, {kbps:4.1f} KB/s)")
    tframe = make_frame(FRAME_TAIL, n + 1, b"")
    tail_rx = send_and_expect(ser, fp, tframe, None, n + 1, 3.0, 0.25)
    if tail_rx is None:
        log_msg(fp, f"[!] {name}: TAIL 실패")
        return False
    log_msg(fp, f"[+] {name} 전송 완료!")
    return True


def run_xcmd(
    ser: Win32Serial,
    fp,
    cmd: str,
    wait_eot: bool = True,
    timeout_s: float = 15.0,
    echo: bool = True,
) -> tuple[bool, str]:
    xh, xc = build_xhead_xcmd(cmd)
    hdr_line = f"\n>>> {cmd}\n"
    fp.write(hdr_line.encode("utf-8"))
    fp.flush()
    if echo:
        sys.stdout.write(hdr_line)
        sys.stdout.flush()

    rx_xh = bytearray()
    deadline = time.monotonic() + 3.0
    next_tx = 0.0
    while time.monotonic() < deadline:
        now = time.monotonic()
        if now >= next_tx:
            write_all(ser, xh)
            next_tx = now + 0.25
        c = ser.read_avail(1024)
        if c:
            rx_xh.extend(c)
            state = control_ack(bytes(rx_xh), xh)
            if state == ACK:
                if bytes(rx_xh) != bytes([ACK]):
                    raise RuntimeError("Unexpected trailing XHEAD response; stale command output")
                break
            if state == NAK:
                rx_xh.clear()
                next_tx = 0.0
        else:
            time.sleep(0.001)
    else:
        log_msg(fp, f"[!] XHEAD no ACK for {cmd!r}")
        return False, ""

    rx_xc = bytearray()
    deadline = time.monotonic() + 3.0
    ack_pos = -1
    # Executable commands are sent once: losing their ACK must not replay go/bootm.
    write_all(ser, xc)
    while time.monotonic() < deadline:
        c = ser.read_avail(4096)
        if c:
            rx_xc.extend(c)
            state = control_ack(bytes(rx_xc), xc)
            if state == ACK:
                ack_pos = 0
                break
            if state == NAK:
                return False, "XCMD rejected"
        else:
            time.sleep(0.001)
    else:
        log_msg(fp, f"[!] XCMD no ACK for {cmd!r}")
        return False, ""

    # Preserve any bytes batched in the same FTDI USB bulk-IN packet right after 0xAA!
    tail = bytearray(rx_xc[ack_pos + 1 :])
    if not wait_eot:
        if tail:
            fp.write(bytes(tail))
            fp.flush()
            sys.stdout.write(bytes(tail).replace(b"\x00", b"").decode("utf-8", "replace"))
            sys.stdout.flush()
        return True, ""

    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        markers = list(re.finditer(rb"(?m)^\[EOT\]\((OK|ERROR)\)\r?\n", tail))
        if markers:
            if len(markers) != 1 or tail[markers[0].end():].strip():
                raise RuntimeError("Ambiguous/stale EOT responses")
            ok = markers[0].group(1) == b"OK"
            txt = bytes(tail).replace(b"\x00", b"").decode("utf-8", "replace")
            fp.write(bytes(tail))
            fp.flush()
            if echo:
                sys.stdout.write(txt)
                sys.stdout.flush()
            return ok, txt
        c = ser.read_avail(4096)
        if c:
            tail.extend(c)
            if len(tail) > 1024 * 1024:
                raise RuntimeError("U-Boot command response exceeded 1 MiB")
        else:
            time.sleep(0.002)

    txt = bytes(tail).replace(b"\x00", b"").decode("utf-8", "replace")
    log_msg(fp, f"[!] Timeout waiting EOT for {cmd!r}: {txt!r}")
    return False, txt


def require_xcmd(ser, fp, cmd: str, **kwargs) -> str:
    ok, output = run_xcmd(ser, fp, cmd, **kwargs)
    if not ok:
        raise RuntimeError(f"Required U-Boot step failed: {cmd}; no boot handoff attempted")
    return output


def parse_boot_layout(data: bytes) -> dict:
    """Parse this board's Android-v0/FIP/ARM64-uImage/DTB chain, without magic scanning."""
    if not 0x10000 < len(data) <= MAX_BOOT_BYTES or data[:8] != b"ANDROID!":
        raise ValueError("Invalid or oversized Android boot image")
    k_size, _, r_size, r_addr, second, _, _, page, version, _ = struct.unpack_from("<10I", data, 8)
    if page != 16384 or version != 0 or second != 0 or not r_size or r_addr != DEFAULT_INITRD_START:
        raise ValueError("Unsupported boot header/layout")
    r_offset = page + ((k_size + page - 1) // page) * page
    if r_offset + r_size > len(data) or r_addr + r_size >= 0x0fff0000:
        raise ValueError("Ramdisk range exceeds image or reserved RAM boundary")
    if struct.unpack_from("<I", data, page)[0] != 0xaa640001:
        raise ValueError("Missing FIP ToC")
    bl33_uuid = bytes.fromhex("d6d0eea7fcead54b97829934f234b6e4")
    entries = []
    for i in range(3):
        uuid, off, size, flags = struct.unpack_from("<16sQQQ", data, page + 16 + i * 40)
        if uuid == bl33_uuid:
            entries.append((off, size))
    if len(entries) != 1:
        raise ValueError("FIP must contain exactly one BL33 entry")
    offset, size = entries[0]
    if offset < 136 or size < 104 or offset + size > k_size:
        raise ValueError("BL33 outside kernel FIP")
    uoff = page + offset
    magic, _, _, image_size, load, entry, _, _, arch, _, compression = struct.unpack_from(">7I4B", data, uoff)
    if magic != 0x27051956 or arch != 22 or compression != 0 or load != 0x04000000 or entry != load:
        raise ValueError("Expected an uncompressed ARM64 uImage at 0x04000000")
    dtb_offset = uoff + 64 + image_size
    if dtb_offset + 40 > page + offset + size:
        raise ValueError("Appended DTB is outside BL33")
    dtb_magic, dtb_size = struct.unpack_from(">II", data, dtb_offset)
    if dtb_magic != 0xd00dfeed or not 40 <= dtb_size <= 0x5000:
        raise ValueError("Invalid DTB header/size")
    if dtb_offset + dtb_size > page + offset + size or dtb_offset + 0x5000 > r_offset:
        raise ValueError("DTB expansion would overwrite ramdisk")
    return {"dtb_offset": dtb_offset, "initrd_start": r_addr, "initrd_end": r_addr + r_size,
            "ramdisk_offset": r_offset, "ramdisk_bytes": r_size}


def verify_file(path: Path, entry: dict, limit: int) -> bytes:
    size = entry.get("bytes")
    digest = entry.get("sha256", "")
    if type(size) is not int or not 0 < size <= limit or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Manifest requires bounded bytes and SHA-256")
    if not path.is_file() or path.stat().st_size != size:
        raise ValueError(f"Missing/size-mismatched payload: {path.name}")
    data = path.read_bytes()
    if len(data) != size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"SHA-256 mismatch: {path.name}")
    return data


def load_payload(here: Path, image_name: str, manifest_path: Path | None = None) -> dict:
    validate_image_name(image_name)
    if manifest_path is None and (here / "LAUNCH_MANIFEST.json").is_file():
        manifest_path = here / "LAUNCH_MANIFEST.json"
    overlay = None
    if manifest_path is not None:
        manifest_path = manifest_path.resolve()
        manifest = json.loads(manifest_path.read_text())
        if manifest.get("schema") != 1:
            raise ValueError("Unsupported launch manifest schema")
        boot = manifest["boot_image"]
        if boot["usb_name"] != image_name:
            raise ValueError("--image does not match launch manifest usb_name")
        image_path = manifest_path.parent / boot["path"]
        fb_entry = manifest["fastboot"]
        fastboot_path = manifest_path.parent / fb_entry["path"]
        fastboot = verify_file(fastboot_path, fb_entry, EXPECTED_FASTBOOT_LEN)
        if hashlib.sha256(fastboot).hexdigest() != EXPECTED_FASTBOOT_SHA256:
            raise ValueError("Launch manifest does not pin the known signed fastboot")
        overlay = manifest.get("overlay")
        overlay_base = manifest_path.parent
    else:
        # Compatibility is limited to the hash-pinned, saved November 26 bundle.
        manifest = json.loads((here / "LIVE_USB_MANIFEST.json").read_text())
        files = manifest["mbr_partitions"]["sda1_fat32_selfboot"]["files"]
        if image_name != "recovery.img":
            raise ValueError("Alternate images require an explicit launch manifest")
        boot = files[image_name]
        image_path = here / "p1-fat32-root" / image_name
        fastboot_path = here / "p1-fat32-root" / "fastboot.bin"
        verify_file(fastboot_path, files["fastboot.bin"], EXPECTED_FASTBOOT_LEN)
        if boot.get("sha256") != "422c2de84de03ea0bdb5e6f1e228bd3709597880fb2ebb6665de3a1fb051aa8e":
            raise ValueError("Unrecognized legacy payload; supply a launch manifest")
        overlay = {"path": "preinit-v2-overlay.bin", "bytes": 3416, "sha256": LEGACY_OVERLAY_SHA256,
                   "ram_offset": 0x01eb0148, "expected_original_ramdisk_bytes": 0x0016c308}
        overlay_base = here
    data = verify_file(image_path, boot, MAX_BOOT_BYTES)
    layout = parse_boot_layout(data)
    crc = binascii.crc32(data) & 0xffffffff
    if manifest_path is not None:
        for key in ("dtb_offset", "initrd_start", "initrd_end"):
            if type(boot.get(key)) is not int or boot[key] != layout[key]:
                raise ValueError(f"Manifest {key} disagrees with parsed boot image")
        declared_crc = boot.get("usb_crc32")
        if declared_crc not in (crc, f"{crc:08x}", f"0x{crc:08x}"):
            raise ValueError("Manifest usb_crc32 disagrees with SHA-pinned image")
    result = {**layout, "path": image_path, "fastboot_path": fastboot_path, "usb_name": image_name,
              "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), "usb_crc32": crc,
              "overlay": None}
    if overlay is not None:
        ob = verify_file(overlay_base / overlay["path"], overlay, 0x4000)
        off = overlay.get("ram_offset")
        if off != 0x01eb0148 or len(ob) % 4 or layout["ramdisk_bytes"] != overlay.get("expected_original_ramdisk_bytes"):
            raise ValueError("Unsupported legacy overlay layout")
        if layout["ramdisk_offset"] != 0x01d44000 or off + len(ob) > len(data):
            raise ValueError("Overlay exceeds original ramdisk padding")
        changed = bytearray(data)
        changed[off:off + len(ob)] = ob
        new_size = off + len(ob) - layout["ramdisk_offset"]
        struct.pack_into("<I", changed, 16, new_size)
        result["overlay"] = {"data": ob, "ram_offset": off, "ramdisk_bytes": new_size,
                             "result_crc32": binascii.crc32(changed) & 0xffffffff}
    return result


def verify_usb_crc(ser, fp, payload: dict, expected: int | None = None) -> None:
    ok, output = run_xcmd(ser, fp, f"crc32 {USB_LOAD_ADDR:#010x} {payload['bytes']:#x}", timeout_s=30)
    if not ok:
        raise RuntimeError(f"Required U-Boot step failed: crc32; no boot handoff attempted")
    matches = re.findall(r"(?im)^CRC32 for\s+([0-9a-f]{8})\s+\.\.\.\s+([0-9a-f]{8})\s+==>\s*([0-9a-f]{8})\s*$", output)
    wanted = (USB_LOAD_ADDR, USB_LOAD_ADDR + payload["bytes"] - 1,
              payload["usb_crc32"] if expected is None else expected)
    if len(matches) != 1 or tuple(int(v, 16) for v in matches[0]) != wanted:
        raise RuntimeError("USB RAM payload CRC32/range does not match local SHA-256-pinned payload")


def verify_chosen(output: str, start: int, end: int, bootargs: str) -> None:
    if re.findall(r'bootargs\s*=\s*"([^"\r\n]*)";', output) != [bootargs]:
        raise RuntimeError("FDT bootargs readback mismatch")
    for name, expected in (("linux,initrd-start", start), ("linux,initrd-end", end)):
        cells = re.findall(re.escape(name) + r"\s*=\s*<\s*(0x[0-9a-fA-F]+)\s*>;", output)
        # This saved vendor U-Boot prints these cells in native endian order.
        swapped = int.from_bytes(expected.to_bytes(4, "little"), "big")
        if len(cells) != 1 or int(cells[0], 16) not in (expected, swapped):
            raise RuntimeError(f"FDT {name} readback mismatch")


def stop_usb_for_handoff(ser, fp) -> None:
    """Stop vendor USB and read back the physical controller/PHY reset bits."""
    ok, output = run_xcmd(ser, fp, "usb stop", timeout_s=5)
    if not ok:
        # cmd_usb.c returns before usb_stop() in this one documented case.
        # A third argument selects serial stdin in RAM then calls usb_stop().
        # Never treat an arbitrary ERROR (or an echoed phrase) as success.
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        if lines != ["USB not stopped: usbkbd still using USB", "[EOT](ERROR)"]:
            raise RuntimeError("Required U-Boot step failed: usb stop; no boot handoff attempted")
        log_msg(fp, "[*] usbkbd가 USB 정지를 막음: RAM 콘솔을 serial로 전환하여 정지 후 상태를 검증합니다.")
        require_xcmd(ser, fp, "usb stop force", timeout_s=5)
    # Pinned fastboot's usb_cpu_stop @0x00c7ee30 matches SDK hiusb-hi3798cv2x.c:
    # CRG46 sets BUS/UTMI0/HOST-PHY reset (0x13000), CRG47 PHY reset (0x210).
    # Read always-on CRG registers, not a reset/gated EHCI register block.
    output = require_xcmd(ser, fp, "md.l 0xf8a220b8 2")
    rows = re.findall(r"(?im)^f8a220b8:\s+([0-9a-f]{8})\s+([0-9a-f]{8})(?:\s+[^\r\n]*)?\r?$", output)
    if len(rows) != 1:
        raise RuntimeError("USB reset register readback missing or ambiguous; no boot handoff attempted")
    crg46, crg47 = (int(word, 16) for word in rows[0])
    if (0xffffffff in (crg46, crg47) or crg46 & 0x13000 != 0x13000
            or crg47 & 0x210 != 0x210):
        raise RuntimeError("USB controller/PHY reset not asserted; no boot handoff attempted")
    log_msg(fp, "[+] USB controller/PHY reset bits verified; RAM payload handoff may proceed.")


def prepare_usb_handoff(ser, fp, payload: dict, bootargs: str, keep_ir: bool = False,
                        usb_device: str | None = None) -> None:
    """All required checks complete before the caller may send bootm."""
    validate_bootargs(bootargs)
    require_xcmd(ser, fp, "usb reset", timeout_s=20)
    choices = (usb_device,) if usb_device else ("0:1", "1:1")
    found = []
    for device in choices:
        ok, output = run_xcmd(ser, fp, f"fatls usb {device}", timeout_s=8)
        rows = re.findall(r"(?im)^\s*(\d+)\s+" + re.escape(payload["usb_name"]) + r"\s*$", output)
        if ok and len(rows) == 1 and int(rows[0]) == payload["bytes"]:
            found.append(device)
    if len(found) != 1:
        raise RuntimeError("Expected one USB partition with exact payload name/size; use --usb-device if ambiguous")
    output = require_xcmd(ser, fp, f"fatload usb {found[0]} {USB_LOAD_ADDR:#010x} {payload['usb_name']} {payload['bytes']:#x}", timeout_s=45)
    counts = re.findall(r"(?m)^\s*(\d+) bytes read(?: in [^\r\n]*)?\s*$", output)
    if len(counts) != 1 or int(counts[0]) != payload["bytes"]:
        raise RuntimeError("USB load did not report the exact payload byte count")
    verify_usb_crc(ser, fp, payload)
    stop_usb_for_handoff(ser, fp)
    end = payload["initrd_end"]
    overlay = payload["overlay"]
    if overlay:
        words = struct.unpack(f"<{len(overlay['data']) // 4}I", overlay["data"])
        base = USB_LOAD_ADDR + overlay["ram_offset"]
        for offset in range(0, len(words), 25):
            commands = [f"mw.l {base + (offset + i) * 4:#010x} {word:#010x}"
                        for i, word in enumerate(words[offset:offset + 25])]
            require_xcmd(ser, fp, "; ".join(commands), echo=False)
        require_xcmd(ser, fp, f"mw.l 0x01000010 {overlay['ramdisk_bytes']:#010x}", echo=False)
        verify_usb_crc(ser, fp, payload, overlay["result_crc32"])
        end = payload["initrd_start"] + overlay["ramdisk_bytes"]
    require_xcmd(ser, fp, f"setenv bootargs {bootargs}")
    require_xcmd(ser, fp, "setenv bootargs_2G mem=1983M")
    require_xcmd(ser, fp, f"fdt addr {USB_LOAD_ADDR + payload['dtb_offset']:#010x} 0x5000")
    nodes = ["mmc@9830000"] + ([] if keep_ir else ["ir@8001000"])
    for node in nodes:
        path = f"/soc@f0000000/{node}"
        require_xcmd(ser, fp, f"fdt set {path} status disabled")
        output = require_xcmd(ser, fp, f"fdt print {path}")
        if re.findall(r'(?m)^\s*status\s*=\s*"([^"\r\n]*)";', output) != ["disabled"]:
            raise RuntimeError(f"FDT isolation readback failed for {node}")
    require_xcmd(ser, fp, f"fdt chosen {payload['initrd_start']:#010x} {end:#010x}")
    verify_chosen(require_xcmd(ser, fp, "fdt print /chosen"), payload["initrd_start"], end, bootargs)


# Exact ARM32 RAM stubs (verified with llvm-objdump --triple=armv7a-none-eabi):
# 1) 0x02000000: Clean D-cache lines for patched printf (0x00c17664) & LCD stub (0x02000100..0x02000144),
#    then invalidate entire I-cache (ICIALLU) + DSB + ISB.
CACHE_SYNC_WORDS = [
    0xE59F002C,  # 0x00: ldr r0, [pc, #0x2c] -> 0x34 (0x00c17664)
    0xEE070F3A,  # 0x04: mcr p15, 0, r0, c7, c10, 1 (DCCMVAC)
    0xE59F0028,  # 0x08: ldr r0, [pc, #0x28] -> 0x38 (0x02000100)
    0xEE070F3A,  # 0x0c: mcr p15, 0, r0, c7, c10, 1
    0xE2800020,  # 0x10: add r0, r0, #32
    0xEE070F3A,  # 0x14: mcr p15, 0, r0, c7, c10, 1
    0xE2800020,  # 0x18: add r0, r0, #32
    0xEE070F3A,  # 0x1c: mcr p15, 0, r0, c7, c10, 1
    0xE3A00000,  # 0x20: mov r0, #0
    0xEE070F15,  # 0x24: mcr p15, 0, r0, c7, c5, 0  (ICIALLU)
    0xF57FF04F,  # 0x28: dsb sy
    0xF57FF06F,  # 0x2c: isb sy
    0xE12FFF1E,  # 0x30: bx lr
    0x00C17664,  # 0x34: literal 0
    0x02000100,  # 0x38: literal 1
]

# 2) 0x02000100: Safe 1920x1080 LCD init (`HI_DRV_LOG_Init` + `HI_UNF_PDM_Init` + `Logo_Main(1, 0)` +
#    `RTD2313E DDC/CI Brightness(125)`) — returns 0 cleanly WITHOUT calling `Android_Main`!
LCD_INIT_WORDS = [
    0xE92D4010,  # 0x100: push {r4, lr}
    0xE59F402C,  # 0x104: ldr r4, [pc, #0x2c] -> 0x138 (0x00c2308c HI_DRV_LOG_Init)
    0xE12FFF34,  # 0x108: blx r4
    0xE59F4028,  # 0x10c: ldr r4, [pc, #0x28] -> 0x13c (0x00c3778c HI_UNF_PDM_Init)
    0xE12FFF34,  # 0x110: blx r4
    0xE3A00001,  # 0x114: mov r0, #1
    0xE3A01000,  # 0x118: mov r1, #0
    0xE59F401C,  # 0x11c: ldr r4, [pc, #0x1c] -> 0x140 (0x00c22db8 Logo_Main)
    0xE12FFF34,  # 0x120: blx r4
    0xE3A0007D,  # 0x124: mov r0, #125
    0xE59F4014,  # 0x128: ldr r4, [pc, #0x14] -> 0x144 (0x00c24254 RTD2313E brightness)
    0xE12FFF34,  # 0x12c: blx r4
    0xE3A00000,  # 0x130: mov r0, #0
    0xE8BD8010,  # 0x134: pop {r4, pc}
    0x00C2308C,  # 0x138
    0x00C3778C,  # 0x13c
    0x00C22DB8,  # 0x140
    0x00C24254,  # 0x144
]


def run_selftest(fastboot_path: Path) -> int:
    fb = verify_file(fastboot_path, {"bytes": EXPECTED_FASTBOOT_LEN,
                                    "sha256": EXPECTED_FASTBOOT_SHA256}, EXPECTED_FASTBOOT_LEN)
    sha = hashlib.sha256(fb).hexdigest()
    h0 = make_head_req(0, 0)
    if h0.hex() != "fe00ff010000000000000000b8a0" or ACK in h0:
        raise ValueError("Unexpected BootROM interrupt frame")
    t0 = make_type_req_fastboot_download()
    if t0[:12] != bytes.fromhex("bd00ff010000000100000000"):
        raise ValueError("Unexpected BootROM TYPE frame")
    for bad in ("sf write 0x1000000 0 0x1000", "mmc write 0 0x1000000 0 10", "saveenv", "otp write"):
        try:
            build_xhead_xcmd(bad)
            raise AssertionError(f"안전 차단기 누락: {bad}")
        except ValueError:
            pass
    print(f"[PASS] fastboot.bin ({len(fb):,d} B, SHA-256={sha[:16]}...), LibBootrom 패킷 및 안전 차단기 검증 통과!")
    return 0


def main() -> int:
    here = Path(__file__).resolve().parent
    default_fb = here / "p1-fat32-root" / "fastboot.bin"
    if not default_fb.is_file():
        alt_fb = here.parents[2] / "bootloader-analysis/usb-selfboot-phaseC/usb-root/fastboot.bin"
        if alt_fb.is_file():
            default_fb = alt_fb

    ap = argparse.ArgumentParser(
        description="CT1105-SB 무플래싱·무저항 UART0 콜드부트 런처 v3 (LineageOS 23.2 Live-USB)"
    )
    ap.add_argument("-p", "--port", help="시리얼 포트 (예: macOS /dev/cu.usbserial-*, Windows COM3; 미지정 시 자동 탐색)")
    ap.add_argument("-f", "--fastboot", type=Path, help="순정 서명 fastboot.bin 경로 (기본: manifest)")
    ap.add_argument("--payload-manifest", type=Path, help="schema 1 LAUNCH_MANIFEST.json")
    ap.add_argument("--usb-device", choices=("0:1", "1:1"), help="보드에 연결한 USB 파티션; 내용도 검증함")
    ap.add_argument("--image", default="recovery.img", help="부팅할 USB 이미지 (기본: recovery.img, GPU 테스트: recovery-panfrost.img)")
    ap.add_argument("--bootargs", help="명시 커널 커맨드라인; --verbose-boot보다 우선하며 Live-USB 격리 필수값은 검증")
    ap.add_argument("--verbose-boot", action="store_true", help="기존 상세 프로필(loglevel=7, printk.devkmsg=on); 기본은 level 0..4 출력과 devkmsg ratelimit")
    ap.add_argument("--keep-ir", action="store_true", help="ir@8001000 노드 유지 (기본: 부트 인터럽트 스톰 방지를 위해 비활성화)")
    ap.add_argument("--keep-emmc", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--no-lcd-init", action="store_true", help="U-Boot 1080p Logo_Main 초기화 생략")
    ap.add_argument("--no-monitor", action="store_true", help="bootm 직후 종료")
    ap.add_argument("--selftest", action="store_true", help="로컬 payload/manifest/헤더/패킷 검증만 수행; 장치 열지 않음")
    ap.add_argument("--console", action="store_true", help="대화형 UART 입력 허용 (기본은 수신만; 셸 입력은 런처 명령 검증 범위 밖)")
    ap.add_argument("--capture-timeout", type=float, default=120, help="BootROM 포착 제한 초 (기본 120)")
    ap.add_argument("--monitor-seconds", type=float, default=600, help="handoff 이후 수신 제한 초 (기본 600)")
    args = ap.parse_args()
    args.bootargs = resolve_bootargs(args.bootargs, args.verbose_boot)

    if args.selftest:
        validate_bootargs(args.bootargs)
        payload = load_payload(here, args.image, args.payload_manifest)
        result = run_selftest(args.fastboot or payload["fastboot_path"])
        print(f"[PASS] 로컬 payload {payload['usb_name']}: {payload['bytes']} B, "
              f"SHA-256={payload['sha256']}, CRC32={payload['usb_crc32']:08x}; "
              f"DTB offset={payload['dtb_offset']:#x}. 장치 접근·실기 부팅 검증 없음.")
        return result

    if args.keep_emmc:
        ap.error("이 런처는 --keep-emmc를 허용하지 않습니다. 내장 저장소 격리는 필수입니다.")
    if not (0 < args.capture_timeout <= 600 and 0 < args.monitor_seconds <= 3600):
        ap.error("capture-timeout: 0..600초, monitor-seconds: 0..3600초 범위가 필요합니다.")
    validate_bootargs(args.bootargs)
    payload = load_payload(here, args.image, args.payload_manifest)
    args.fastboot = args.fastboot or payload["fastboot_path"]

    if not args.fastboot.is_file():
        print(f"[!] 순정 fastboot.bin 없음: {args.fastboot}", file=sys.stderr)
        return 2

    fb_bytes = args.fastboot.read_bytes()
    fb_sha = hashlib.sha256(fb_bytes).hexdigest()
    if len(fb_bytes) != EXPECTED_FASTBOOT_LEN or fb_sha != EXPECTED_FASTBOOT_SHA256:
        print(f"[!] 안전 중단: fastboot.bin 무결성 불일치 ({fb_sha})", file=sys.stderr)
        return 2

    dtb_ram_addr = USB_LOAD_ADDR + payload["dtb_offset"]
    initrd_start, initrd_end = payload["initrd_start"], payload["initrd_end"]
    port_name = select_port(args.port)

    log_dir = here / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_path = log_dir / f"uart-coldboot-{datetime.datetime.now().strftime('%Y%m%d-%H%M%S')}.log"

    ser = open_serial(port_name, BAUDRATE)
    interrupt_frame = make_head_req(0, 0)

    try:
        with open(log_path, "wb") as fp:
            log_msg(fp, "======================================================================")
            log_msg(fp, " CT1105-SB 무플래싱 UART0 콜드부트 런처 v3 (LineageOS 23.2 / Linux 6.12.96)")
            log_msg(fp, f" - 포트: {port_name} @ {BAUDRATE} 8N1 | 외장 저장소 부팅; 내장 eMMC 격리 확인 필수")
            log_msg(fp, f" - 이미지: {args.image} (DTB={dtb_ram_addr:#010x}, initrd={initrd_start:#010x}..{initrd_end:#010x})")
            log_msg(fp, f" - 로그: {log_path}")
            log_msg(fp, " [대기 중] 보드 12V 전원을 뺐다가 3초 뒤 다시 꽂아 주세요! (USB는 보드에 꽂아 두세요)")
            log_msg(fp, "======================================================================")

            rx_ascii = bytearray()
            idle_gap_s = 0.0045 if os.name == "nt" else 0.0022
            capture_deadline = time.monotonic() + args.capture_timeout
            while True:
                connected = False
                unpowered_hits = 0
                unpowered_logged = False
                spi_seen_at = 0.0
                any_rx_at = 0.0
                any_rx_buf = bytearray()
                nak_hits = 0
                while not connected:
                    if time.monotonic() >= capture_deadline:
                        raise TimeoutError("BootROM 포착 제한시간 초과; 전송 중지")
                    # 1.21ms frame + ~2.5-3.3ms clean idle HIGH gap guarantees clean PL011 framing
                    # right through "Bootrom start\r\nBoot Media: SPI\r\n" when LibBootrom opens its RX window!
                    # On macOS AppleUSBFTDI, ser.drain() (tcdrain) prevents non-blocking tty write coalescing.
                    write_all(ser, interrupt_frame)
                    ser.drain()
                    t_end = time.monotonic() + idle_gap_s
                    while time.monotonic() < t_end:
                        inc = ser.read_avail(512)
                        if not inc:
                            time.sleep(0.0003)
                            continue
                        if ACK in inc and b"\xfe\x00\xff" not in inc:
                            connected = True
                            log_msg(fp, f"[!!!] LibBootrom 진입 성공! (0xAA ACK 수신: {inc.hex(' ')})")
                            break
                        if b"\xfe\x00\xff" in inc:
                            if not unpowered_logged:
                                unpowered_logged = True
                                log_msg(fp, "[!] TX/RX 루프백 신호 감지됨 — UART 배선(RX/TX)을 확인해 주세요.")
                            continue
                        if NAK in inc:
                            nak_hits += inc.count(NAK)
                        if any_rx_at == 0.0:
                            any_rx_at = time.monotonic()
                        if len(any_rx_buf) < 256:
                            any_rx_buf.extend(inc[: 256 - len(any_rx_buf)])
                        if all(b < 0x20 or b in (0x20, 0x40) for b in inc):
                            unpowered_hits += 1
                            if unpowered_hits == 25 and not unpowered_logged:
                                unpowered_logged = True
                                log_msg(fp, "[*] 보드 12V 전원 분리 감지됨 (UART 연결 정상) — 3초 뒤 12V를 다시 꽂아 주세요.")
                        if any(x >= 0x20 for x in inc):
                            rx_ascii.extend(inc)
                            if len(rx_ascii) > 2048:
                                del rx_ascii[:-1024]
                            if spi_seen_at == 0.0 and (
                                b"Bootrom" in rx_ascii
                                or b"Boot Media" in rx_ascii
                                or b"Decrypt auxiliary" in rx_ascii
                            ):
                                spi_seen_at = time.monotonic()
                    now_m = time.monotonic()
                    if not connected and spi_seen_at > 0.0 and (now_m - spi_seen_at) >= 0.35:
                        snippet = bytes(rx_ascii).replace(b"\x00", b"").decode("utf-8", "replace").strip()
                        log_msg(
                            fp,
                            f"[!] SPI 부팅 진행 감지 (nak={nak_hits}, rx={snippet!r}) — 대기 유지 중! 12V를 뺐다 3초 뒤 다시 꽂아 주세요.",
                        )
                        spi_seen_at = 0.0
                        any_rx_at = 0.0
                        any_rx_buf.clear()
                        nak_hits = 0
                        unpowered_hits = 0
                        unpowered_logged = False
                        rx_ascii.clear()
                    elif not connected and any_rx_at > 0.0 and not unpowered_logged and (now_m - any_rx_at) >= 0.45:
                        log_msg(
                            fp,
                            f"[*] UART RX 신호 수신됨 ({len(any_rx_buf)}B, hex={any_rx_buf[:32].hex(' ')}) — 대기 유지 중",
                        )
                        any_rx_at = 0.0
                        any_rx_buf.clear()

                time.sleep(0.03)
                ser.purge()

                if not probe_bootrom_profile(ser, fp):
                    rx_ascii.clear()
                    continue
                log_msg(fp, "[+] BootROM TYPE 응답이 측정된 Hi3798CV200 프로필과 일치합니다.")
                send_and_expect(ser, fp, make_board_req(), FRAME_BOARD, 0, 3.0, 0.20)
                time.sleep(0.02)
                ser.purge()

                if not send_region(ser, fp, 0x0, fb_bytes[0x0000:0x3000], "1/3 HEAD+Param+TableTV.reg"):
                    raise RuntimeError("HEAD/parameter transfer failed; stop and inspect before retry")
                if not send_region(ser, fp, 0x3000, fb_bytes[0x3000:0x6400], "2/3 Auxcode (DDR4 트레이닝)"):
                    raise RuntimeError("Auxcode transfer failed; stop and inspect before retry")

                time.sleep(0.55)
                post_aux = ser.read_avail(8192)
                ser.purge()
                if post_aux:
                    aux_txt = post_aux.replace(b"\x00", b"").decode("utf-8", "replace").strip()
                    log_msg(fp, f"[Auxcode 출력]:\n{aux_txt}")

                if not send_region(ser, fp, 0x0, fb_bytes[0x0000:0x49400], "3/3 순정 서명 fastboot.bin (DDR)"):
                    raise RuntimeError("Fastboot transfer failed; stop and inspect before retry")
                break

            time.sleep(0.45)
            ser.purge()

            log_msg(fp, "[*] RAM 전용 U-Boot printf 언뮤트 및 1920x1080 LCD 스텁 적재 중...")
            require_xcmd(ser, fp, "mw.l 0x00c17664 0xea000001", echo=False)
            for idx, w in enumerate(LCD_INIT_WORDS):
                require_xcmd(ser, fp, f"mw.l {0x02000100 + idx * 4:#010x} {w:#010x}", echo=False)
            for idx, w in enumerate(CACHE_SYNC_WORDS):
                require_xcmd(ser, fp, f"mw.l {0x02000000 + idx * 4:#010x} {w:#010x}", echo=False)
            require_xcmd(ser, fp, "go 0x02000000", echo=False)

            require_xcmd(ser, fp, "version")
            # Read-only diagnostic snapshot of IR registers (0xf8001000) before Linux boots
            require_xcmd(ser, fp, "md.l 0xf8001000 16")

            if not args.no_lcd_init:
                log_msg(fp, "[*] 11.6인치 1920x1080 VDP G0 + RTD2313E 디스플레이 점등 중 (Logo_Main)...")
                require_xcmd(ser, fp, "go 0x02000100", timeout_s=12.0)

            prepare_usb_handoff(ser, fp, payload, args.bootargs, args.keep_ir, args.usb_device)
            log_msg(fp, "[*] 검증된 외장 이미지로 ARM64 커널 / ARM32 Android handoff 요청")
            require_xcmd(ser, fp, f"bootm {USB_LOAD_ADDR:#010x}", wait_eot=False)
            log_msg(fp, "[+] bootm 전송 ACK 확인. Android 부팅 완료 판정은 아직 하지 않았습니다.")

            if args.no_monitor:
                return 0

            stop_evt = threading.Event()

            def stdin_tx() -> None:
                while not stop_evt.is_set():
                    try:
                        line = sys.stdin.readline()
                        if not line:
                            break
                        write_all(ser, line.replace("\n", "\r\n").encode("utf-8", "replace"))
                    except Exception:
                        break

            if args.console and sys.stdin:
                threading.Thread(target=stdin_tx, daemon=True).start()

            monitor_deadline = time.monotonic() + args.monitor_seconds
            try:
                while time.monotonic() < monitor_deadline:
                    d = ser.read_avail(4096)
                    if d:
                        fp.write(d)
                        fp.flush()
                        sys.stdout.write(d.replace(b"\x00", b"").decode("utf-8", "replace"))
                        sys.stdout.flush()
                    else:
                        time.sleep(0.01)
                log_msg(fp, "[*] 수신 제한시간 종료. 이 종료 코드는 Android 부팅 완료를 뜻하지 않습니다.")
                return 0
            finally:
                stop_evt.set()
    except (OSError, ValueError, RuntimeError) as error:
        print(f"[!] 중단: {error}. 기기에 추가 명령을 보내지 않습니다.", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\n[*] 사용자에 의해 종료되었습니다.")
        return 130
    finally:
        ser.close()


if __name__ == "__main__":
    raise SystemExit(main())
