"""GATT connect via bleak-retry-connector (HA / bluetooth_proxy aware).

``establish_connection`` marks the client for HA's Bleak wrapper so ESPHome
proxies get proper slot handling. Do not call bare ``BleakClient.connect()`` —
that skips retries and triggers the habluetooth warning.

Outer advertisement / attempt budgeting lives in ``device.py``; keep
``max_attempts`` small here so sleepy ESL tags are not burned by the connector's
missing-device loop.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from .errors import TransferError

_LOGGER = logging.getLogger(__name__)

# Device-level retry waits for the next advertisement; avoid nested long loops.
_DEFAULT_ESTABLISH_ATTEMPTS = 2

__all__ = ["async_gatt_connect", "is_retryable_connect_error"]


def is_retryable_connect_error(err: Exception) -> bool:
    """True when waiting for another advertisement is worth it."""
    text = str(err).lower()
    needles = (
        "connection slot",
        "out of connection slots",
        "no backend",
        "not found",
        "no scanner currently",
        "esp_gatt_conn",
        # Transient ESPHome proxy / GATT stack failures (e.g. error=129).
        "esp_gatt_error",
        "gatt operation error",
        "error=129",
        "description=internal error",
        "bluetooth gatt error",
        "disconnected",
        "timeout",
        "timed out",
        "in progress",
        "inprogress",  # org.bluez.Error.InProgress
    )
    return any(needle in text for needle in needles)


async def async_gatt_connect(
    ble_device: Any,
    *,
    timeout_s: float = 15.0,
    name: str | None = None,
    ble_device_callback: Callable[[], Any | None] | None = None,
    max_attempts: int = _DEFAULT_ESTABLISH_ATTEMPTS,
) -> Any:
    """Connect GATT through ``bleak_retry_connector.establish_connection``."""
    try:
        from bleak_retry_connector import (
            BleakClientWithServiceCache,
            establish_connection,
        )
    except ImportError as err:
        raise TransferError(
            "bleak-retry-connector is required for Bluetooth transfers"
        ) from err

    timeout = max(5.0, min(30.0, float(timeout_s)))
    attempts = max(1, int(max_attempts))
    address = getattr(ble_device, "address", None) or "?"
    connect_name = name or f"ESL {address}"

    kwargs: dict[str, Any] = {
        "max_attempts": attempts,
        # Fresh discovery each transfer — stale cache can miss the ink service.
        "use_services_cache": False,
        "timeout": timeout,
    }
    if ble_device_callback is not None:
        kwargs["ble_device_callback"] = ble_device_callback

    _LOGGER.info(
        "Connecting via establish_connection (%s, timeout=%.0fs, "
        "max_attempts=%s)",
        connect_name,
        timeout,
        attempts,
    )
    # Do not wrap in a short wait_for: cancelling mid-connect leaves BlueZ /
    # proxy stacks in InProgress and breaks the next advertisement attempt.
    try:
        client = await establish_connection(
            BleakClientWithServiceCache,
            ble_device,
            connect_name,
            **kwargs,
        )
    except Exception as err:
        raise TransferError(
            f"BLE connect failed: {type(err).__name__}: {err}"
        ) from err

    if not getattr(client, "is_connected", False):
        raise TransferError("BLE connect returned but client is not connected")
    return client
