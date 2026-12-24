"""Diagnostics support for Solakon ONE."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_HOST
from homeassistant.core import HomeAssistant

from .types import SolakonConfigEntry

# Diagnostics get attached to public issues. The unique ID contains the host.
TO_REDACT = {CONF_HOST, "serial_number", "unique_id"}


async def async_get_config_entry_diagnostics(
    _: HomeAssistant, config_entry: SolakonConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""

    coordinator = config_entry.runtime_data.coordinator

    return {
        "entry": async_redact_data(config_entry.as_dict(), TO_REDACT),
        "data": async_redact_data(coordinator.data, TO_REDACT),
    }
