#!/usr/bin/env python3
"""FamiliOS remote access gate.

The dashboard on the Mac (http://localhost:8787) needs no PIN. When a request
comes from anything other than the Mac itself (through a tunnel or from
another device on the network), the helper asks for a PIN first.

This module stores only a PBKDF2-HMAC-SHA256 hash of the PIN with a random
salt, in a file only this user can read. The PIN itself is never written to
disk, logged or sent back. Sessions are random tokens kept in memory; they
expire after a period without use and after a maximum age. Wrong PINs are
rate limited with a growing lock-out time.

Uses only the Python standard library.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import threading
import time
from datetime import datetime
from pathlib import Path

COOKIE_NAME = "familios_session"
PIN_RE = re.compile(r"^[0-9]{6,12}$")
HASH_ITERATIONS = 210_000
DEFAULT_IDLE_SECONDS = 1800.0      # 30 minutes without use
DEFAULT_MAX_SECONDS = 12 * 3600.0  # 12 hours at most
DEFAULT_MAX_FAILURES = 5
DEFAULT_FAILURE_WINDOW = 600.0     # count failures in the last 10 minutes
DEFAULT_LOCK_SECONDS = 300.0       # first lock-out: 5 minutes
MAX_LOCK_SECONDS = 900.0           # longest lock-out: 15 minutes


class AuthError(Exception):
    """A plain-text error that the dashboard can show as one line."""


def validate_pin(pin) -> str | None:
    """Return a plain error message, or None when the PIN format is good."""
    if not isinstance(pin, str) or not PIN_RE.match(pin):
        return "The PIN must be 6 to 12 digits. Use numbers only."
    return None


class AuthManager:
    """Stores the PIN hash, sessions and rate limits for remote requests."""

    def __init__(self, auth_file: str | os.PathLike,
                 idle_seconds: float = DEFAULT_IDLE_SECONDS,
                 max_seconds: float = DEFAULT_MAX_SECONDS,
                 max_failures: int = DEFAULT_MAX_FAILURES,
                 failure_window: float = DEFAULT_FAILURE_WINDOW,
                 lock_seconds: float = DEFAULT_LOCK_SECONDS,
                 iterations: int = HASH_ITERATIONS):
        self.file = Path(auth_file)
        self.idle_seconds = float(idle_seconds)
        self.max_seconds = float(max_seconds)
        self.max_failures = int(max_failures)
        self.failure_window = float(failure_window)
        self.lock_seconds = float(lock_seconds)
        self.iterations = int(iterations)
        self.lock = threading.RLock()
        self._pin_data = self._load()
        self._sessions: dict[str, dict] = {}
        self._failures: dict[str, dict] = {}

    # ---------- PIN storage ----------

    def _load(self) -> dict | None:
        try:
            data = json.loads(self.file.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return None
            if data.get("algorithm") != "pbkdf2_sha256":
                return None
            salt = bytes.fromhex(str(data.get("salt", "")))
            digest = str(data.get("hash", ""))
            iterations = int(data.get("iterations", 0))
            if len(salt) < 8 or not digest or iterations < 1000:
                return None
            bytes.fromhex(digest)
            return data
        except (OSError, ValueError, TypeError):
            return None

    def _write(self, data: dict) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_name(f".{self.file.name}.tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self.file)
        try:
            os.chmod(self.file, 0o600)
        except OSError:
            pass

    def pin_configured(self) -> bool:
        with self.lock:
            return self._pin_data is not None

    def _hash(self, pin: str, salt: bytes, iterations: int) -> str:
        return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, iterations).hex()

    def verify_pin(self, pin) -> bool:
        if not isinstance(pin, str) or not pin:
            return False
        with self.lock:
            data = self._pin_data
            if data is None:
                return False
            salt = bytes.fromhex(data["salt"])
            iterations = int(data["iterations"])
            expected = str(data["hash"])
        try:
            candidate = self._hash(pin, salt, iterations)
        except (ValueError, TypeError):
            return False
        return hmac.compare_digest(candidate, expected)

    def set_pin(self, new_pin: str, current_pin: str | None = None) -> dict:
        error = validate_pin(new_pin)
        if error:
            raise AuthError(error)
        with self.lock:
            if self._pin_data is not None:
                if not isinstance(current_pin, str) or not current_pin:
                    raise AuthError("Type the current PIN first to change it.")
                if not self.verify_pin(current_pin):
                    raise AuthError("The current PIN is not correct.")
            salt = secrets.token_bytes(16)
            data = {
                "version": 1,
                "algorithm": "pbkdf2_sha256",
                "iterations": self.iterations,
                "salt": salt.hex(),
                "hash": self._hash(new_pin, salt, self.iterations),
                "updatedAt": datetime.now().isoformat(timespec="seconds"),
            }
            self._write(data)
            self._pin_data = data
            # A new PIN logs out every remote session.
            self._sessions.clear()
        return {"ok": True, "message": "The PIN is saved. Use it to open this dashboard from another phone."}

    def clear_pin(self, current_pin: str | None = None) -> dict:
        with self.lock:
            if self._pin_data is None:
                self._sessions.clear()
                return {"ok": True, "message": "No PIN is set. Remote access from another phone is off."}
            if not isinstance(current_pin, str) or not self.verify_pin(current_pin):
                raise AuthError("The current PIN is not correct. Type the current PIN to remove it.")
            self._pin_data = None
            self._sessions.clear()
            try:
                self.file.unlink()
            except FileNotFoundError:
                pass
            except OSError:
                pass
        return {"ok": True, "message": "The PIN was removed. Remote access from another phone is off."}

    # ---------- rate limiting for wrong PINs ----------

    def _prune_locked(self, key: str, now: float) -> dict | None:
        entry = self._failures.get(key)
        if not entry:
            return None
        cutoff = now - self.failure_window
        entry["failures"] = [t for t in entry.get("failures", []) if t > cutoff]
        return entry

    def retry_after(self, key: str, now: float | None = None) -> int:
        """Seconds the client must wait before trying again. 0 when allowed."""
        moment = time.time() if now is None else float(now)
        with self.lock:
            entry = self._prune_locked(key, moment)
            if not entry:
                return 0
            locked_until = float(entry.get("locked_until", 0))
            if locked_until > moment:
                return int(math.ceil(locked_until - moment))
            if not entry["failures"] and not entry.get("lock_count"):
                self._failures.pop(key, None)
            return 0

    def record_failure(self, key: str, now: float | None = None) -> int:
        """Count a wrong PIN. Returns seconds to wait, or 0 when still allowed."""
        moment = time.time() if now is None else float(now)
        with self.lock:
            entry = self._prune_locked(key, moment)
            if entry is None:
                entry = {"failures": [], "locked_until": 0, "lock_count": 0}
                self._failures[key] = entry
            entry["failures"].append(moment)
            if len(entry["failures"]) >= self.max_failures:
                entry["lock_count"] = int(entry.get("lock_count", 0)) + 1
                duration = min(self.lock_seconds * (2 ** (entry["lock_count"] - 1)), MAX_LOCK_SECONDS)
                entry["locked_until"] = moment + duration
                entry["failures"] = []
            return self.retry_after(key, moment)

    def reset_failures(self, key: str) -> None:
        with self.lock:
            self._failures.pop(key, None)

    # ---------- sessions ----------

    def create_session(self, now: float | None = None) -> str:
        moment = time.time() if now is None else float(now)
        token = secrets.token_urlsafe(32)
        with self.lock:
            # Drop expired sessions so the table cannot grow without limit.
            for old, data in list(self._sessions.items()):
                if (moment - data["created"] > self.max_seconds
                        or moment - data["last"] > self.idle_seconds):
                    self._sessions.pop(old, None)
            self._sessions[token] = {"created": moment, "last": moment}
        return token

    def session_valid(self, token, now: float | None = None) -> bool:
        if not isinstance(token, str) or not token:
            return False
        moment = time.time() if now is None else float(now)
        with self.lock:
            data = self._sessions.get(token)
            if not data:
                return False
            if moment - data["created"] > self.max_seconds or moment - data["last"] > self.idle_seconds:
                self._sessions.pop(token, None)
                return False
            data["last"] = moment
            return True

    def delete_session(self, token) -> None:
        if not isinstance(token, str):
            return
        with self.lock:
            self._sessions.pop(token, None)

    def clear_sessions(self) -> None:
        with self.lock:
            self._sessions.clear()
