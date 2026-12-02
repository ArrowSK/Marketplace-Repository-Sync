"""Diagnostics deliberately omit repository names, user IDs and credentials."""
from dataclasses import asdict


async def async_get_config_entry_diagnostics(hass, entry):
    runtime = entry.runtime_data
    data = asdict(runtime.status)
    if data["last_scan"]:
        data["last_scan"] = data["last_scan"].isoformat()
    return {"subscription_count": len(runtime.settings.subscriptions),
            "catalogue_count": len(runtime.settings.catalogues),
            "interval_hours": runtime.settings.interval_hours,
            "authorized": runtime.armed, "status": data}
