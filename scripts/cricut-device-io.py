#!/usr/bin/python3
"""Native Linux CricutDeviceIO (CDIO) bridge — no Wine.

Speaks the Windows plugin's length-prefixed protobuf CLI on stdio and bridges
USB-serial transports to /dev/ttyACM* (Explore 3 = 20d3:0026).
"""
from __future__ import annotations

import os
import select
import signal
import struct
import sys
import termios
import threading
import time
from pathlib import Path

# Prefer the vendored pure-Python protobuf used on this host.
_PYPROTO = Path("/usr/lib/chatgpt/pyproto")
if _PYPROTO.is_dir() and str(_PYPROTO) not in sys.path:
    sys.path.insert(0, str(_PYPROTO))

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory  # noqa: E402

# Die when Electron exits even if stdin is left open.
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
LOG_DIR = Path(os.environ.get("CRICUT_HELPER_LOG_DIR", "/tmp/cricut-helper-logs"))
LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = LOG_DIR / f"cricut-device-io.{os.getpid()}.log"
STDIN_CAP = LOG_DIR / f"cricut-device-io.{os.getpid()}.stdin"
DESC_CANDIDATES = [
    Path(os.environ["CRICUT_DEVICE_IO_DESC"])
    if os.environ.get("CRICUT_DEVICE_IO_DESC")
    else None,
    Path(__file__).resolve().with_name("cricut_device_io.desc"),
    Path("/home/g/Projects/rea-cricut/scripts/cricut_device_io.desc"),
]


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


def load_message_class():
    desc_path = next((p for p in DESC_CANDIDATES if p and p.is_file()), None)
    if not desc_path:
        raise SystemExit("cricut_device_io.desc not found")
    fds = descriptor_pb2.FileDescriptorSet()
    fds.ParseFromString(desc_path.read_bytes())
    pool = descriptor_pool.DescriptorPool()
    for fd in fds.file:
        pool.Add(fd)
    desc = pool.FindMessageTypeByName("cricut.device_io.cli.Message")
    if hasattr(message_factory, "GetMessageClass"):
        return message_factory.GetMessageClass(desc)
    factory = message_factory.MessageFactory(pool)
    return factory.GetPrototype(desc)


Message = load_message_class()

SUCCESS = 1
FAILURE = 2
STATE_DISCONNECTED = 1
STATE_CONNECTING = 2
STATE_CONNECTED = 3

_out_lock = threading.Lock()
_parent = os.getppid()
_next_adapter_id = 1
_next_transport_id = 1
_adapters: dict[int, dict] = {}
_transports: dict[int, dict] = {}


def write_message(msg) -> None:
    payload = msg.SerializeToString()
    header = struct.pack("<I", len(payload))
    with _out_lock:
        sys.stdout.buffer.write(header)
        sys.stdout.buffer.write(payload)
        sys.stdout.buffer.flush()


def new_message():
    return Message()


def set_error(err_msg, text: str):
    err_msg.description = text


def read_sysfs_usb(tty_name: str) -> dict | None:
    """Resolve VID/PID/serial/revision for a ttyACMx node via sysfs."""
    tty_sys = Path("/sys/class/tty") / tty_name / "device"
    if not tty_sys.exists():
        return None
    # device -> interface -> usb device
    iface = tty_sys.resolve()
    usb_dev = iface.parent if (iface.parent / "idVendor").exists() else iface.parent.parent
    try:
        vid = int((usb_dev / "idVendor").read_text().strip(), 16)
        pid = int((usb_dev / "idProduct").read_text().strip(), 16)
    except Exception:
        return None
    serial = ""
    revision = 0
    try:
        serial = (usb_dev / "serial").read_text().strip()
    except Exception:
        pass
    try:
        revision = int((usb_dev / "bcdDevice").read_text().strip(), 16)
    except Exception:
        pass
    iface_num = 0
    try:
        iface_num = int((iface / "bInterfaceNumber").read_text().strip(), 16)
    except Exception:
        pass
    # Keep a real Linux path for open(), but expose a Windows-like os_id
    # (SetupAPI-style) because some clients key filters on that shape.
    path = f"/dev/{tty_name}"
    os_id = f"USB\\VID_{vid:04X}&PID_{pid:04X}\\{serial or tty_name}"
    return {
        "vendor_id": vid,
        "product_id": pid,
        "revision": revision,
        "serial_number": serial,
        "os_id": os_id,
        "interface_number": iface_num,
        "path": path,
    }


def list_cricut_usb_serial_devices() -> list[dict]:
    found = []
    for node in sorted(Path("/dev").glob("ttyACM*")):
        info = read_sysfs_usb(node.name)
        if not info:
            continue
        if info["vendor_id"] != CRICUT_VID and os.environ.get("CRICUT_DEVICE_IO_ALL_ACM") != "1":
            continue
        found.append(info)
    return found


def fill_descriptor(pb_desc, info: dict) -> None:
    pb_desc.vendor_id = info["vendor_id"]
    pb_desc.product_id = info["product_id"]
    pb_desc.revision = info["revision"]
    if info.get("serial_number"):
        pb_desc.serial_number = info["serial_number"]
    pb_desc.os_id = info["os_id"]


def open_serial(path: str) -> int:
    fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        attrs = termios.tcgetattr(fd)
        # raw-ish; CDC-ACM usually ignores baud, but set a common rate.
        attrs[0] = 0  # iflag
        attrs[1] = 0  # oflag
        attrs[3] = attrs[3] & ~(termios.ECHO | termios.ICANON | termios.ISIG)
        try:
            attrs[4] = termios.B115200
            attrs[5] = termios.B115200
        except Exception:
            pass
        termios.tcsetattr(fd, termios.TCSANOW, attrs)
    except Exception as exc:
        log(f"termios warn {path}: {exc}")
    return fd


def close_transport(tid: int, notify: bool = True) -> None:
    tr = _transports.pop(tid, None)
    if not tr:
        return
    fd = tr.get("fd")
    if fd is not None:
        try:
            os.close(fd)
        except Exception:
            pass
    tr["fd"] = None
    tr["state"] = STATE_DISCONNECTED
    if notify:
        msg = new_message()
        am = msg.adapter_message
        am.adapter.id = tr["adapter_id"]
        tm = am.transport_message
        tm.transport.id = tid
        tm.transport_connection_state_changed_notification.state = STATE_DISCONNECTED
        write_message(msg)
        msg = new_message()
        am = msg.adapter_message
        am.adapter.id = tr["adapter_id"]
        tm = am.transport_message
        tm.transport.id = tid
        tm.transport_destroyed_notification.SetInParent()
        write_message(msg)


def reader_loop() -> None:
    while True:
        if os.getppid() != _parent or os.getppid() == 1:
            _exit()
        fds = [tr["fd"] for tr in _transports.values() if tr.get("fd") is not None]
        if not fds:
            time.sleep(0.05)
            continue
        try:
            readable, _, _ = select.select(fds, [], [], 0.2)
        except (ValueError, OSError):
            time.sleep(0.05)
            continue
        for fd in readable:
            tid = next((i for i, tr in _transports.items() if tr.get("fd") == fd), None)
            if tid is None:
                continue
            tr = _transports[tid]
            try:
                data = os.read(fd, 65536)
            except BlockingIOError:
                continue
            except OSError as exc:
                log(f"read error transport {tid}: {exc}")
                close_transport(tid)
                continue
            if not data:
                log(f"EOF transport {tid}")
                close_transport(tid)
                continue
            msg = new_message()
            am = msg.adapter_message
            am.adapter.id = tr["adapter_id"]
            tm = am.transport_message
            tm.transport.id = tid
            n = tm.transport_receive_bytes_notification
            n.data = data
            n.result = SUCCESS
            write_message(msg)


def handle_adapter_message(am) -> None:
    global _next_transport_id
    # Which which() fields are set on the oneof.
    which = am.WhichOneof("message")
    adapter_id = am.adapter.id if am.HasField("adapter") else 0
    log(f"adapter_message which={which} adapter_id={adapter_id}")

    if which == "adapter_destroy_request":
        for tid in [i for i, tr in _transports.items() if tr["adapter_id"] == adapter_id]:
            close_transport(tid)
        _adapters.pop(adapter_id, None)
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        out.adapter_destroyed_notification.SetInParent()
        write_message(msg)
        return

    if which == "adapter_is_scanning_request":
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        out.adapter_is_scanning_response.is_scanning = False
        write_message(msg)
        return

    if which == "adapter_start_scan_request":
        # Success == empty error on AdapterStartScanResponse.
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        out.adapter_start_scan_response.SetInParent()
        write_message(msg)
        # Emit current devices as discovered.
        devices = list_cricut_usb_serial_devices()
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        for info in devices:
            fill_descriptor(out.usb_serial_adapter_device_discovered_notification.descriptors.add(), info)
        write_message(msg)
        log(f"scan discovered {len(devices)} device(s)")
        return

    if which == "adapter_stop_scan_request":
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        out.adapter_stop_scan_response.SetInParent()
        write_message(msg)
        return

    if which == "usb_serial_adapter_enumerate_devices_request":
        devices = list_cricut_usb_serial_devices()
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        for info in devices:
            fill_descriptor(out.usb_serial_adapter_enumerate_devices_response.descriptors.add(), info)
        write_message(msg)
        log(f"enumerate -> {len(devices)} device(s): {[d['os_id'] for d in devices]}")
        return

    if which == "usb_serial_adapter_list_transports_request":
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        for tid, tr in _transports.items():
            if tr["adapter_id"] != adapter_id:
                continue
            item = out.usb_serial_adapter_list_transports_response.transports.add()
            item.transport.id = tid
            params = item.params
            info = tr.get("info") or {}
            if info.get("serial_number"):
                params.serial_number = info["serial_number"]
            if "vendor_id" in info:
                params.vid = info["vendor_id"]
            if "product_id" in info:
                params.pid = info["product_id"]
            if "interface_number" in info:
                params.interface_number = info["interface_number"]
        write_message(msg)
        return

    if which == "usb_serial_transport_create_request":
        params = am.usb_serial_transport_create_request.params
        devices = list_cricut_usb_serial_devices()
        match = None
        for info in devices:
            if params.serial_number and info["serial_number"] != params.serial_number:
                continue
            if params.vid and info["vendor_id"] != params.vid:
                continue
            if params.pid and info["product_id"] != params.pid:
                continue
            match = info
            break
        if match is None and devices and not (params.serial_number or params.vid or params.pid):
            match = devices[0]
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        if not match:
            set_error(out.usb_serial_transport_create_response.error, "No matching USB serial device")
            write_message(msg)
            log("transport create failed: no device")
            return
        tid = _next_transport_id
        _next_transport_id += 1
        _transports[tid] = {
            "adapter_id": adapter_id,
            "info": match,
            "fd": None,
            "state": STATE_DISCONNECTED,
            "params": params,
        }
        resp = out.usb_serial_transport_create_response
        resp.transport.id = tid
        write_message(msg)
        log(f"transport create id={tid} path={match['os_id']}")
        return

    if which == "transport_message":
        handle_transport_message(adapter_id, am.transport_message)
        return

    log(f"unhandled adapter_message: {which}")


def handle_transport_message(adapter_id: int, tm) -> None:
    which = tm.WhichOneof("message")
    tid = tm.transport.id if tm.HasField("transport") else 0
    log(f"transport_message which={which} transport_id={tid}")
    tr = _transports.get(tid)

    def reply_base():
        msg = new_message()
        out = msg.adapter_message
        out.adapter.id = adapter_id
        out_tm = out.transport_message
        out_tm.transport.id = tid
        return msg, out_tm

    if which == "transport_destroy_request":
        close_transport(tid)
        return

    if which == "transport_get_connection_state_request":
        msg, out_tm = reply_base()
        state = tr["state"] if tr else STATE_DISCONNECTED
        out_tm.transport_get_connection_state_response.state = state
        write_message(msg)
        return

    if which == "transport_connect_request":
        msg, out_tm = reply_base()
        if not tr:
            out_tm.transport_connect_response.result = FAILURE
            set_error(out_tm.transport_connect_response.error, "Unknown transport")
            write_message(msg)
            return
        path = tr["info"]["path"]
        try:
            if tr.get("fd") is not None:
                try:
                    os.close(tr["fd"])
                except Exception:
                    pass
            tr["state"] = STATE_CONNECTING
            # Notify connecting
            nmsg, ntm = reply_base()
            ntm.transport_connection_state_changed_notification.state = STATE_CONNECTING
            write_message(nmsg)
            fd = open_serial(path)
            tr["fd"] = fd
            tr["state"] = STATE_CONNECTED
            out_tm.transport_connect_response.result = SUCCESS
            write_message(msg)
            nmsg, ntm = reply_base()
            ntm.transport_connection_state_changed_notification.state = STATE_CONNECTED
            write_message(nmsg)
            log(f"connected transport {tid} -> {path} fd={fd}")
        except OSError as exc:
            tr["state"] = STATE_DISCONNECTED
            out_tm.transport_connect_response.result = FAILURE
            set_error(out_tm.transport_connect_response.error, f"open {path}: {exc}")
            write_message(msg)
            log(f"connect failed: {exc}")
        return

    if which == "transport_disconnect_request":
        if tr and tr.get("fd") is not None:
            try:
                os.close(tr["fd"])
            except Exception:
                pass
            tr["fd"] = None
            tr["state"] = STATE_DISCONNECTED
        msg, out_tm = reply_base()
        out_tm.transport_disconnect_response.result = SUCCESS
        write_message(msg)
        msg, out_tm = reply_base()
        out_tm.transport_connection_state_changed_notification.state = STATE_DISCONNECTED
        write_message(msg)
        return

    if which == "transport_send_bytes_request":
        req = tm.transport_send_bytes_request
        msg, out_tm = reply_base()
        resp = out_tm.transport_send_bytes_response
        if req.user_id:
            resp.user_id = req.user_id
        if not tr or tr.get("fd") is None:
            resp.result = FAILURE
            set_error(resp.error, "Transport not connected")
            write_message(msg)
            return
        try:
            data = req.data
            sent = 0
            while sent < len(data):
                try:
                    n = os.write(tr["fd"], data[sent:])
                except BlockingIOError:
                    select.select([], [tr["fd"]], [], 1.0)
                    continue
                if n <= 0:
                    raise OSError("short write")
                sent += n
            resp.result = SUCCESS
            write_message(msg)
            # Optional executed notification (some clients wait on it).
            nmsg, ntm = reply_base()
            note = ntm.transport_send_bytes_executed_notification
            if req.user_id:
                note.user_id = req.user_id
            write_message(nmsg)
        except OSError as exc:
            resp.result = FAILURE
            set_error(resp.error, str(exc))
            write_message(msg)
            log(f"send failed: {exc}")
        return

    if which == "transport_send_bytes_cancel_request":
        # No buffered ops; acknowledge by silence / success path unused.
        return

    log(f"unhandled transport_message: {which}")


def handle_message(msg) -> None:
    global _next_adapter_id
    which = msg.WhichOneof("message")
    log(f"message which={which}")

    if which == "set_log_level_command":
        log(f"set_log_level={msg.set_log_level_command.log_level}")
        return

    if which == "usb_serial_adapter_create_request":
        aid = _next_adapter_id
        _next_adapter_id += 1
        _adapters[aid] = {"id": aid}
        out = new_message()
        out.usb_serial_adapter_create_response.adapter.id = aid
        write_message(out)
        log(f"created usb serial adapter id={aid}")
        return

    if which == "usb_serial_adapter_list_request":
        # Some clients list before create; ensure at least one USB adapter exists.
        if not _adapters:
            aid = _next_adapter_id
            _next_adapter_id += 1
            _adapters[aid] = {"id": aid}
            log(f"auto-created usb serial adapter id={aid} on list")
        out = new_message()
        # Always materialize the response oneof, even when the adapter list is empty.
        resp = out.usb_serial_adapter_list_response
        resp.SetInParent()
        for aid in _adapters:
            resp.adapters.add().id = aid
        write_message(out)
        log(f"usb_serial_adapter_list_response count={len(_adapters)}")
        return

    if which == "adapter_message":
        handle_adapter_message(msg.adapter_message)
        return

    # Accept create/list for other adapter kinds so probes do not hang.
    # Prefer empty list / explicit error so the app keeps going to USB serial.
    if which and which.endswith("_adapter_create_request"):
        resp_field = which.replace("_request", "_response")
        out = new_message()
        resp = getattr(out, resp_field)
        if hasattr(resp, "error"):
            set_error(resp.error, f"{which} not supported on native Linux bridge")
        else:
            resp.SetInParent()
        write_message(out)
        log(f"stubbed {resp_field}")
        return

    if which and which.endswith("_adapter_list_request"):
        resp_field = which.replace("_request", "_response")
        out = new_message()
        # Must SetInParent so the oneof is serialized even with an empty list.
        getattr(out, resp_field).SetInParent()
        write_message(out)
        log(f"stubbed empty {resp_field}")
        return

    log(f"unhandled top-level message: {which}")


def read_exact(n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        if os.getppid() != _parent or os.getppid() == 1:
            _exit()
        try:
            ready, _, _ = select.select([sys.stdin.buffer], [], [], 0.5)
        except (ValueError, OSError):
            return None
        if not ready:
            continue
        try:
            chunk = os.read(0, n - len(buf))
        except OSError:
            return None
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def main() -> int:
    args = sys.argv[1:]
    if any(a in ("--version", "-v", "/version") for a in args):
        sys.stdout.write("6.12.13\n")
        sys.stdout.flush()
        return 0

    log(f"native CDIO start argv={args!r} ppid={_parent}")
    with (LOG_DIR / "cricut-device-io.invocations").open("a") as inv:
        inv.write(f"pid={os.getpid()} ppid={_parent} argv={args!r}\n")

    threading.Thread(target=reader_loop, name="cdio-serial-reader", daemon=True).start()

    # Do not send unsolicited notifications before the first client request.
    cap_remaining = 2 * 1024 * 1024
    with STDIN_CAP.open("wb", buffering=0) as cap:
        while True:
            header = read_exact(4)
            if header is None:
                log("stdin EOF/header")
                break
            (size,) = struct.unpack("<I", header)
            if size > 16 * 1024 * 1024:
                log(f"absurd message size {size}")
                break
            payload = read_exact(size)
            if payload is None:
                log("stdin EOF/payload")
                break
            if cap_remaining > 0:
                saved = header + payload
                cap.write(saved[:cap_remaining])
                cap_remaining -= min(len(saved), cap_remaining)
            try:
                msg = Message()
                msg.ParseFromString(payload)
                handle_message(msg)
            except Exception as exc:
                log(f"handle error: {exc}")
    log("exit")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
