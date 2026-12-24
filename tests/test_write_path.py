"""Tests for writing values: register encoding and write errors reaching the caller."""

import asyncio
from typing import Any, cast
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.solakon_one.const import REGISTERS
from custom_components.solakon_one.modbus import SolakonModbusHub
from custom_components.solakon_one.number import (
    NUMBER_ENTITY_DESCRIPTIONS,
    SolakonNumber,
)
from custom_components.solakon_one.switch import (
    BACKUP_OUTLET_DESCRIPTION,
    BackupOutletSwitch,
)


class _FakeClient:
    """Modbus client that stores written registers and answers reads from them."""

    def __init__(self, error: bool = False) -> None:
        self.connected = True
        self.error = error
        # Whether connect() succeeds, and how often it was called
        self.reachable = False
        self.connects = 0
        self.registers: dict[int, int] = {}

    async def connect(self):
        self.connects += 1
        # Let other tasks run, like a real connection attempt
        await asyncio.sleep(0)
        self.connected = self.reachable
        return self.connected

    def _result(self):
        return SimpleNamespace(isError=lambda: self.error)

    async def write_register(self, address, value, device_id):
        self.registers[address] = value
        return self._result()

    async def write_registers(self, address, values, device_id):
        for offset, value in enumerate(values):
            self.registers[address + offset] = value
        return self._result()

    async def read_holding_registers(self, address, count, device_id):
        return SimpleNamespace(
            isError=lambda: False,
            registers=[self.registers.get(address + i, 0) for i in range(count)],
        )


def make_hub(client: _FakeClient | None = None) -> SolakonModbusHub:
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", 502, 1, 30)
    hub._client = cast(Any, client or _FakeClient())
    return hub


async def read_back(hub: SolakonModbusHub, key: str):
    config = REGISTERS[key]
    result = await cast(Any, hub._client).read_holding_registers(
        config["address"], config.get("count", 1), 1
    )
    return hub._process_register_value(result.registers, config)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("minimum_soc", 15),
        ("battery_max_charge_current", 12.5),
        ("remote_active_power", -500),
        ("remote_active_power", 800),
        ("remote_timeout_set", 3600),
        ("eps_output", 2),
    ],
)
async def test_written_value_reads_back_unchanged(key: str, value: float) -> None:
    hub = make_hub()

    await hub.async_write_value(key, value)

    assert await read_back(hub, key) == value


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("minimum_soc", -1),
        ("minimum_soc", 0x10000),
        ("remote_active_power", 0x80000000),
    ],
)
async def test_value_outside_the_register_is_rejected(key: str, value: float) -> None:
    hub = make_hub()

    with pytest.raises(ServiceValidationError) as err:
        await hub.async_write_value(key, value)

    assert err.value.translation_key == "value_out_of_range"
    assert cast(Any, hub._client).registers == {}


async def test_error_response_raises() -> None:
    hub = make_hub(_FakeClient(error=True))

    with pytest.raises(HomeAssistantError) as err:
        await hub.async_write_value("minimum_soc", 20)

    assert err.value.translation_key == "write_failed"


async def test_write_without_connection_raises() -> None:
    client = _FakeClient()
    client.connected = False
    hub = make_hub(client)

    with pytest.raises(HomeAssistantError) as err:
        await hub.async_write_value("minimum_soc", 20)

    assert err.value.translation_key == "not_connected"
    assert client.registers == {}


async def test_write_reconnects_a_lost_connection() -> None:
    client = _FakeClient()
    client.connected = False
    client.reachable = True
    hub = make_hub(client)

    await hub.async_write_value("minimum_soc", 20)

    assert client.registers == {REGISTERS["minimum_soc"]["address"]: 20}


async def test_poll_and_write_share_one_new_connection() -> None:
    client = _FakeClient()
    client.connected = False
    client.reachable = True
    hub = make_hub(client)

    await asyncio.gather(
        hub.async_read_registers(), hub.async_write_value("minimum_soc", 20)
    )

    assert client.connects == 1


async def test_only_the_hub_reconnects() -> None:
    """The Modbus client must not open a second connection in the background."""
    connections: list[asyncio.StreamWriter] = []

    async def accept(_: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        connections.append(writer)

    server = await asyncio.start_server(accept, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    hub = SolakonModbusHub(cast(Any, None), "127.0.0.1", port, 1, 30)
    try:
        assert await hub._async_connect()
        await asyncio.sleep(0.05)
        connections[0].close()
        # Longer than the default reconnect delay of the client (0.1 s)
        await asyncio.sleep(0.3)
        assert not hub.connected
        assert len(connections) == 1

        assert await hub._async_connect()
        await asyncio.sleep(0.3)
        assert len(connections) == 2
    finally:
        await hub.async_close()
        for writer in connections:
            writer.close()
        server.close()


@pytest.fixture
async def entry() -> MagicMock:
    """Config entry whose hub writes to a fake client that rejects every write."""
    entry = MagicMock()
    entry.entry_id = "entry"
    entry.runtime_data.hub = make_hub(_FakeClient(error=True))
    coordinator = entry.runtime_data.coordinator
    coordinator.data = {}
    coordinator.last_update_success = True
    coordinator.async_request_refresh = AsyncMock()
    return entry


@pytest.fixture(autouse=True)
def no_state_write():
    with patch("homeassistant.helpers.entity.Entity.async_write_ha_state"):
        yield


def _number(key: str):
    return next(d for d in NUMBER_ENTITY_DESCRIPTIONS if d.key == key)


async def test_number_write_failure_reaches_the_caller(entry) -> None:
    number = SolakonNumber(entry, {}, _number("minimum_soc"))

    with pytest.raises(HomeAssistantError):
        await number.async_set_native_value(20)

    assert number.native_value is None
    entry.runtime_data.coordinator.async_request_refresh.assert_not_awaited()


async def test_switch_write_failure_reaches_the_caller(entry) -> None:
    switch = BackupOutletSwitch(entry, {}, BACKUP_OUTLET_DESCRIPTION)

    with pytest.raises(HomeAssistantError):
        await switch.async_turn_on()

    assert switch.is_on is None
    entry.runtime_data.coordinator.async_request_refresh.assert_not_awaited()


@pytest.mark.parametrize("language", ["en", "de"])
def test_write_errors_are_translated(language: str) -> None:
    path = (
        Path(__file__).parents[1]
        / "custom_components/solakon_one/translations"
        / f"{language}.json"
    )
    exceptions = json.loads(path.read_text(encoding="utf-8"))["exceptions"]

    for key in ("write_failed", "not_connected", "value_out_of_range"):
        assert exceptions[key]["message"]
