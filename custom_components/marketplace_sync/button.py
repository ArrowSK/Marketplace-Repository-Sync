"""A manual preview is safe for any user permitted to press the entity."""
import time

from homeassistant.components.button import ButtonEntity

from .entity import SyncEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ScanButton(entry, "scan")])


class ScanButton(SyncEntity, ButtonEntity):
    _last_press = float("-inf")

    async def async_press(self):
        now = time.monotonic()
        if self.runtime.lock.locked() or now - self._last_press < 60:
            return
        self._last_press = now
        await self.runtime.run(write=False)
