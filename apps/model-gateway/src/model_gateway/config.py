"""What ``model-gateway`` is configured with: option -> environment -> file, no named defaults.

File: ``$XDG_CONFIG_HOME/model-gateway/config.toml`` (or ``MODEL_GATEWAY_CONFIG``). Server
settings sit at the top level or under ``[server]``; each profile is a ``[profiles.<name>]``
table. There is no default port, no default key and no default profile: each refuses,
naming what sets it.
"""

from __future__ import annotations

import ipaddress
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from opscore import config as opsconfig
from opscore.config import Config, Product, Setting, Value
from opscore.errors import ConfigError

from model_gateway.ports import Budget, Prices, Profile

NAME = "model-gateway"
TIERS = ("large", "medium", "small")
BUDGET_MODES = ("soft", "hard")
PROFILE_KEYS = frozenset({"backend", "model", "tiers", "budget", "prices", "max_tokens", "models"})


def port(value: Any) -> int:
    try:
        found = value if isinstance(value, int) else int(opsconfig.text(value))
    except ValueError:
        raise ValueError("expected a port number") from None
    if isinstance(found, bool) or not 1 <= found <= 65535:
        raise ValueError("expected a port between 1 and 65535")
    return found


def variable(value: Any) -> str:
    found = opsconfig.text(value).strip()
    if not found or not found.replace("_", "").isalnum():
        raise ValueError("expected an environment variable name")
    return found


def _state_home() -> Path:
    xdg = os.environ.get("XDG_STATE_HOME", "").strip()
    return Path(xdg) if xdg and Path(xdg).is_absolute() else Path.home() / ".local/state"


def product() -> Product:
    """Built per call: the default log path follows ``$XDG_STATE_HOME``."""
    state = _state_home() / NAME

    def setting(key: str, parse: Any, default: Any, help_: str) -> Setting:
        return Setting(key, parse, default, help_, f"MODEL_GATEWAY_{key.upper()}")

    return Product(
        NAME,
        (
            setting("port", port, None, "Port to listen on; required, there is no default."),
            setting("host", opsconfig.text, "127.0.0.1", "Address to listen on."),
            setting(
                "allow_remote",
                opsconfig.flag,
                False,
                "Allow an address other than loopback (the key is still required).",
            ),
            setting(
                "key_env",
                variable,
                "MODEL_GATEWAY_KEY",
                "The variable holding the gateway key; the server refuses to start without it.",
            ),
            setting(
                "profile", opsconfig.text, "", "The profile /v1/messages serves; empty = none."
            ),
            setting("usage_log", opsconfig.path, state / "usage.jsonl", "The usage log."),
            setting(
                "log_bodies",
                opsconfig.flag,
                False,
                "Also write request and response bodies, to a 0600 file beside the usage log.",
            ),
            setting(
                "ping_seconds",
                opsconfig.period,
                10.0,
                "Seconds of silence before a stream says `ping`.",
            ),
        ),
        tables=frozenset({"server", "profiles"}),
    )


@dataclass(frozen=True)
class Settings:
    config: Config
    profiles: Mapping[str, Profile]
    warnings: tuple[str, ...]

    def __getitem__(self, key: str) -> Any:
        return self.config[key]

    @property
    def bodies_log(self) -> Path:
        log: Path = self.config["usage_log"]
        return log.with_name(log.stem + ".bodies.jsonl")


def load(
    *, options: Mapping[str, Any] | None = None, environ: Mapping[str, str] | None = None
) -> Settings:
    found = product()
    env = os.environ if environ is None else environ
    loaded = found.load(options=options, environ=env)
    data, target = found.read(env)
    server = data.get("server", {})
    warnings = list(loaded.warnings)
    if not isinstance(server, dict):
        raise ConfigError(f"config file {target}: [server] must be a table")
    values = dict(loaded.values)
    known = {s.key: s for s in loaded.settings}
    for key, raw in server.items():
        if key not in known:
            warnings.append(f"config file {target}: unknown key 'server.{key}'")
            continue
        if values[key].source == "default":
            values[key] = Value(
                _parse(known[key], raw, f"{target}: server.{key}"), f"file {target}"
            )
    profiles = parse_profiles(data.get("profiles", {}), str(target), warnings)
    return Settings(replace(loaded, values=values), profiles, tuple(warnings))


def _parse(setting: Setting, raw: Any, where: str) -> Any:
    try:
        return setting.parse(raw)
    except (TypeError, ValueError) as exc:
        raise ConfigError(f"{where}: {exc}", detail=setting.help) from exc


def parse_profiles(raw: Any, where: str, warnings: list[str]) -> dict[str, Profile]:
    if not isinstance(raw, dict):
        raise ConfigError(f"config file {where}: [profiles] must hold one table per profile")
    return {name: parse_profile(name, table, where) for name, table in raw.items()}


def parse_profile(name: str, table: Any, where: str = "") -> Profile:
    at = f"config file {where}: profiles.{name}" if where else f"profile {name}"
    if not isinstance(table, dict):
        raise ConfigError(f"{at}: must be a table")
    for key in ("backend", "model"):
        if not isinstance(table.get(key), str) or not table[key].strip():
            raise ConfigError(f"{at}: `{key}` is required", detail="there is no default")
    tiers = table.get("tiers", {})
    if not isinstance(tiers, dict) or any(
        k not in TIERS or not isinstance(v, str) or not v for k, v in tiers.items()
    ):
        raise ConfigError(f"{at}.tiers: keys are {', '.join(TIERS)}, each naming a model")
    prices = _prices(table.get("prices"), at)
    budget = _budget(table.get("budget"), at)
    if budget is not None and prices is None:
        raise ConfigError(
            f"{at}: a budget needs `prices`",
            detail="set prices = { input = <per million tokens>, output = <per million tokens> }",
        )
    max_tokens = table.get("max_tokens", 4096)
    if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens < 1:
        raise ConfigError(f"{at}.max_tokens: expected a whole number above 0")
    models = table.get("models", [])
    if not isinstance(models, list) or not all(isinstance(m, str) for m in models):
        raise ConfigError(f"{at}.models: expected a list of model names")
    return Profile(
        name=name,
        backend=table["backend"].strip(),
        model=table["model"].strip(),
        tiers=dict(tiers),
        options={k: v for k, v in table.items() if k not in PROFILE_KEYS},
        budget=budget,
        prices=prices,
        max_tokens=max_tokens,
        models=tuple(models),
    )


def _number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and value >= 0


def _prices(raw: Any, at: str) -> Prices | None:
    if raw is None:
        return None
    if (
        not isinstance(raw, dict)
        or set(raw) != {"input", "output"}
        or not all(_number(v) for v in raw.values())
    ):
        raise ConfigError(f"{at}.prices: expected {{ input = <n>, output = <n> }} per million")
    return Prices(float(raw["input"]), float(raw["output"]))


def _budget(raw: Any, at: str) -> Budget | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or not set(raw) <= {"daily_usd", "mode"}:
        raise ConfigError(f'{at}.budget: expected {{ daily_usd = <n>, mode = "soft"|"hard" }}')
    daily = raw.get("daily_usd")
    if not _number(daily) or not daily:
        raise ConfigError(f"{at}.budget.daily_usd: expected a number above 0")
    mode = raw.get("mode", "soft")
    if mode not in BUDGET_MODES:
        raise ConfigError(f"{at}.budget.mode: expected soft or hard")
    return Budget(float(daily), mode)


# --- refusals at start -----------------------------------------------------------------
def require_port(settings: Settings) -> int:
    found = settings["port"]
    if found is None:
        raise ConfigError(
            "no port: set --port, MODEL_GATEWAY_PORT or `port` under [server]",
            detail="there is no default port",
        )
    return int(found)


def require_key(settings: Settings, environ: Mapping[str, str] | None = None) -> str:
    """The gateway key, from the variable ``key_env`` names. Refuses when it is unset."""
    from opscore import secrets

    name = settings["key_env"]
    env = os.environ if environ is None else environ
    value = env.get(name, "").strip() if environ is not None else secrets.from_env(name)
    if not value:
        raise ConfigError(
            f"no gateway key: set {name}",
            detail="every request must carry it; the server does not start without one",
        )
    return value


def require_bind(settings: Settings) -> str:
    """The address, refused off loopback without ``--allow-remote``."""
    host = str(settings["host"]).strip()
    if is_loopback(host) or settings["allow_remote"]:
        return host
    raise ConfigError(
        f"{host} is not a loopback address: pass --allow-remote (or MODEL_GATEWAY_ALLOW_REMOTE=1)",
        detail="off loopback, anyone who can reach the port can spend the backends' keys",
    )


def is_loopback(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def example() -> str:
    lines = [product().example(), ""]
    lines += [
        "# Each profile names a backend (an installed `model_gateway.backends` entry point)",
        "# and a model. Nothing has a default.",
        "# [profiles.<name>]",
        '# backend = "<backend key>"',
        '# model = "<model>"',
        '# tiers = { large = "<model>", medium = "<model>", small = "<model>" }',
        "# prices = { input = <per million tokens>, output = <per million tokens> }",
        '# budget = { daily_usd = 5, mode = "soft" }   # soft warns, hard refuses',
        "# max_tokens = 4096",
        "# ...and the backend's own keys (base_url_env, key_env, ...)",
    ]
    return "\n".join(lines)
