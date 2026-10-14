"""KasmVNC display allocation and lifecycle management.

Patched for homelab: raw RFB TCP port is enabled alongside the WebSocket
port so each profile can also be reached with a standard VNC viewer.
The public signatures stay compatible with the upstream BrowserManager.
"""

from __future__ import annotations

import asyncio
import hmac
import logging
import os
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("cloakbrowser.manager.vnc")

VNC_PASSWORD = os.environ.get("VNC_PASSWORD", "cloakbrowser")
VNC_PASSWD_FILE = Path("/root/.vnc/passwd")
DISPLAY_LOCK_RE = re.compile(r"^\.X(?P<display>\d+)-lock$")

_RFB_MSG_SIZE: dict[int, int | None] = {
    0: 20,    # SetPixelFormat
    2: None,  # SetEncodings
    3: 10,    # FramebufferUpdateRequest
    4: 8,     # KeyEvent
    5: 6,     # PointerEvent
    6: None,  # ClientCutText
}

_RFB_EXTENSION_SIZE: dict[int, int] = {
    150: 10,  # EnableContinuousUpdates
    248: 10,  # QEMU-like key event
    252: 4,   # xvp
    255: 4,   # QEMU audio control
}

_ALLOWED_ENCODINGS: set[int] = {
    0,    # Raw
    1,    # CopyRect
    2,    # RRE
    5,    # Hextile
    7,    # Tight
    16,   # ZRLE
    -239,  # Cursor
    -224,  # LastRect
    *range(-32, -22),    # Tight quality levels
    *range(-256, -246),  # Tight compression levels
}


def _ensure_vnc_passwd_file() -> Path:
    """Create the classic 8-byte VNC password file used by VncAuth."""
    VNC_PASSWD_FILE.parent.mkdir(parents=True, exist_ok=True)

    # KasmVNC's vncpasswd writes a Kasm-specific '$5$kasm$' hash, which works
    # for BasicAuth but not for classic RFB security type 2 (VncAuth). The
    # traditional VNC password file is DES(password[:8]) with a fixed key.
    fixed_key = "e84ad660c4721ae0"
    password = VNC_PASSWORD.encode("latin-1", errors="ignore")[:8].ljust(8, b"\0")
    tmp_path = VNC_PASSWD_FILE.with_suffix(".tmp")
    with tmp_path.open("wb") as tmp_file:
        subprocess.run(
            [
                "openssl",
                "enc",
                "-des-ecb",
                "-provider", "legacy",
                "-provider", "default",
                "-K", fixed_key,
                "-nosalt",
                "-nopad",
            ],
            input=password,
            stdout=tmp_file,
            stderr=subprocess.PIPE,
            check=True,
        )
    tmp_path.chmod(0o600)
    tmp_path.replace(VNC_PASSWD_FILE)
    return VNC_PASSWD_FILE


def _vnc_auth_response(password: str, challenge: bytes) -> bytes:
    def reverse_bits(byte: int) -> int:
        return int(f"{byte:08b}"[::-1], 2)

    password_bytes = password.encode("latin-1", errors="ignore")[:8].ljust(8, b"\0")
    key = bytes(reverse_bits(byte) for byte in password_bytes)
    result = subprocess.run(
        [
            "openssl",
            "enc",
            "-des-ecb",
            "-provider", "legacy",
            "-provider", "default",
            "-K", key.hex(),
            "-nosalt",
            "-nopad",
        ],
        input=challenge,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=True,
    )
    return result.stdout


def _cleanup_display_files(display: int) -> None:
    """Remove X11 lock/socket files left by a dead Xvnc process."""
    for path in (Path(f"/tmp/.X{display}-lock"), Path(f"/tmp/.X11-unix/X{display}")):
        try:
            path.unlink(missing_ok=True)
        except Exception as exc:
            logger.debug("Failed to remove stale display file %s: %s", path, exc)


def _cleanup_all_display_files() -> None:
    """Remove stale X11 lock/socket files for managed CloakBrowser displays."""
    tmp = Path("/tmp")
    for lock in tmp.glob(".X*-lock"):
        match = DISPLAY_LOCK_RE.match(lock.name)
        if not match:
            continue
        display = int(match.group("display"))
        if display >= VNCManager.BASE_DISPLAY:
            _cleanup_display_files(display)


def _rfb_msg_length(data: bytes, offset: int) -> int | None:
    if offset >= len(data):
        return None
    msg_type = data[offset]
    fixed = _RFB_MSG_SIZE.get(msg_type)
    if fixed is not None:
        return fixed
    remaining = len(data) - offset
    if msg_type == 2 and remaining >= 4:
        num_enc = struct.unpack_from(">H", data, offset + 2)[0]
        return 4 + num_enc * 4
    if msg_type == 6 and remaining >= 8:
        length = struct.unpack_from(">I", data, offset + 4)[0]
        return 8 + length
    return _RFB_EXTENSION_SIZE.get(msg_type)


def _rewrite_set_encodings(data: bytes, offset: int, msg_len: int) -> bytes:
    num_enc = struct.unpack_from(">H", data, offset + 2)[0]
    kept = []
    stripped = []
    for i in range(num_enc):
        enc = struct.unpack_from(">i", data, offset + 4 + i * 4)[0]
        if enc in _ALLOWED_ENCODINGS:
            kept.append(enc)
        else:
            stripped.append(enc)
    if not stripped:
        return data[offset:offset + msg_len]
    logger.info(
        "Raw VNC filter: SetEncodings kept=%s stripped=%s",
        kept,
        stripped,
    )
    result = struct.pack(">BxH", 2, len(kept))
    for enc in kept:
        result += struct.pack(">i", enc)
    return result


def _rewrite_pointer_event(data: bytes, offset: int) -> bytes:
    mask = data[offset + 1]
    x = struct.unpack_from(">H", data, offset + 2)[0]
    y = struct.unpack_from(">H", data, offset + 4)[0]
    return struct.pack(">BHHHhh", 5, mask, x, y, 0, 0)


def _filter_rfb_client_messages(data: bytes) -> bytes:
    result = bytearray()
    offset = 0
    while offset < len(data):
        msg_type = data[offset]
        msg_len = _rfb_msg_length(data, offset)
        if msg_len is None:
            logger.info(
                "Raw VNC filter: dropping unknown type=%d offset=%d hex=%s",
                msg_type,
                offset,
                data[offset:offset + 20].hex(),
            )
            break
        if offset + msg_len > len(data):
            logger.warning(
                "Raw VNC filter: dropping incomplete type=%d need=%d have=%d",
                msg_type,
                msg_len,
                len(data) - offset,
            )
            break
        if msg_type in _RFB_MSG_SIZE:
            if msg_type == 2:
                result.extend(_rewrite_set_encodings(data, offset, msg_len))
            elif msg_type == 5:
                result.extend(_rewrite_pointer_event(data, offset))
            else:
                result.extend(data[offset:offset + msg_len])
        else:
            logger.info("Raw VNC filter: stripped extension type=%d", msg_type)
        offset += msg_len
    if len(result) != len(data):
        logger.debug(
            "Raw VNC filter: input=%d output=%d",
            len(data),
            len(result),
        )
    return bytes(result)


@dataclass
class VNCInstance:
    display: int
    ws_port: int
    rfb_port: int
    process: subprocess.Popen | None = None
    bridge_server: asyncio.base_events.Server | None = None


class VNCManager:
    BASE_DISPLAY = 100
    BASE_WS_PORT = 6100
    BASE_RFB_PORT = 5900

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self._allocated: dict[int, VNCInstance] = {}
        self._lock = asyncio.Lock()

    def _require_enabled(self) -> None:
        if not self.enabled:
            raise RuntimeError("KasmVNC is available only in the Linux Docker runtime")

    def validate_available(self) -> None:
        """Fail early when Linux is started without the Docker KasmVNC runtime."""
        if self.enabled and shutil.which("Xvnc") is None:
            raise RuntimeError(
                "Linux Manager requires the Docker image with KasmVNC installed"
            )

    async def allocate(self) -> tuple[int, int]:
        """Returns (display_number, ws_port) for a new profile (upstream signature)."""
        self._require_enabled()
        async with self._lock:
            display = self.BASE_DISPLAY
            while display in self._allocated:
                display += 1
            offset = display - self.BASE_DISPLAY
            ws_port = self.BASE_WS_PORT + offset
            rfb_port = self.BASE_RFB_PORT + offset
            self._allocated[display] = VNCInstance(
                display=display, ws_port=ws_port, rfb_port=rfb_port
            )
            return display, ws_port

    async def start_vnc(
        self,
        display: int,
        ws_port: int,
        width: int = 1920,
        height: int = 1080,
    ) -> subprocess.Popen:
        """Start Xvnc (KasmVNC) on the given display (upstream signature)."""
        self._require_enabled()
        xvnc_bin = shutil.which("Xvnc") or "Xvnc"

        async with self._lock:
            instance = self._allocated.get(display)
            if not instance:
                raise RuntimeError(f"Display :{display} was not allocated")
            rfb_port = instance.rfb_port

        _cleanup_display_files(display)

        # KasmVNC requires -httpd to enable the WebSocket handler on the websocket port.
        # Without it, the port accepts TCP but won't do WebSocket upgrade.
        httpd_dir = "/usr/share/kasmvnc/www"

        _ensure_vnc_passwd_file()

        cmd = [
            xvnc_bin,
            f":{display}",
            "-websocketPort", str(ws_port),
            "-geometry", f"{width}x{height}",
            "-depth", "24",
            "-SecurityTypes", "None",
            "-DisableBasicAuth", "1",
            "-interface", "0.0.0.0",
            "-publicIP", "127.0.0.1",  # skip KasmVNC STUN discovery
            "-AlwaysShared",
            "-httpd", httpd_dir,
        ]

        log_path = f"/tmp/xvnc-{display}.log"
        logger.info(
            "Starting Xvnc on :%d (ws_port=%d, rfb_port=%d) log=%s",
            display, ws_port, rfb_port, log_path,
        )

        log_file = open(log_path, "w")
        proc = subprocess.Popen(
            cmd,
            stdout=log_file,
            stderr=log_file,
        )
        log_file.close()  # Popen inherited the fd, parent doesn't need it

        # Wait a moment for Xvnc to initialize
        await asyncio.sleep(0.5)

        if proc.poll() is not None:
            try:
                with open(log_path) as f:
                    err = f.read()
            except Exception as exc:
                logger.debug("Failed to read Xvnc log %s: %s", log_path, exc)
                err = ""
            _cleanup_display_files(display)
            raise RuntimeError(f"Xvnc failed to start on :{display}: {err}")

        async with self._lock:
            if display in self._allocated:
                self._allocated[display].process = proc

        bridge_server = await self._start_raw_vnc_bridge(display, ws_port, rfb_port)
        async with self._lock:
            if display in self._allocated:
                self._allocated[display].bridge_server = bridge_server

        return proc

    async def _start_raw_vnc_bridge(
        self,
        display: int,
        ws_port: int,
        rfb_port: int,
    ) -> asyncio.base_events.Server:
        """Expose a raw TCP RFB socket backed by KasmVNC's WebSocket server."""

        async def handle_client(
            reader: asyncio.StreamReader,
            writer: asyncio.StreamWriter,
        ) -> None:
            import websockets

            peer = writer.get_extra_info("peername")
            ws_url = f"ws://127.0.0.1:{ws_port}/websockify"
            logger.info(
                "Raw VNC bridge :%d accepted %s -> %s",
                display,
                peer,
                ws_url,
            )
            try:
                async with websockets.connect(
                    ws_url,
                    subprotocols=["binary"],
                    origin=f"http://127.0.0.1:{ws_port}",
                    max_size=None,
                    ping_interval=None,
                    ping_timeout=None,
                    compression=None,
                ) as websocket:
                    async def recv_ws_bytes() -> bytes:
                        message = await websocket.recv()
                        return message.encode() if isinstance(message, str) else message

                    async def bridge_handshake() -> None:
                        # Internal KasmVNC is no-auth so the Manager's noVNC can
                        # connect normally. The raw TCP bridge presents VncAuth
                        # externally for traditional VNC clients.
                        server_version = await recv_ws_bytes()
                        writer.write(server_version)
                        await writer.drain()

                        client_version = await reader.readexactly(12)
                        await websocket.send(client_version)

                        internal_security = await recv_ws_bytes()
                        if internal_security != b"\x01\x01":
                            raise RuntimeError(
                                f"Unexpected internal security types: {internal_security!r}"
                            )

                        writer.write(b"\x01\x02")
                        await writer.drain()

                        security_choice = await reader.readexactly(1)
                        if security_choice != b"\x02":
                            raise RuntimeError(
                                f"Raw VNC client selected unsupported security type: {security_choice!r}"
                            )

                        challenge = os.urandom(16)
                        writer.write(challenge)
                        await writer.drain()

                        response = await reader.readexactly(16)
                        expected = _vnc_auth_response(VNC_PASSWORD, challenge)
                        if not hmac.compare_digest(response, expected):
                            writer.write(b"\x00\x00\x00\x01")
                            reason = b"Authentication failure"
                            writer.write(struct.pack(">I", len(reason)) + reason)
                            await writer.drain()
                            raise RuntimeError("Raw VNC authentication failed")

                        writer.write(b"\x00\x00\x00\x00")
                        await writer.drain()

                        await websocket.send(b"\x01")
                        internal_security_result = await recv_ws_bytes()
                        if internal_security_result != b"\x00\x00\x00\x00":
                            raise RuntimeError(
                                "Internal no-auth security negotiation failed: "
                                f"{internal_security_result!r}"
                            )

                        client_init = await reader.readexactly(1)
                        await websocket.send(client_init)

                    await bridge_handshake()

                    async def tcp_to_ws() -> None:
                        while True:
                            chunk = await reader.read(65536)
                            if not chunk:
                                break
                            if chunk:
                                filtered = _filter_rfb_client_messages(chunk)
                                if filtered:
                                    await websocket.send(filtered)

                    async def ws_to_tcp() -> None:
                        async for message in websocket:
                            if isinstance(message, str):
                                message = message.encode()
                            writer.write(message)
                            await writer.drain()

                    tasks = [
                        asyncio.create_task(tcp_to_ws()),
                        asyncio.create_task(ws_to_tcp()),
                    ]
                    done, pending = await asyncio.wait(
                        tasks,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    for task in pending:
                        task.cancel()
                    for task in done:
                        task.result()
            except Exception as exc:
                logger.warning(
                    "Raw VNC bridge :%d connection %s failed: %s",
                    display,
                    peer,
                    exc,
                )
            finally:
                writer.close()
                try:
                    await writer.wait_closed()
                except Exception as exc:
                    logger.debug(
                        "Raw VNC bridge :%d wait_closed failed for %s: %s",
                        display,
                        peer,
                        exc,
                    )

        server = await asyncio.start_server(handle_client, "0.0.0.0", rfb_port)
        logger.info(
            "Raw VNC bridge listening on 0.0.0.0:%d -> ws://127.0.0.1:%d/",
            rfb_port,
            ws_port,
        )
        return server

    async def stop_vnc(self, display: int):
        """Kill Xvnc for given display and release allocation."""
        async with self._lock:
            instance = self._allocated.pop(display, None)

        if instance and instance.bridge_server:
            logger.info("Stopping raw VNC bridge for :%d", display)
            instance.bridge_server.close()
            await instance.bridge_server.wait_closed()

        if instance and instance.process:
            logger.info("Stopping Xvnc on :%d", display)
            instance.process.terminate()
            try:
                await asyncio.get_event_loop().run_in_executor(
                    None, instance.process.wait, 5,
                )
            except subprocess.TimeoutExpired:
                instance.process.kill()
        _cleanup_display_files(display)

    async def cleanup_all(self):
        """Kill all managed Xvnc processes. Called on shutdown."""
        async with self._lock:
            displays = list(self._allocated.keys())

        for display in displays:
            await self.stop_vnc(display)

    async def cleanup_stale(self):
        """Kill orphan Xvnc processes from previous runs."""
        try:
            result = subprocess.run(
                ["pkill", "-f", r"Xvnc :[0-9]"],
                capture_output=True,
            )
            if result.returncode == 0:
                logger.info("Cleaned up stale Xvnc processes")
        except FileNotFoundError:
            logger.debug("pkill not found, skipping stale Xvnc cleanup")
        _cleanup_all_display_files()

    def get_ws_port(self, display: int) -> int | None:
        """Get WebSocket port for a display."""
        instance = self._allocated.get(display)
        return instance.ws_port if instance else None

    def get_rfb_port(self, display: int) -> int | None:
        """Get raw RFB TCP port for a display."""
        instance = self._allocated.get(display)
        return instance.rfb_port if instance else None

    @property
    def active_displays(self) -> list[int]:
        return list(self._allocated.keys())
