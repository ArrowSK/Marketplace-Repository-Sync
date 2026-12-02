"""Read-only diagnostic sensors."""
from homeassistant.components.sensor import SensorEntity, SensorDeviceClass
from homeassistant.const import EntityCategory

from .entity import SyncEntity

KEYS = ("state", "discovered", "eligible", "registered", "existing", "review",
        "skipped", "deferred", "last_scan", "backend", "authorization",
        "cache_state", "cache_entries", "cache_bytes")


ENUM_STATES = {
    "state": ("idle", "scanning", "reconciling", "preview", "complete", "review_required",
              "rate_limited", "blocked", "error", "cached", "cached_stale", "cache_invalid"),
    "backend": ("none", "marketplace", "hacs"),
    "authorization": ("authorized", "preview_only"),
    "cache_state": ("empty", "current", "stale", "invalid"),
}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([SyncSensor(entry, key) for key in KEYS])


class SyncSensor(SyncEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, entry, key):
        super().__init__(entry, key)
        self.key = key
        if key in ENUM_STATES:
            self._attr_device_class = SensorDeviceClass.ENUM
            self._attr_options = list(ENUM_STATES[key])
        if key == "cache_bytes":
            self._attr_native_unit_of_measurement = "B"
        if key == "last_scan":
            self._attr_device_class = SensorDeviceClass.TIMESTAMP

    @property
    def native_value(self):
        if self.key == "authorization":
            return "authorized" if self.runtime.armed else "preview_only"
        return getattr(self.runtime.status, self.key)

    @property
    def extra_state_attributes(self):
        return ({"error": self.runtime.status.error,
                 "review_reasons": dict(self.runtime.status.review_reasons)}
                if self.key == "state" else None)
