"""Shared fakes for the mock tests. No USB device and no network are used."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from supv.device import DeviceInfo  # noqa: E402

ACK = {"Status": "Acknowledged"}


def ack(config=None):
    reply = {"Status": "Acknowledged"}
    if config is not None:
        reply["CloudConfiguration"] = dict(config)
    return reply


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps = []

    def clock(self):
        return self.now

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


class FakeBackend:
    """Scripted device backend. Scripts are consumed first; then 'always' applies."""

    def __init__(self, **device_overrides):
        device = dict(
            name="Andrew's iPhone",
            product_type="iPhone12,8",
            product_version="27.2",
            build_version="24C105",
            udid="00008101-TESTUDID",
            serial="SERIAL123",
            device_class="iPhone",
            locked=False,
            paired=True,
            setup_mode=None,
        )
        device.update(device_overrides)
        self.device = DeviceInfo(**device)
        self.calls = []
        self.get_script = []
        self.set_script = []
        self.pair_script = []
        self.info_script = []
        self.always = {}
        self.info_error = None
        self.pair_calls = 0
        self.sent_configs = []
        self.cloud_config = None
        self.restores = []
        self.restore_lines = []
        self.restore_error = None

    def _scripted(self, queue, name, default):
        if queue:
            item = queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            if callable(item):
                return item()
            return item
        if name in self.always:
            item = self.always[name]
            if isinstance(item, BaseException):
                raise item
            return item
        return default()

    def info(self):
        self.calls.append("info")
        if self.info_script:
            item = self.info_script.pop(0)
            if isinstance(item, BaseException):
                raise item
            return item
        if self.info_error:
            raise self.info_error
        return self.device

    def pair(self, timeout=90):
        self.calls.append("pair")
        self.pair_calls += 1

        def default_pair():
            self.device.paired = True
            return self.device

        return self._scripted(self.pair_script, "pair", default_pair)

    def get_cloud_configuration(self):
        self.calls.append("get")

        def default_get():
            if self.cloud_config is None:
                return ack(None)
            return ack(self.cloud_config)

        return self._scripted(self.get_script, "get", default_get)

    def set_cloud_configuration(self, cloud_configuration):
        self.calls.append("set")
        self.sent_configs.append(dict(cloud_configuration))

        def default_set():
            self.cloud_config = dict(cloud_configuration)
            return ack(None)

        return self._scripted(self.set_script, "set", default_set)

    def restore(self, backup_root, udid, on_line=None):
        self.calls.append("restore")
        self.restores.append((Path(backup_root), udid))
        for line in self.restore_lines:
            if on_line:
                on_line(line)
        if self.restore_error:
            raise self.restore_error
