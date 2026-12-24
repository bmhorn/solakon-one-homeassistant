"""Tests for the state of the entities right after the setup."""

from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.solakon_one import (
    async_setup_entry,
    binary_sensor,
    number,
    select,
    sensor,
    switch,
)

DATA = {
    "battery_soc": 22,
    "grid_status": False,
    "minimum_soc": 10,
    "remote_control": 1,
    "eps_output": 2,
}


def _entry() -> MagicMock:
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.data = {}
    entry.runtime_data.hub.device_info = {}
    entry.runtime_data.coordinator.data = DATA
    entry.runtime_data.coordinator.last_update_success = True
    return entry


@pytest.mark.parametrize(
    ("platform", "key", "attribute", "value"),
    [
        (sensor, "battery_soc", "native_value", 22),
        (binary_sensor, "grid_status", "is_on", True),
        (number, "minimum_soc", "native_value", 10),
        (select, "remote_control_mode", "current_option", "1"),
        (switch, "backup_outlet", "is_on", True),
    ],
)
async def test_entities_start_with_the_polled_values(
    platform: Any, key: str, attribute: str, value: Any
) -> None:
    """The setup has polled the device, so they must not start as unavailable."""
    add = MagicMock()
    await platform.async_setup_entry(cast(Any, None), _entry(), add)

    # No update_before_add: it only polls again and leaves the entities empty
    add.assert_called_once()
    assert len(add.call_args.args) == 1
    assert not add.call_args.kwargs

    entity = next(e for e in add.call_args.args[0] if e.entity_description.key == key)
    await entity.async_added_to_hass()

    assert entity.available
    assert getattr(entity, attribute) == value


@pytest.mark.parametrize(
    ("enabled", "off_pending", "refreshes"),
    [(False, False, 0), (True, False, 1), (False, True, 1)],
)
async def test_restored_control_acts_right_after_the_setup(
    enabled: bool, off_pending: bool, refreshes: int
) -> None:
    hass = MagicMock()
    hass.config_entries.async_forward_entry_setups = AsyncMock()
    hub = MagicMock(async_setup=AsyncMock())
    hub.async_test_connection = AsyncMock(return_value=True)
    coordinator = MagicMock(async_refresh=AsyncMock())
    coordinator.async_request_refresh = AsyncMock()
    control = MagicMock(enabled=enabled, off_pending=off_pending)
    module = "custom_components.solakon_one"
    with (
        patch(f"{module}.get_modbus_hub", return_value=hub),
        patch(f"{module}.polled_keys", return_value=set()),
        patch(f"{module}.SolakonDataCoordinator", return_value=coordinator),
        patch(f"{module}.HomeAssistantControl", return_value=control),
        patch(f"{module}.async_remove_retired_entities"),
        patch(f"{module}.async_remove_leftover_devices"),
    ):
        assert await async_setup_entry(hass, MagicMock(data={}, options={}))

    assert coordinator.async_request_refresh.await_count == refreshes
