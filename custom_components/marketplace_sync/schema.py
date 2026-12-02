"""Core 2026.11 uses probatio; older Home Assistant uses voluptuous."""
from homeassistant.const import __version__

if tuple(int(part) for part in __version__.split(".")[:2]) >= (2026, 11):
    import probatio as schema
else:
    import voluptuous as schema
