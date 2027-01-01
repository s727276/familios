"""Tests for the FamiliOS remote-access PIN gate: PIN hashing, sessions, expiry
and wrong-PIN rate limiting.

Run: python3 -m unittest discover -s test -p 'test_*.py'  (in the familios folder)
"""

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import auth  # noqa: E402


class AuthManagerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "auth.json"

    def tearDown(self):
        self.tmp.cleanup()

    def manager(self, **options):
        options.setdefault("iterations", 1000)
        return auth.AuthManager(self.path, **options)

    # ---------- PIN format and hashing ----------

    def test_pin_format_is_6_to_12_digits(self):
        self.assertIsNone(auth.validate_pin("123456"))
        self.assertIsNone(auth.validate_pin("123456789012"))
        for bad in ("", "12345", "1234567890123", "12345a", "123 456", "abcdef", "١٢٣٤٥٦", None, 123456):
            self.assertIsNotNone(auth.validate_pin(bad), repr(bad))

    def test_only_a_hash_is_stored_never_the_pin(self):
        manager = self.manager()
        self.assertFalse(manager.pin_configured())
        pin = "482915"
        result = manager.set_pin(pin)
        self.assertTrue(result["ok"])
        self.assertNotIn(pin, json.dumps(result))
        self.assertTrue(manager.pin_configured())

        raw = self.path.read_text(encoding="utf-8")
        self.assertNotIn(pin, raw)
        stored = json.loads(raw)
        self.assertEqual(stored["algorithm"], "pbkdf2_sha256")
        self.assertEqual(stored["iterations"], 1000)
        self.assertGreaterEqual(len(bytes.fromhex(stored["salt"])), 16)
        self.assertNotEqual(stored["hash"], pin)
        if os.name == "posix":
            self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

        # A new process (new manager) can check the PIN from the file alone.
        again = self.manager()
        self.assertTrue(again.verify_pin(pin))
        self.assertFalse(again.verify_pin("482916"))
        self.assertFalse(again.verify_pin(""))
        self.assertFalse(again.verify_pin(None))

    def test_same_pin_gets_a_new_salt_on_each_save(self):
        manager = self.manager()
        manager.set_pin("111111")
        first = json.loads(self.path.read_text(encoding="utf-8"))
        manager.set_pin("111111", current_pin="111111")
        second = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertNotEqual(first["salt"], second["salt"])
        self.assertNotEqual(first["hash"], second["hash"])

    def test_changing_and_removing_a_pin_needs_the_current_pin(self):
        manager = self.manager()
        with self.assertRaises(auth.AuthError):
            manager.set_pin("12345")
        manager.set_pin("246810")

        with self.assertRaises(auth.AuthError) as caught:
            manager.set_pin("135790")
        self.assertIn("current PIN", str(caught.exception))
        with self.assertRaises(auth.AuthError):
            manager.set_pin("135790", current_pin="000000")
        self.assertTrue(manager.verify_pin("246810"))

        manager.set_pin("135790", current_pin="246810")
        self.assertTrue(manager.verify_pin("135790"))
        self.assertFalse(manager.verify_pin("246810"))

        with self.assertRaises(auth.AuthError):
            manager.clear_pin()
        with self.assertRaises(auth.AuthError):
            manager.clear_pin("246810")
        result = manager.clear_pin("135790")
        self.assertTrue(result["ok"])
        self.assertFalse(manager.pin_configured())
        self.assertFalse(self.path.exists())
        self.assertFalse(self.manager().pin_configured())

        # Removing a PIN when none is set is a plain success, not an error.
        self.assertTrue(manager.clear_pin()["ok"])

    def test_changing_or_removing_the_pin_ends_every_session(self):
        manager = self.manager()
        manager.set_pin("246810")
        token_one = manager.create_session()
        token_two = manager.create_session()
        self.assertTrue(manager.session_valid(token_one))
        manager.set_pin("135790", current_pin="246810")
        self.assertFalse(manager.session_valid(token_one))
        self.assertFalse(manager.session_valid(token_two))

        token_three = manager.create_session()
        self.assertTrue(manager.session_valid(token_three))
        manager.clear_pin("135790")
        self.assertFalse(manager.session_valid(token_three))

    # ---------- sessions ----------

    def test_sessions_expire_after_idle_time_and_after_max_age(self):
        manager = self.manager(idle_seconds=10, max_seconds=100)
        token = manager.create_session(now=1000)
        self.assertFalse(manager.session_valid("not-a-session", now=1000))
        self.assertFalse(manager.session_valid("", now=1000))
        self.assertTrue(manager.session_valid(token, now=1005))

        # Using the session keeps it alive while under the idle limit.
        self.assertTrue(manager.session_valid(token, now=1014))
        self.assertTrue(manager.session_valid(token, now=1023))
        # 10 seconds without use ends the session.
        self.assertFalse(manager.session_valid(token, now=1033.5))
        self.assertFalse(manager.session_valid(token, now=1024))

        # A session used all the time still ends at the maximum age.
        second = manager.create_session(now=2000)
        moment = 2000.0
        while moment < 2090:
            moment += 5
            self.assertTrue(manager.session_valid(second, now=moment))
        self.assertFalse(manager.session_valid(second, now=2100.5))

    def test_tokens_are_long_random_and_can_be_deleted(self):
        manager = self.manager()
        first = manager.create_session()
        second = manager.create_session()
        self.assertNotEqual(first, second)
        self.assertGreaterEqual(len(first), 40)
        manager.delete_session(first)
        self.assertFalse(manager.session_valid(first))
        self.assertTrue(manager.session_valid(second))
        manager.delete_session("unknown")
        manager.delete_session(None)
        manager.clear_sessions()
        self.assertFalse(manager.session_valid(second))

    # ---------- wrong-PIN rate limit ----------

    def test_wrong_pin_lock_out_doubles_and_is_capped(self):
        manager = self.manager(max_failures=3, failure_window=600, lock_seconds=100)
        key = "203.0.113.9"
        self.assertEqual(manager.record_failure(key, now=0), 0)
        self.assertEqual(manager.record_failure(key, now=1), 0)
        self.assertEqual(manager.retry_after(key, now=1), 0)
        self.assertEqual(manager.record_failure(key, now=2), 100)
        self.assertEqual(manager.retry_after(key, now=2), 100)
        self.assertEqual(manager.retry_after(key, now=52), 50)
        self.assertEqual(manager.retry_after(key, now=102), 0)

        # Next three failures lock for twice as long.
        for moment in (103, 104, 105):
            wait = manager.record_failure(key, now=moment)
        self.assertEqual(wait, 200)
        self.assertEqual(manager.retry_after(key, now=106), 199)

        # The lock-out is capped at 15 minutes however many times it repeats.
        moment = 400.0
        last = 0
        for _ in range(20):
            for _ in range(3):
                moment += 1
                last = manager.record_failure(key, now=moment)
            moment += last + 1
        self.assertEqual(last, auth.MAX_LOCK_SECONDS)

    def test_rate_limit_is_per_client_and_can_be_reset(self):
        manager = self.manager(max_failures=2, failure_window=100, lock_seconds=30)
        self.assertEqual(manager.record_failure("client-a", now=0), 0)
        self.assertEqual(manager.record_failure("client-a", now=1), 30)
        self.assertEqual(manager.retry_after("client-a", now=2), 29)
        self.assertEqual(manager.retry_after("client-a", now=31), 0)
        self.assertEqual(manager.retry_after("client-b", now=2), 0)

        # A correct PIN clears the failures for that client.
        manager.reset_failures("client-a")
        self.assertEqual(manager.retry_after("client-a", now=3), 0)
        self.assertEqual(manager.record_failure("client-a", now=4), 0)

        # Old failures outside the window do not count any more.
        self.assertEqual(manager.record_failure("client-c", now=0), 0)
        self.assertEqual(manager.record_failure("client-c", now=200), 0)
        self.assertEqual(manager.retry_after("client-c", now=200), 0)


if __name__ == "__main__":
    unittest.main()
