"""A manual preview is safe for any user permitted to press the entity."""
from homeassistant.components.button import ButtonEntity

from .entity import SyncEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([ScanButton(entry, "scan")])


class ScanButton(SyncEntity, ButtonEntity):
    async def async_press(self):
        await self.runtime.run(write=False)
