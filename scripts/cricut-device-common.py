#!/usr/bin/python3
"""Native Linux CricutDevice (DeviceCommon / CNV2) bridge — no Wine.

Speaks the Electron plugin stdio framing used with --new-comm-lib:
  request  : u32le length + AES-256-ECB(zero-padded PBCommonBridge)
  response : u32le length + plaintext PBCommonBridge

AES key is published by the Electron crypto hook into
CRICUT_BRIDGE_AES_KEY_FILE (hex) as createCipheriv runs.
"""
from __future__ import annotations

import os
import select
import signal
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

_PYPROTO = Path("/usr/lib/chatgpt/pyproto")
if _PYPROTO.is_dir() and str(_PYPROTO) not in sys.path:
    sys.path.insert(0, str(_PYPROTO))

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory  # noqa: E402

try:
    import ctypes

    libc = ctypes.CDLL("libc.so.6", use_errno=True)
    libc.prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
except Exception:
    pass


def _exit(_signum=None, _frame=None):
    os._exit(0)


for _sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGPIPE):
    try:
        signal.signal(_sig, _exit)
    except Exception:
        pass

CRICUT_VID = 0x20D3
EXPLORE3_PID = 0x0026
# Explore 3 == Helium2 in NativeModel.PBMachineType
HELIUM2_MT = 10
MC_EXPLORER = 0
USB_CT = 2
PRESENT = 1

LOG_DIR = Path(os.environ.get("CRICUT_HELPER_LOG_DIR", "/tmp/cricut-helper-logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / f"cricut-device-common.{os.getpid()}.log"
KEY_CANDIDATES = [
    Path(p)
    for p in (
        os.environ.get("CRICUT_BRIDGE_AES_KEY_FILE"),
        str(LOG_DIR / "bridge-aes.key"),
        "/tmp/cricut-bridge-aes.key",
    )
    if p
]
DESC_CANDIDATES = [
    Path(os.environ["CRICUT_DEVICE_COMMON_DESC"])
    if os.environ.get("CRICUT_DEVICE_COMMON_DESC")
    else None,
    Path(__file__).resolve().with_name("cricut_device_common.desc"),
    Path("/home/g/Projects/rea-cricut/scripts/cricut_device_common.desc"),
]

# PBMethodAction
GET_PLUGIN_VERSION_MA = 9
STARTUP_BRIDGE_MA = 12
STOP_BRIDGE_MA = 13
DEVICES_ENUMERATE_START = 37
DEVICES_ENUMERATE_STOP = 38
DEVICES_ENUMERATE = 39
DEVICES_OPEN_DEVICE = 40
DEVICES_CLOSE_DEVICE = 41
DEVICES_OPEN_DEVICE_STATUS = 42


def log(msg: str) -> None:
    line = f"{time.strftime('%H:%M:%S')} {msg}\n"
    try:
        with LOG_PATH.open("a") as fh:
            fh.write(line)
    except Exception:
        pass
    try:
        sys.stderr.write(line)
        sys.stderr.flush()
    except Exception:
        pass


def load_bridge_classes():
    desc_path = next((p for p in DESC_CANDIDATES if p and p.is_file()), None)
    if not desc_path:
        raise SystemExit("cricut_device_common.desc not found")
    fds = descriptor_pb2.FileDescriptorSet()
    fds.ParseFromString(desc_path.read_bytes())
    pool = descriptor_pool.DescriptorPool()
    # Dependency order matters.
    order = [
        "NativeModel.Devices.proto",
        "NativeModel.Machines.proto",
        "NativeModel.BridgeEnums.proto",
        "NativeModel.Learning.proto",
        "NativeModel.Analytics.proto",
        "NativeModel.CustomerTheta.proto",
        "NativeModel.Backlash.proto",
        "NativeModel.Force.proto",
        "NativeModel.Commands.proto",
        "NativeModel.Bridge.proto",
    ]
    by = {f.name: f for f in fds.file}
    for name in order:
        pool.Add(by[name])
    get = (
        message_factory.GetMessageClass
        if hasattr(message_factory, "GetMessageClass")
        else message_factory.MessageFactory(pool).GetPrototype
    )
    return (
        get(pool.FindMessageTypeByName("NativeModel.Bridge.PBCommonBridge")),
        get(pool.FindMessageTypeByName("NativeModel.Bridge.PBCricutDeviceSerialized")),
    )


Bridge, Device = load_bridge_classes()

_out_lock = threading.Lock()
_parent = os.getppid()
_aes_key: bytes | None = None
_enumerate = False
_open_serial: str | None = None


def aes_ecb(data: bytes, encrypt: bool) -> bytes:
    global _aes_key
    if _aes_key is None:
        raise RuntimeError("AES key not ready")
    if len(data) % 16 != 0:
        raise ValueError(f"AES block align {len(data)}")
    # Prefer OpenSSL CLI — always present on this host; no Python AES deps.
    args = [
        "openssl",
        "enc",
        "-aes-256-ecb",
        "-nopad",
        "-K",
        _aes_key.hex(),
    ]
    if not encrypt:
        args.insert(2, "-d")
    proc = subprocess.run(args, input=data, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.decode("utf-8", "replace") or "openssl aes failed")
    return proc.stdout


def wait_for_aes_key(timeout: float = 30.0) -> bytes:
    env_hex = os.environ.get("CRICUT_BRIDGE_AES_KEY", "").strip()
    if env_hex:
        return bytes.fromhex(env_hex)
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.getppid() != _parent or os.getppid() == 1:
            _exit()
        for path in KEY_CANDIDATES:
            try:
                if path.is_file() and path.stat().st_size >= 64:
                    hx = path.read_text().strip().split()[0]
                    if len(hx) >= 64:
                        return bytes.fromhex(hx[:64])
            except Exception:
                pass
        time.sleep(0.05)
    raise RuntimeError(f"AES key not found in {KEY_CANDIDATES}")


def read_sysfs_usb(tty_name: str) -> dict | None:
    tty_sys = Path("/sys/class/tty") / tty_name / "device"
    if not tty_sys.exists():
        return None
    iface = tty_sys.resolve()
    usb_dev = iface.parent if (iface.parent / "idVendor").exists() else iface.parent.parent
    try:
        vid = int((usb_dev / "idVendor").read_text().strip(), 16)
        pid = int((usb_dev / "idProduct").read_text().strip(), 16)
    except Exception:
        return None
    serial = ""
    try:
        serial = (usb_dev / "serial").read_text().strip()
    except Exception:
        pass
    return {
        "tty": f"/dev/{tty_name}",
        "vid": vid,
        "pid": pid,
        "serial": serial or f"tty-{tty_name}",
    }


def list_cricut_serial_devices() -> list[dict]:
    found = []
    for node in sorted(Path("/dev").glob("ttyACM*")):
        info = read_sysfs_usb(node.name)
        if not info:
            continue
        if info["vid"] != CRICUT_VID:
            continue
        found.append(info)
    return found


def build_device(info: dict):
    dev = Device()
    dev.serial = info["serial"]
    dev.device_type = "Helium2"
    dev.device_type_enum = HELIUM2_MT
    dev.connection_type = USB_CT
    dev.presence = PRESENT
    dev.vid = info["vid"]
    dev.pid = info["pid"]
    dev.vid_hex = f"{info['vid']:04x}"
    dev.pid_hex = f"{info['pid']:04x}"
    dev.machine_class = MC_EXPLORER
    # Port / path hints used by some pickers.
    try:
        dev.port = int("".join(ch for ch in Path(info["tty"]).name if ch.isdigit()) or "0")
    except Exception:
        dev.port = 0
    try:
        # optional string fields — ignore if descriptor lacks them
        if hasattr(dev, "lib_usb_serial"):
            dev.lib_usb_serial = info["serial"]
        if hasattr(dev, "lib_usb_port_str"):
            dev.lib_usb_port_str = info["tty"]
        if hasattr(dev, "key"):
            dev.key = info["serial"]
    except Exception:
        pass
    return dev


def write_bridge(msg) -> None:
    payload = msg.SerializeToString()
    header = struct.pack("<I", len(payload))
    with _out_lock:
        sys.stdout.buffer.write(header)
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()


def reply_ok(action: int, **fields) -> None:
    msg = Bridge()
    msg.method_action = action
    msg.success = True
    msg.result = 1  # kSuccess-ish
    for k, v in fields.items():
        setattr(msg, k, v)
    write_bridge(msg)


def reply_devices(action: int = DEVICES_ENUMERATE) -> None:
    msg = Bridge()
    msg.method_action = action
    msg.success = True
    devices = list_cricut_serial_devices()
    for info in devices:
        msg.device_list.add().CopyFrom(build_device(info))
    if devices:
        msg.device.CopyFrom(build_device(devices[0]))
    log(f"enumerate -> {len(devices)} device(s): {[d['serial'] for d in devices]}")
    write_bridge(msg)


def handle_message(raw: bytes) -> None:
    global _enumerate, _open_serial
    # Strip zero padding from ECB block.
    pt = raw.rstrip(b"\x00")
    if not pt:
        return
    msg = Bridge()
    msg.ParseFromString(pt)
    action = int(msg.method_action) if msg.HasField("method_action") else 0
    log(f"req action={action} bytes={len(pt)} hex={pt[:32].hex()}")

    if action in (GET_PLUGIN_VERSION_MA, STARTUP_BRIDGE_MA):
        out = Bridge()
        out.method_action = action
        out.success = True
        out.plugin_version = "6.12.13"
        out.process_id = os.getpid()
        write_bridge(out)
        return

    if action == STOP_BRIDGE_MA:
        reply_ok(action)
        _exit()

    if action == DEVICES_ENUMERATE_START:
        _enumerate = True
        reply_ok(action)
        reply_devices(DEVICES_ENUMERATE)
        return

    if action == DEVICES_ENUMERATE_STOP:
        _enumerate = False
        reply_ok(action)
        return

    if action == DEVICES_ENUMERATE:
        reply_devices(DEVICES_ENUMERATE)
        return

    if action == DEVICES_OPEN_DEVICE:
        devices = list_cricut_serial_devices()
        serial = ""
        if msg.HasField("device") and msg.device.serial:
            serial = msg.device.serial
        elif devices:
            serial = devices[0]["serial"]
        match = next((d for d in devices if d["serial"] == serial), None)
        if match is None and devices:
            match = devices[0]
            serial = match["serial"]
        out = Bridge()
        out.method_action = DEVICES_OPEN_DEVICE
        if match is None:
            out.success = False
            out.bridge_error = -4  # kUnableToFindDevice
            out.message = "no Cricut serial device on /dev/ttyACM*"
            write_bridge(out)
            return
        # Open path: verify node is RW; full machine protocol is later work.
        tty = match["tty"]
        if not (os.access(tty, os.R_OK | os.W_OK)):
            out.success = False
            out.bridge_error = -38  # kUnableToWriteData
            out.message = f"{tty} not RW"
            write_bridge(out)
            return
        _open_serial = serial
        out.success = True
        out.device.CopyFrom(build_device(match))
        out.device_list.add().CopyFrom(build_device(match))
        log(f"open ok serial={serial} tty={tty}")
        write_bridge(out)
        # Also emit open-status success for listeners.
        st = Bridge()
        st.method_action = DEVICES_OPEN_DEVICE_STATUS
        st.success = True
        st.device.CopyFrom(build_device(match))
        write_bridge(st)
        return

    if action == DEVICES_CLOSE_DEVICE:
        _open_serial = None
        reply_ok(action)
        return

    # Default ack so the bridge does not stall on unknown control messages.
    reply_ok(action if action else GET_PLUGIN_VERSION_MA)


def enumerate_pulse_loop() -> None:
    """While enumerate is active, periodically re-advertise devices."""
    while True:
        if os.getppid() != _parent or os.getppid() == 1:
            _exit()
        if _enumerate:
            try:
                reply_devices(DEVICES_ENUMERATE)
            except Exception as exc:
                log(f"pulse error: {exc}")
        time.sleep(1.0)


def read_exact(n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        if os.getppid() != _parent or os.getppid() == 1:
            return None
        try:
            ready, _, _ = select.select([sys.stdin.buffer], [], [], 0.5)
        except (ValueError, OSError):
            return None
        if not ready:
            continue
        chunk = os.read(0, n - len(buf))
        if not chunk:
            return None
        buf += chunk
    return buf


def main() -> None:
    global _aes_key
    args = sys.argv[1:]
    if any(a in ("--version", "-v", "/version") for a in args):
        sys.stdout.write("6.12.13\n")
        sys.stdout.flush()
        raise SystemExit(0)

    log(f"start argv={args!r} ppid={_parent}")
    try:
        _aes_key = wait_for_aes_key()
        log(f"aes key ready ({len(_aes_key)} bytes)")
    except Exception as exc:
        log(f"AES key wait failed: {exc}")
        # Still run: if Electron encrypts before writing key file we retry per-frame.

    threading.Thread(target=enumerate_pulse_loop, daemon=True).start()

    while True:
        header = read_exact(4)
        if header is None:
            break
        (length,) = struct.unpack("<I", header)
        if length == 0 or length > 16 * 1024 * 1024:
            log(f"invalid length {length}")
            break
        payload = read_exact(length)
        if payload is None:
            break
        try:
            if _aes_key is None:
                _aes_key = wait_for_aes_key(timeout=5.0)
            plain = aes_ecb(payload, encrypt=False)
            handle_message(plain)
        except Exception as exc:
            log(f"handle error: {exc}")


if __name__ == "__main__":
    main()
