"""Instance configuration: resolve a named IP-Symcon target to an IPSClient.

Two sources, in order:

1. **Multi-instance YAML** at ``IPS_INSTANCES_FILE`` — named connections:

   ```yaml
   default: home
   instances:
     home:
       url: http://192.168.1.10:3777/api/
       user: ""
       password: ""
     linux:
       url: http://192.168.1.20:3777/api/
   ```

2. **Single env** (``IPS_URL`` / ``IPS_USER`` / ``IPS_PASSWORD``) — used as the implicit
   ``default`` instance when no YAML file is configured. Keeps single-instance setups
   working unchanged (backward compatible).
"""

from __future__ import annotations

import os
from pathlib import Path

from .client import IPSClient, IPSConfigError


def _load_instances() -> tuple[dict[str, dict], str | None]:
    """Return (instances map, default name) from the YAML file or the single-env fallback."""
    path = os.environ.get("IPS_INSTANCES_FILE", "").strip()
    if path:
        import yaml  # imported lazily so single-instance setups don't need PyYAML

        raw = Path(path).expanduser().read_text(encoding="utf-8")
        data = yaml.safe_load(raw) or {}
        instances = data.get("instances") or {}
        if not isinstance(instances, dict) or not instances:
            raise IPSConfigError(f"IPS_INSTANCES_FILE '{path}' has no 'instances' map.")
        return instances, data.get("default")

    url = os.environ.get("IPS_URL", "").strip()
    if url:
        return {
            "default": {
                "url": url,
                "user": os.environ.get("IPS_USER", ""),
                "password": os.environ.get("IPS_PASSWORD", ""),
            }
        }, "default"

    return {}, None


def resolve_instance_name(instance: str | None = None) -> str:
    """Resolve the effective instance name without building a client.

    Split out so the write gate can ask *which* instance a call would hit before
    deciding whether it may proceed — see ``instance_write_enabled``.
    """
    instances, default = _load_instances()
    if not instances:
        raise IPSConfigError(
            "No IP-Symcon instance configured. Set IPS_URL (single instance) or "
            "IPS_INSTANCES_FILE pointing at an instances YAML (multi-instance)."
        )
    name = instance or default or os.environ.get("IPS_DEFAULT_INSTANCE") or None
    if name is None:
        if len(instances) == 1:
            name = next(iter(instances))
        else:
            raise IPSConfigError(
                f"No instance given and no default set. Available: {', '.join(instances)}."
            )
    if name not in instances:
        raise IPSConfigError(f"Unknown instance '{name}'. Available: {', '.join(instances)}.")
    return name


def _instance_flag(instance: str | None, key: str) -> bool | None:
    """Read a boolean per-instance flag from the YAML, or ``None`` if not configured."""
    instances, _ = _load_instances()
    try:
        name = resolve_instance_name(instance)
    except IPSConfigError:
        return None
    cfg = instances.get(name) or {}
    value = cfg.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        return value
    # YAML may hand us a string ("true"/"yes"); anything unrecognised counts as False.
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def instance_config_export_enabled(instance: str | None = None) -> bool | None:
    """Per-instance ``allow_config_export`` from the YAML, or ``None`` if not configured.

    Same asymmetry as ``enable_write``: it can only take the permission away, never grant it
    without the process-wide ``IPS_ALLOW_CONFIG_EXPORT``.
    """
    return _instance_flag(instance, "allow_config_export")


def instance_write_enabled(instance: str | None = None) -> bool | None:
    """Per-instance write permission from the YAML, or ``None`` if not configured.

    ``None`` means "the instance says nothing" — the caller then falls back to the
    global ``IPS_ENABLE_WRITE`` alone, which keeps every existing setup working.

    ⚠️ **Why this exists (2026-08-15, security review).** Until now the only gate was
    the process-wide ``IPS_ENABLE_WRITE``. The README recommended enabling writes
    "only against a test/staging instance" — but that was *not configurable*: the
    instances YAML knew only url/user/password. Anyone enabling writes for a
    migration target (``linux``) unavoidably opened the production instance
    (``home``) as well — a lived-in house with heating, blinds and sockets. A
    forgotten ``instance`` parameter falls back to the default, and the default is
    the house.
    """
    return _instance_flag(instance, "enable_write")


def make_client(instance: str | None = None) -> IPSClient:
    """Build an IPSClient for the named instance (or the default)."""
    instances, default = _load_instances()
    if not instances:
        raise IPSConfigError(
            "No IP-Symcon instance configured. Set IPS_URL (single instance) or "
            "IPS_INSTANCES_FILE pointing at an instances YAML (multi-instance)."
        )

    name = instance or default or os.environ.get("IPS_DEFAULT_INSTANCE") or None
    if name is None:
        if len(instances) == 1:
            name = next(iter(instances))
        else:
            raise IPSConfigError(
                f"No instance given and no default set. Available: {', '.join(instances)}."
            )
    if name not in instances:
        raise IPSConfigError(f"Unknown instance '{name}'. Available: {', '.join(instances)}.")

    cfg = instances[name] or {}
    return IPSClient(url=cfg.get("url"), user=cfg.get("user"), password=cfg.get("password"))
