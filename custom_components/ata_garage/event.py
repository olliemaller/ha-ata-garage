"""Activity as events, for automations ("opened by remote", alerts)."""

from __future__ import annotations

from collections import deque

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import AtaConfigEntry, AtaCoordinator
from .entity import AtaDoorEntity

ACTIVITY = "activity"
ALERT = "alert"


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One activity event entity per door."""
    coordinator = entry.runtime_data
    async_add_entities(AtaActivityEvent(coordinator, d) for d in coordinator.data.doors)


class AtaActivityEvent(AtaDoorEntity, EventEntity):
    """Fires once per new entry in the door's activity log.

    The hub reports only its latest entry, so two actions within one poll
    can show as one event.
    """

    _attr_event_types = [ACTIVITY, ALERT]
    _attr_translation_key = "activity"

    def __init__(self, coordinator: AtaCoordinator, device_id: str) -> None:
        super().__init__(coordinator, device_id, "activity")
        activity = self.door.activity
        # Several, not just the last: an older status can still arrive late.
        self._seen = deque([activity.log_id] if activity else [], maxlen=50)

    @callback
    def _handle_coordinator_update(self) -> None:
        activity = self.door.activity
        if activity is not None and activity.log_id not in self._seen:
            self._seen.append(activity.log_id)
            self._trigger_event(
                ALERT if activity.is_alert else ACTIVITY,
                {
                    "text": activity.text,
                    "source": activity.source,
                    "log_id": activity.log_id,
                },
            )
        super()._handle_coordinator_update()
