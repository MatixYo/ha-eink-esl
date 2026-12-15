"""Retry classification for BLE connect / proxy GATT failures."""

from __future__ import annotations

import pytest

from custom_components.eink_esl.ble.connect import is_retryable_connect_error
from custom_components.eink_esl.ble.errors import TransferError


@pytest.mark.parametrize(
    "message",
    [
        "BLE connect failed: BleakError: Error ESP_GATT_ERROR while connecting: "
        "Connection failed due to GATT operation error",
        "Bluetooth GATT Error address=AA:BB:CC:DD:EE:FF handle=21 "
        "error=129 description=Internal error",
        "out of connection slots",
        "no scanner currently has it",
        "org.bluez.Error.InProgress",
        "BLE connect timed out after 17s",
    ],
)
def test_retryable_connect_errors(message: str) -> None:
    assert is_retryable_connect_error(TransferError(message))


@pytest.mark.parametrize(
    "message",
    [
        "unsupported image format",
        "permission denied writing file",
        "CRC mismatch on packed image",
    ],
)
def test_non_retryable_errors(message: str) -> None:
    assert not is_retryable_connect_error(TransferError(message))
