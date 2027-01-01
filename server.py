#!/usr/bin/env python3
"""FamiliOS helper server.

Run it on the Mac:

    cd familios
    python3 server.py

It serves the FamiliOS dashboard at http://localhost:8787 and, in Wi-Fi mode,
serves the generated enrollment profile on the local network so the iPhone can
download it. It also answers the MDM check-in from the iPhone and can talk to
the phone through usbmuxd when it is paired with this Mac.

In NanoMDM mode it runs NanoMDM and MicroMDM's SCEP server on this Mac behind a
local reverse proxy, and manages the push certificate, the tunnel address,
the enrolled phone list and MDM commands.

The dashboard can also be reached from another phone through a second free
https tunnel pointed at this port. Requests from anything other than this Mac
(localhost) must enter a PIN first. Only a hash of the PIN is stored. The
NanoMDM control API and its state file stay on 127.0.0.1 and on the Mac.

No third-party packages. No accounts. Nothing is uploaded to the internet.
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import socket
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import auth as auth_manager

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_DIR = BASE_DIR / "data"
APP_NAME = "FamiliOS"
APP_VERSION = "0.2.0"
MAX_BODY = 2 * 1024 * 1024
ALLOWED_STATIC = {"index.html", "login.html"}
ALLOWED_DIRS = ("js", "css")
# Headers that free tunnels (Cloudflare Tunnel, Tailscale) add to requests.
# Any of them means the request came through a tunnel, not from this Mac.
FORWARD_HEADERS = (
    "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "forwarded",
    "cf-connecting-ip", "cf-ray", "cf-visitor", "via", "tailscale-user-login",
)
REMOTE_BLOCK_MESSAGE = "This control works only on the Mac."
REMOTE_NEEDS_PIN_MESSAGE = "Enter the PIN to use FamiliOS from this device."
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".mobileconfig": "application/x-apple-aspen-config",
    ".plist": "application/xml; charset=utf-8",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".ico": "image/x-icon",
}

try:
    import phone as phone_bridge
except Exception as exc:  # pragma: no cover - only if phone.py is missing/broken
    phone_bridge = None
    PHONE_IMPORT_ERROR = str(exc)
else:
    PHONE_IMPORT_ERROR = ""

try:
    import nanomdm as nanomdm_manager
except Exception as exc:  # pragma: no cover - only if nanomdm.py is missing/broken
    nanomdm_manager = None
    NANOMDM_IMPORT_ERROR = str(exc)
else:
    NANOMDM_IMPORT_ERROR = ""

try:
    import usb_supervise as usb_supervisor
except Exception as exc:  # pragma: no cover - only if supv/ is missing/broken
    usb_supervisor = None
    USB_SUPERVISOR_IMPORT_ERROR = str(exc)
else:
    USB_SUPERVISOR_IMPORT_ERROR = ""


def lan_ip() -> str:
    """Best guess of this Mac's address on the local network. Sends no packets."""
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("10.255.255.255", 1))
            ip = probe.getsockname()[0]
        finally:
            probe.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    try:
        ip = socket.gethostbyname(socket.gethostname())
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    return "127.0.0.1"


def base_url(host: str, port: int) -> str:
    if port == 80:
        return f"http://{host}"
    return f"http://{host}:{port}"


def is_remote_request(headers, client_address) -> bool:
    """True unless the request comes from this Mac itself (localhost)."""
    peer = client_address[0] if client_address else ""
    if peer not in ("127.0.0.1", "::1", "::ffff:127.0.0.1"):
        return True
    lowered = {str(key).lower() for key in headers.keys()}
    if any(name in lowered for name in FORWARD_HEADERS):
        return True
    host = (headers.get("Host") or "").strip().lower()
    if not host:
        return True
    if host.startswith("["):
        hostname = host.split("]", 1)[0] + "]"
    else:
        hostname = host.split(":", 1)[0]
    return hostname not in ("localhost", "127.0.0.1", "[::1]")


class FamiliOSState:
    """Published files and the MDM check-in log. Thread safe."""

    def __init__(self, data_dir: str | os.PathLike, lan_ip_value: str | None = None):
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lan_ip = lan_ip_value or lan_ip()
        self.auth = auth_manager.AuthManager(self.data_dir / "auth.json")
        self.lock = threading.Lock()
        self.port: int = 8787
        self.enrollment: bytes | None = None
        self.restrictions: bytes | None = None
        self.cloud_configuration: bytes | None = None
        self.nanomdm = None
        self.checkins: list[dict] = []
        self._load_published()

    def _load_published(self) -> None:
        for name, attr in (
            ("familios-enrollment.mobileconfig", "enrollment"),
            ("familios-restrictions.mobileconfig", "restrictions"),
            ("CloudConfigurationDetails.plist", "cloud_configuration"),
        ):
            path = self.data_dir / name
            if path.is_file():
                try:
                    setattr(self, attr, path.read_bytes())
                except OSError:
                    pass

    @property
    def lan_base_url(self) -> str:
        return base_url(self.lan_ip, self.port)

    @property
    def local_url(self) -> str:
        return f"http://localhost:{self.port}"

    @property
    def enrollment_url(self) -> str:
        return f"{self.lan_base_url}/enroll/enrollment.mobileconfig"

    @property
    def restrictions_url(self) -> str:
        return f"{self.lan_base_url}/enroll/restrictions.mobileconfig"

    def publish(self, enrollment: bytes | None, restrictions: bytes | None,
                cloud_configuration: bytes | None = None) -> None:
        with self.lock:
            if cloud_configuration is not None:
                self._write("CloudConfigurationDetails.plist", cloud_configuration)
                self.cloud_configuration = cloud_configuration
            if enrollment is not None:
                self._write("familios-enrollment.mobileconfig", enrollment)
                self.enrollment = enrollment
            if restrictions is not None:
                self._write("familios-restrictions.mobileconfig", restrictions)
                self.restrictions = restrictions

    def _write(self, name: str, data: bytes) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.data_dir / f".{name}.tmp"
        tmp.write_bytes(data)
        os.replace(tmp, self.data_dir / name)

    def get_enrollment(self) -> bytes | None:
        with self.lock:
            return self.enrollment

    def get_restrictions(self) -> bytes | None:
        with self.lock:
            return self.restrictions

    def get_cloud_configuration(self) -> bytes | None:
        with self.lock:
            return self.cloud_configuration

    def add_checkin(self, source: str, body: bytes) -> str:
        summary = "unreadable plist"
        try:
            parsed = plistlib.loads(body) if body else {}
            if isinstance(parsed, dict):
                kind = parsed.get("MessageType") or parsed.get("RequestType")
                if not kind and parsed.get("Status"):
                    kind = f"status {parsed.get('Status')}"
                kind = kind or "status"
                udid = parsed.get("UDID") or ""
                summary = str(kind)
                if udid:
                    summary += f" (phone {str(udid)[:8]}...)"
        except Exception:
            summary = "body was not a plist"
        line = f"{datetime.now().strftime('%H:%M:%S')} {source}: {summary}"
        with self.lock:
            self.checkins.append({"time": datetime.now().isoformat(timespec="seconds"), "source": source, "message": summary})
            self.checkins = self.checkins[-50:]
        print(f"[{APP_NAME}] Phone check-in: {summary} ({source})", flush=True)
        return line

    def info(self) -> dict:
        with self.lock:
            enrollment_len = len(self.enrollment) if self.enrollment else 0
            restrictions_len = len(self.restrictions) if self.restrictions else 0
            cloud_len = len(self.cloud_configuration) if self.cloud_configuration else 0
            checkins = list(self.checkins)
        return {
            "ok": True,
            "app": APP_NAME,
            "version": APP_VERSION,
            "port": self.port,
            "lanIp": self.lan_ip,
            "lanBaseUrl": self.lan_base_url,
            "localUrl": self.local_url,
            "enrollmentUrl": self.enrollment_url,
            "restrictionsUrl": self.restrictions_url,
            "serverUrl": f"{self.lan_base_url}/mdm/server",
            "checkInUrl": f"{self.lan_base_url}/mdm/checkin",
            "published": {
                "enrollment": bool(self.enrollment),
                "restrictions": bool(self.restrictions),
                "cloudConfiguration": bool(self.cloud_configuration),
                "enrollmentBytes": enrollment_len,
                "restrictionsBytes": restrictions_len,
                "cloudConfigurationBytes": cloud_len,
            },
            "checkins": checkins[-20:],
            "phoneBridgeAvailable": phone_bridge is not None,
            "nanomdmAvailable": nanomdm_manager is not None,
        }


class FamiliOSServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address, state: FamiliOSState, handler_cls=None):
        self.state = state
        super().__init__(address, handler_cls or FamiliOSHandler)
        self.state.port = self.server_address[1]

    def server_close(self):
        manager = getattr(self.state, "nanomdm", None)
        if manager is not None:
            try:
                manager.stop()
            except Exception:
                pass
        super().server_close()


class FamiliOSHandler(BaseHTTPRequestHandler):
    server_version = "FamiliOS/0.1"
    protocol_version = "HTTP/1.1"

    # Keep the terminal quiet for normal page loads. Events print from state.
    def log_message(self, fmt, *args):  # noqa: A003
        return

    # ---------- helpers ----------

    @property
    def state(self) -> FamiliOSState:
        return self.server.state

    def send_bytes(self, status: int, body: bytes, content_type: str, extra_headers: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if self.close_connection:
            self.send_header("Connection", "close")
        if extra_headers:
            for key, value in extra_headers.items():
                self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def send_json(self, status: int, payload: dict, extra_headers: dict | None = None) -> None:
        self.send_bytes(status, json.dumps(payload).encode("utf-8"), CONTENT_TYPES[".json"], extra_headers)

    def send_text(self, status: int, text: str, content_type: str = "text/plain; charset=utf-8") -> None:
        self.send_bytes(status, (text + "\n").encode("utf-8"), content_type)

    def read_body(self, limit: int = MAX_BODY) -> bytes | None:
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            return b""
        try:
            length = int(raw_length)
        except ValueError:
            self.send_json(400, {"ok": False, "message": "Bad Content-Length header."})
            return None
        if length < 0 or length > limit:
            # Drain a small oversize body so the browser can read the 413 answer.
            if 0 <= length <= 16 * 1024 * 1024:
                remaining = length
                while remaining > 0:
                    chunk = self.rfile.read(min(remaining, 65536))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            else:
                self.close_connection = True
            self.send_json(413, {"ok": False, "message": "The data is too large. The limit is 2 MB."})
            return None
        data = self.rfile.read(length)
        return data

    def read_json(self) -> dict | None:
        body = self.read_body()
        if body is None:
            return None
        if not body:
            return {}
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            self.send_json(400, {"ok": False, "message": "The request is not valid JSON."})
            return None
        if not isinstance(parsed, dict):
            self.send_json(400, {"ok": False, "message": "The request must be a JSON object."})
            return None
        return parsed

    def resolve_static(self, path: str) -> Path | None:
        if path in ("", "/"):
            path = "/index.html"
        rel = path.lstrip("/")
        if ".." in rel or "\\" in rel or "\x00" in rel:
            return None
        first = rel.split("/", 1)[0]
        if rel in ALLOWED_STATIC:
            candidate = BASE_DIR / rel
        elif first in ALLOWED_DIRS and "/" in rel:
            candidate = BASE_DIR / rel
        else:
            return None
        try:
            resolved = candidate.resolve()
            resolved.relative_to(BASE_DIR)
        except (OSError, ValueError):
            return None
        return resolved if resolved.is_file() else None

    # ---------- remote access gate (PIN from anything but this Mac) ----------

    def is_remote(self) -> bool:
        return is_remote_request(self.headers, self.client_address)

    def session_token(self) -> str:
        raw = self.headers.get("Cookie")
        if not raw:
            return ""
        try:
            jar = SimpleCookie()
            jar.load(raw)
        except Exception:
            return ""
        morsel = jar.get(auth_manager.COOKIE_NAME)
        return morsel.value if morsel else ""

    def is_https(self) -> bool:
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower()
        if proto == "https":
            return True
        if "proto=https" in (self.headers.get("Forwarded") or "").lower():
            return True
        return '"scheme":"https"' in (self.headers.get("Cf-Visitor") or "").replace(" ", "")

    def client_limit_key(self) -> str:
        cf = (self.headers.get("Cf-Connecting-Ip") or "").strip()
        if cf:
            return cf
        forwarded = (self.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
        if forwarded:
            return forwarded
        return self.client_address[0] if self.client_address else "unknown"

    def session_cookie(self, token: str, max_age: int) -> str:
        parts = [
            f"{auth_manager.COOKIE_NAME}={token}", "Path=/", "HttpOnly", "SameSite=Lax",
            f"Max-Age={int(max_age)}",
        ]
        if self.is_https():
            parts.append("Secure")
        return "; ".join(parts)

    def clear_session_cookie(self) -> str:
        return f"{auth_manager.COOKIE_NAME}=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0"

    def send_login_page(self) -> None:
        path = BASE_DIR / "login.html"
        if path.is_file():
            self.send_bytes(200, path.read_bytes(), CONTENT_TYPES[".html"])
        else:
            self.send_text(200, "FamiliOS remote access. Enter the PIN to continue.", CONTENT_TYPES[".html"])

    def send_css_if_allowed(self, path: str) -> bool:
        if path != "/css/style.css":
            return False
        static_file = self.resolve_static(path)
        if static_file is None:
            return False
        content_type = CONTENT_TYPES.get(static_file.suffix.lower(), "application/octet-stream")
        self.send_bytes(200, static_file.read_bytes(), content_type)
        return True

    def handle_remote_unauthenticated_get(self, path: str) -> None:
        if path in ("/", "/login", "/index.html"):
            self.send_login_page()
            return
        if path == "/favicon.ico":
            self.send_bytes(204, b"", CONTENT_TYPES[".ico"])
            return
        if self.send_css_if_allowed(path):
            return
        if path.startswith("/api/"):
            self.send_json(401, {"ok": False, "needsPin": True, "message": REMOTE_NEEDS_PIN_MESSAGE})
            return
        self.send_text(401, REMOTE_NEEDS_PIN_MESSAGE)

    def handle_session_get(self, remote: bool, authed: bool) -> None:
        self.send_json(200, {
            "ok": True,
            "remote": bool(remote),
            "authenticated": bool(authed),
            "pinConfigured": self.state.auth.pin_configured(),
        })

    def handle_session_login(self, remote: bool) -> None:
        data = self.read_json()
        if data is None:
            return
        if not remote:
            self.send_json(200, {"ok": True, "remote": False, "message": "This Mac does not need a PIN."})
            return
        auth = self.state.auth
        if not auth.pin_configured():
            self.send_json(403, {
                "ok": False,
                "message": "Remote access is not set up yet. Set a PIN in Settings on the Mac first.",
            })
            return
        key = self.client_limit_key()
        wait = auth.retry_after(key)
        if wait > 0:
            self.send_json(429, {
                "ok": False,
                "retryAfter": wait,
                "message": f"Too many wrong PINs. Wait {wait} seconds and try again.",
            })
            return
        pin = data.get("pin")
        if not auth.verify_pin(pin if isinstance(pin, str) else ""):
            remaining = auth.record_failure(key)
            message = "That PIN is not correct."
            if remaining:
                message = f"That PIN is not correct. Too many wrong PINs. Wait {remaining} seconds and try again."
            self.send_json(401, {"ok": False, "message": message})
            return
        auth.reset_failures(key)
        token = auth.create_session()
        self.send_json(
            200,
            {"ok": True, "message": "The PIN is correct."},
            {"Set-Cookie": self.session_cookie(token, int(auth.max_seconds))},
        )

    def handle_session_logout(self) -> None:
        token = self.session_token()
        if token:
            self.state.auth.delete_session(token)
        self.send_json(200, {"ok": True, "message": "Signed out."}, {"Set-Cookie": self.clear_session_cookie()})

    def remote_info(self) -> dict:
        info = self.state.info()
        return {
            "ok": True,
            "remote": True,
            "app": info["app"],
            "version": info["version"],
            "published": {
                "enrollment": info["published"]["enrollment"],
                "restrictions": info["published"]["restrictions"],
                "cloudConfiguration": info["published"]["cloudConfiguration"],
            },
            "nanomdmAvailable": info["nanomdmAvailable"],
        }

    def remote_nanomdm_status(self) -> dict:
        manager = getattr(self.state, "nanomdm", None)
        if manager is None:
            return {"ok": False, "message": f"The NanoMDM manager could not be loaded: {NANOMDM_IMPORT_ERROR}"}
        full = manager.status()
        keep = (
            "installed", "running", "nanomdmRunning", "scepRunning", "proxyRunning",
            "proxyPort", "proxyTarget", "tunnelUrl", "enrollmentUrl", "serverUrl", "scepUrl",
            "topic", "topicLocal", "topicLabel", "pushNotAfter", "devices",
        )
        view = {"ok": True}
        for key in keep:
            view[key] = full.get(key)
        # Local-only details (SCEP challenge, file paths, logs, state) stay on the Mac.
        view["restrictionsReady"] = self.state.get_restrictions() is not None
        return view

    # ---------- GET ----------

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        remote = self.is_remote()
        token = self.session_token()
        authed = (not remote) or self.state.auth.session_valid(token)
        if path == "/api/session":
            self.handle_session_get(remote, authed)
            return
        if remote and not authed:
            self.handle_remote_unauthenticated_get(path)
            return
        if remote:
            if path == "/login":
                path = "/"
            elif path == "/api/info":
                self.send_json(200, self.remote_info())
                return
            elif path == "/api/nanomdm/status":
                self.send_json(200, self.remote_nanomdm_status())
                return
            elif path.startswith("/api/"):
                self.send_json(403, {"ok": False, "message": REMOTE_BLOCK_MESSAGE})
                return
            elif path.startswith("/enroll/") or path.startswith("/mdm/") or path == "/nanomdm/webhook":
                self.send_text(403, "This address is not shared through the dashboard tunnel.")
                return
        if path == "/login":
            path = "/"
        if path == "/api/auth":
            self.send_json(200, {"ok": True, "pinConfigured": self.state.auth.pin_configured()})
            return
        if path == "/api/info":
            self.send_json(200, self.state.info())
            return
        if path == "/api/nanomdm/status":
            manager = getattr(self.state, "nanomdm", None)
            if manager is None:
                self.send_json(200, {"ok": False, "message": f"The NanoMDM manager could not be loaded: {NANOMDM_IMPORT_ERROR}"})
                return
            status = manager.status()
            status["ok"] = True
            self.send_json(200, status)
            return
        if path == "/api/nanomdm/push/csr":
            manager = getattr(self.state, "nanomdm", None)
            csr = manager.read_csr() if manager is not None else None
            if not csr:
                self.send_text(404, "No CSR has been made yet. Open FamiliOS and select Make a new key and certificate request (CSR).")
                return
            self.send_text(200, csr, "text/plain; charset=utf-8")
            return
        if path == "/enroll/enrollment.mobileconfig":
            data = self.state.get_enrollment()
            if data is None:
                self.send_text(404, "No enrollment profile has been built yet. Open the FamiliOS page, choose Wi-Fi mode and select Build files.")
                return
            self.send_bytes(200, data, CONTENT_TYPES[".mobileconfig"], {"Content-Disposition": 'inline; filename="familios-enrollment.mobileconfig"'})
            return
        if path == "/enroll/restrictions.mobileconfig":
            data = self.state.get_restrictions()
            if data is None:
                self.send_text(404, "No restrictions profile has been built yet. Open the FamiliOS page, check at least one restriction and select Build files.")
                return
            self.send_bytes(200, data, CONTENT_TYPES[".mobileconfig"], {"Content-Disposition": 'inline; filename="familios-restrictions.mobileconfig"'})
            return
        if path == "/api/phone/devices":
            if phone_bridge is None:
                self.send_json(200, {"ok": False, "message": f"The phone bridge could not be loaded: {PHONE_IMPORT_ERROR}"})
                return
            self.send_json(200, phone_bridge.devices_summary())
            return
        if path == "/api/phone/status":
            device_id = _query_device_id(query)
            if device_id is False:
                self.send_json(400, {"ok": False, "message": "The device ID must be a whole number."})
                return
            if phone_bridge is None:
                self.send_json(200, {"ok": False, "message": f"The phone bridge could not be loaded: {PHONE_IMPORT_ERROR}"})
                return
            self.send_json(200, phone_bridge.phone_status(device_id))
            return
        if path == "/api/phone/profiles":
            device_id = _query_device_id(query)
            if device_id is False:
                self.send_json(400, {"ok": False, "message": "The device ID must be a whole number."})
                return
            if phone_bridge is None:
                self.send_json(200, {"ok": False, "message": f"The phone bridge could not be loaded: {PHONE_IMPORT_ERROR}"})
                return
            self.send_json(200, phone_bridge.list_profiles(device_id))
            return
        if path.startswith("/api/"):
            self.send_json(404, {"ok": False, "message": "Not found."})
            return
        if path == "/favicon.ico":
            self.send_bytes(204, b"", CONTENT_TYPES[".ico"])
            return

        static_file = self.resolve_static(path)
        if static_file is None:
            self.send_text(404, "Not found.")
            return
        content_type = CONTENT_TYPES.get(static_file.suffix.lower(), "application/octet-stream")
        self.send_bytes(200, static_file.read_bytes(), content_type)

    # ---------- NanoMDM helpers ----------

    def call_nanomdm(self, action) -> None:
        manager = getattr(self.state, "nanomdm", None)
        if manager is None:
            self.send_json(200, {"ok": False, "message": f"The NanoMDM manager could not be loaded: {NANOMDM_IMPORT_ERROR}"})
            return
        try:
            result = action(manager)
        except nanomdm_manager.NanoMdmError as exc:
            self.send_json(200, {"ok": False, "message": str(exc)})
            return
        self.send_json(200, result)

    # ---------- POST ----------

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path

        remote = self.is_remote()
        if path == "/api/session":
            self.handle_session_login(remote)
            return
        token = self.session_token()
        authed = (not remote) or self.state.auth.session_valid(token)
        if path == "/api/session/logout":
            self.handle_session_logout()
            return
        if remote and not authed:
            # Close the connection so the unread request body cannot mix with the next request.
            self.close_connection = True
            self.send_json(401, {"ok": False, "needsPin": True, "message": REMOTE_NEEDS_PIN_MESSAGE})
            return
        if remote:
            allowed = path.startswith("/api/nanomdm/devices/") and (
                path.endswith("/command") or path.endswith("/install-profile")
            )
            if not allowed:
                self.close_connection = True
                self.send_json(403, {"ok": False, "message": REMOTE_BLOCK_MESSAGE})
                return
            if self.headers.get("X-FamiliOS-Client") != "dashboard":
                self.close_connection = True
                self.send_json(403, {"ok": False, "message": "This request is not from the FamiliOS page."})
                return

        if path == "/api/auth/pin":
            data = self.read_json()
            if data is None:
                return
            try:
                result = self.state.auth.set_pin(str(data.get("newPin") or ""), _optional_text(data.get("currentPin")))
            except auth_manager.AuthError as exc:
                self.send_json(200, {"ok": False, "message": str(exc)})
                return
            self.send_json(200, result)
            return

        if path == "/api/auth/remove":
            data = self.read_json()
            if data is None:
                return
            try:
                result = self.state.auth.clear_pin(_optional_text(data.get("currentPin")))
            except auth_manager.AuthError as exc:
                self.send_json(200, {"ok": False, "message": str(exc)})
                return
            self.send_json(200, result)
            return

        if path == "/nanomdm/webhook":
            data = self.read_json()
            if data is None:
                return
            manager = getattr(self.state, "nanomdm", None)
            if manager is None:
                self.send_json(503, {"ok": False, "message": "The NanoMDM manager could not be loaded."})
                return
            self.send_json(200, manager.handle_webhook(data))
            return

        if path == "/api/nanomdm/install":
            data = self.read_json()
            if data is None:
                return
            self.call_nanomdm(lambda m: m.install(
                nanomdm_path=_optional_text(data.get("nanomdmPath")),
                scepserver_path=_optional_text(data.get("scepserverPath")),
            ))
            return

        if path == "/api/nanomdm/start":
            data = self.read_json()
            if data is None:
                return
            self.call_nanomdm(lambda m: m.start(helper_port=self.server.server_address[1]))
            return

        if path == "/api/nanomdm/stop":
            data = self.read_json()
            if data is None:
                return
            self.call_nanomdm(lambda m: m.stop())
            return

        if path == "/api/nanomdm/push/make-csr":
            data = self.read_json()
            if data is None:
                return
            self.call_nanomdm(lambda m: m.make_csr())
            return

        if path == "/api/nanomdm/push/upload":
            data = self.read_json()
            if data is None:
                return
            self.call_nanomdm(lambda m: m.upload_push_cert(
                cert_text=_optional_text(data.get("certPem")),
                key_text=_optional_text(data.get("keyPem")),
                cert_path=_optional_text(data.get("certPath")),
                key_path=_optional_text(data.get("keyPath")),
            ))
            return

        if path == "/api/nanomdm/tunnel":
            data = self.read_json()
            if data is None:
                return
            self.call_nanomdm(lambda m: m.set_tunnel(str(data.get("tunnelUrl") or ""), check=bool(data.get("check", True))))
            return

        if path.startswith("/api/nanomdm/devices/"):
            rest = path[len("/api/nanomdm/devices/"):]
            if rest.endswith("/command"):
                device_id = unquote(rest[:-len("/command")])
                data = self.read_json()
                if data is None:
                    return
                request_type = str(data.get("requestType") or "")
                self.call_nanomdm(lambda m: m.device_command(device_id, request_type))
                return
            if rest.endswith("/install-profile"):
                device_id = unquote(rest[:-len("/install-profile")])
                data = self.read_json()
                if data is None:
                    return
                profile = self.state.get_restrictions()
                if profile is None:
                    self.send_json(409, {
                        "ok": False,
                        "message": "There is no restrictions profile yet. Check at least one restriction and select Build files first.",
                    })
                    return
                self.call_nanomdm(lambda m: m.install_restrictions(device_id, profile))
                return

        if path == "/api/publish":
            data = self.read_json()
            if data is None:
                return
            enrollment = data.get("enrollmentMobileconfig")
            restrictions = data.get("restrictionsMobileconfig")
            cloud = data.get("cloudConfigurationPlist")
            if enrollment is not None and (not isinstance(enrollment, str) or not enrollment.strip()):
                self.send_json(400, {"ok": False, "message": "The enrollment profile is empty."})
                return
            if restrictions is not None and (not isinstance(restrictions, str) or not restrictions.strip()):
                restrictions = None
            if cloud is not None and (not isinstance(cloud, str) or not cloud.strip()):
                cloud = None
            if enrollment is not None and len(enrollment.encode("utf-8")) > MAX_BODY:
                self.send_json(413, {"ok": False, "message": "The enrollment profile is too large. The limit is 2 MB."})
                return
            if restrictions is not None and len(restrictions.encode("utf-8")) > MAX_BODY:
                self.send_json(413, {"ok": False, "message": "The restrictions profile is too large. The limit is 2 MB."})
                return
            if cloud is not None and len(cloud.encode("utf-8")) > MAX_BODY:
                self.send_json(413, {"ok": False, "message": "CloudConfigurationDetails is too large. The limit is 2 MB."})
                return
            if enrollment is None and restrictions is None and cloud is None:
                self.send_json(400, {"ok": False, "message": "There is nothing to publish."})
                return
            self.state.publish(
                enrollment.encode("utf-8") if enrollment is not None else None,
                restrictions.encode("utf-8") if restrictions is not None else None,
                cloud.encode("utf-8") if cloud is not None else None,
            )
            info = self.state.info()
            self.send_json(200, {
                "ok": True,
                "message": "The Mac helper is serving your files.",
                "enrollmentUrl": info["enrollmentUrl"],
                "restrictionsUrl": info["restrictionsUrl"] if restrictions is not None else None,
                "published": info["published"],
            })
            return

        if path in ("/mdm/checkin", "/mdm/server"):
            body = self.read_body()
            if body is None:
                return
            source = "check-in" if path == "/mdm/checkin" else "command poll"
            self.state.add_checkin(source, body)
            # No APNs push in Wi-Fi mode: answer with an empty plist and no commands.
            self.send_bytes(200, plistlib.dumps({}, fmt=plistlib.FMT_XML), "application/xml; charset=utf-8")
            return

        if path == "/api/phone/supervise":
            data = self.read_json()
            if data is None:
                return
            cloud = self.state.get_cloud_configuration()
            if cloud is None:
                self.send_json(409, {
                    "ok": False,
                    "message": "There is no CloudConfigurationDetails yet. Select Build files in Step 6 first.",
                })
                return
            if usb_supervisor is None:
                self.send_json(200, {
                    "ok": False,
                    "message": f"The USB supervision code could not be loaded: {USB_SUPERVISOR_IMPORT_ERROR}",
                })
                return
            result = usb_supervisor.run(
                cloud,
                confirm=data.get("confirm") is True,
                supervise_only=data.get("superviseOnly") is True,
            )
            self.send_json(200, result)
            return

        if path == "/api/phone/set-cloud-config":
            data = self.read_json()
            if data is None:
                return
            device_id = data.get("deviceId")
            if device_id is not None and (not isinstance(device_id, int) or isinstance(device_id, bool)):
                self.send_json(400, {"ok": False, "message": "The device ID must be a whole number."})
                return
            cloud = self.state.get_cloud_configuration()
            if cloud is None:
                self.send_json(409, {
                    "ok": False,
                    "message": "There is no CloudConfigurationDetails yet. Select Build files first.",
                })
                return
            if phone_bridge is None:
                self.send_json(200, {"ok": False, "message": f"The phone bridge could not be loaded: {PHONE_IMPORT_ERROR}"})
                return
            self.send_json(200, phone_bridge.set_cloud_configuration(cloud, device_id))
            return

        if path == "/api/phone/install-restrictions":
            data = self.read_json()
            if data is None:
                return
            device_id = data.get("deviceId")
            if device_id is not None and (not isinstance(device_id, int) or isinstance(device_id, bool)):
                self.send_json(400, {"ok": False, "message": "The device ID must be a whole number."})
                return
            profile = self.state.get_restrictions()
            if profile is None:
                self.send_json(409, {
                    "ok": False,
                    "message": "There is no restrictions profile yet. Check at least one restriction and select Build files first.",
                })
                return
            if phone_bridge is None:
                self.send_json(200, {"ok": False, "message": f"The phone bridge could not be loaded: {PHONE_IMPORT_ERROR}"})
                return
            self.send_json(200, phone_bridge.install_profile(profile, device_id))
            return

        self.send_json(404, {"ok": False, "message": "Not found."})

    def do_HEAD(self):  # noqa: N802
        self.do_GET()


def _optional_text(value):
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _query_device_id(query: dict):
    raw = query.get("deviceId")
    if not raw:
        return None
    try:
        return int(raw[0])
    except (TypeError, ValueError):
        return False


def create_server(host: str = "0.0.0.0", port: int = 8787, data_dir: str | os.PathLike | None = None,
                  lan_ip_value: str | None = None, auth_options: dict | None = None) -> FamiliOSServer:
    folder = data_dir or DEFAULT_DATA_DIR
    state = FamiliOSState(folder, lan_ip_value=lan_ip_value)
    if auth_options:
        state.auth = auth_manager.AuthManager(Path(folder) / "auth.json", **auth_options)
    httpd = FamiliOSServer((host, port), state)
    if nanomdm_manager is not None:
        state.nanomdm = nanomdm_manager.NanoMdmManager(
            folder,
            enrollment_getter=state.get_enrollment,
            restrictions_getter=state.get_restrictions,
            helper_port=httpd.server_address[1],
        )
    return httpd


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the FamiliOS helper server on this Mac.")
    parser.add_argument("--port", type=int, default=8787, help="Port to listen on (default 8787).")
    parser.add_argument("--host", default="0.0.0.0", help="Address to listen on (default all addresses, so the iPhone can reach it).")
    parser.add_argument("--no-open", action="store_true", help="Do not open the browser.")
    parser.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR), help="Folder for the published files.")
    args = parser.parse_args(argv)

    try:
        server = create_server(args.host, args.port, args.data_dir)
    except OSError as exc:
        print(f"[{APP_NAME}] Could not start on port {args.port}: {exc}", file=sys.stderr)
        print(f"[{APP_NAME}] Is another copy already running? Try: python3 server.py --port {args.port + 1}", file=sys.stderr)
        return 1

    state = server.state
    print("", flush=True)
    print(f"{APP_NAME} helper is running.", flush=True)
    print(f"  On this Mac, open:   {state.local_url}", flush=True)
    print(f"  On the iPhone:       {state.enrollment_url}  (Wi-Fi mode enrollment URL)", flush=True)
    if state.lan_ip == "127.0.0.1":
        print("  Warning: this Mac has no local network address. Connect the Mac to Wi-Fi for Wi-Fi mode.", flush=True)
    print("  Remote dashboard:    point a second free https tunnel at http://127.0.0.1:8787, set a PIN in Settings on the Mac", flush=True)
    print("                       and open the tunnel address on your other phone. The Mac must stay on and online.", flush=True)
    print("  The Mac may ask to allow incoming connections. Choose Allow so the iPhone can reach the helper.", flush=True)
    manager = getattr(state, "nanomdm", None)
    if manager is not None:
        print(f"  NanoMDM mode:       tunnel target {manager.status()['proxyTarget']} (NanoMDM is started for you if installed)", flush=True)
    print("  Press Control-C to stop.", flush=True)
    print("", flush=True)

    if manager is not None and manager.is_installed():
        try:
            started = manager.start(helper_port=state.port)
            print(f"[{APP_NAME}] {started['message']}", flush=True)
        except Exception as exc:
            print(f"[{APP_NAME}] NanoMDM did not start: {exc}", flush=True)

    if not args.no_open:
        def _open():
            time.sleep(0.6)
            try:
                webbrowser.open(state.local_url)
            except Exception:
                pass
        threading.Thread(target=_open, daemon=True).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print(f"\n[{APP_NAME}] Stopped.", flush=True)
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
