"""What ``device-watch`` can be configured with.

No device, no notifier device and no package is built in: each names somebody's phone or
app. Unset, the command that needs one refuses and names the variable.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from opscore import config
from opscore.config import Config, Product, Setting

NOTIFIERS = ("kdeconnect", "command", "none")
DEVICES = ("android",)


def choice(options: tuple[str, ...]) -> Any:
    def parse(value: Any) -> str:
        found = config.text(value).strip().lower()
        if found not in options:
            raise ValueError(f"expected one of {', '.join(options)}")
        return found

    return parse


def optional(value: Any) -> str | None:
    found = config.text(value).strip()
    return found or None


def notifier(value: Any) -> str | None:
    """Three states: unset refuses (``None``); ``none`` is the deliberate "do not push"."""
    found = optional(value)
    return None if found is None else choice(NOTIFIERS)(found)


def _s(key: str, parse: Any, default: Any, help: str) -> Setting:
    return Setting(key, parse, default, help, f"DEVICE_WATCH_{key.upper()}")


PRODUCT = Product(
    "device-watch",
    (
        _s("device", choice(DEVICES), "android", "The device backend."),
        _s("adb", config.program, "adb", "The adb program: a name on PATH or a path."),
        _s(
            "serial",
            optional,
            None,
            "A glob over adb serials and mDNS names (`adb-ABC123-*`, `192.0.2.*`). "
            "Unset: the first non-emulator device adb lists.",
        ),
        _s("emulators", config.flag, False, "Accept an emulator as the device."),
        _s(
            "mdns_connect",
            config.flag,
            True,
            "When no device is listed, `adb connect` the first matching wireless-debugging "
            "endpoint advertised over mDNS.",
        ),
        _s(
            "notifier",
            notifier,
            None,
            "Where `need` pushes: kdeconnect, command or none. Unset: `need` refuses.",
        ),
        _s("kdeconnect", config.program, "kdeconnect-cli", "The KDE Connect CLI."),
        _s(
            "kde_device",
            optional,
            None,
            "The KDE Connect device id (`kdeconnect-cli -a`). Unset: the one reachable device.",
        ),
        _s(
            "notify_command",
            optional,
            None,
            "For notifier = command: a shell command; the message is $1.",
        ),
        _s("prefix", config.text, "device-watch", "The first words of every push."),
        _s(
            "ready_message",
            optional,
            None,
            "Optional instruction emitted by `watch` when the device becomes ready.",
        ),
        _s("poll_seconds", config.period, 3.0, "Seconds between probes."),
        _s("remind_seconds", config.period, 600.0, "Seconds between reminder pushes."),
        _s("timeout_seconds", config.period, 3600.0, "Seconds `need` waits before giving up."),
        _s("adb_timeout_seconds", config.period, 5.0, "Seconds one adb command may take."),
        _s("shot_timeout_seconds", config.period, 15.0, "Seconds a screen capture may take."),
        _s(
            "shot_package",
            optional,
            None,
            "The only app `shot` may capture. Unset: `shot` needs --package.",
        ),
        _s("dry_run", config.flag, False, "Print what would be pushed; push nothing."),
    ),
)


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Config:
    return PRODUCT.load(options=options, environ=environ)
