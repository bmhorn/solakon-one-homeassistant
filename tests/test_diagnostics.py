"""Tests for the diagnostics download."""

from typing import Any, cast
from unittest.mock import MagicMock

from custom_components.solakon_one.diagnostics import (
    async_get_config_entry_diagnostics,
)


def _entry(data: dict[str, Any] | None) -> MagicMock:
    entry = MagicMock()
    entry.as_dict.return_value = {
        "data": {"host": "192.0.2.10", "port": 502, "slave_id": 1},
        "options": {"scan_interval": 30},
        "title": "Solakon ONE",
        "unique_id": "192.0.2.10:502:1",
    }
    entry.runtime_data.coordinator.data = data
    return entry


async def test_host_and_serial_number_are_redacted() -> None:
    result = await async_get_config_entry_diagnostics(
        cast(Any, None), _entry({"serial_number": "SN1", "battery_soc": 22})
    )

    assert "192.0.2.10" not in str(result)
    assert "SN1" not in str(result)
    # What helps with an issue stays
    assert result["entry"]["data"]["port"] == 502
    assert result["entry"]["options"] == {"scan_interval": 30}
    assert result["data"]["battery_soc"] == 22


async def test_diagnostics_without_data() -> None:
    """The download also works when the first poll failed."""
    result = await async_get_config_entry_diagnostics(cast(Any, None), _entry(None))

    assert result["data"] is None
