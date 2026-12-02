"""Native configuration wizard. Authorization is a separate admin action."""
from uuid import uuid4

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector
from .schema import schema as vol

from .const import DEFAULTS, DOMAIN, NAME
from .settings import parse_settings


def schema(data):
    values = DEFAULTS | dict(data)
    # Do not echo a saved GitHub token back into a form.
    return vol.Schema({
        vol.Optional("sources", default=values["sources"]): selector.TextSelector(
            selector.TextSelectorConfig(multiline=True)),
        vol.Optional("catalogues", default=values["catalogues"]): selector.TextSelector(
            selector.TextSelectorConfig(multiline=True)),
        vol.Optional("topic", default=values["topic"]): str,
        vol.Optional("exclude", default=values["exclude"]): selector.TextSelector(
            selector.TextSelectorConfig(multiline=True)),
        vol.Required("include_forks", default=values["include_forks"]): bool,
        vol.Required("interval_hours", default=values["interval_hours"]): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=168)),
        vol.Optional("github_token", default=""): selector.TextSelector(
            selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
        vol.Optional("clear_token", default=False): bool,
    })


def normalized(user_input, previous):
    values = DEFAULTS | dict(user_input)
    clear = values.pop("clear_token", False)
    if not clear and not values["github_token"]:
        values["github_token"] = previous.get("github_token", "")
    if clear:
        values["github_token"] = ""
    values["revision"] = uuid4().hex
    parse_settings(values)
    return values


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        errors = {}
        if user_input is not None:
            try:
                return self.async_create_entry(title=NAME, data={}, options=normalized(user_input, {}))
            except ValueError:
                errors["base"] = "invalid_settings"
        return self.async_show_form(step_id="user", data_schema=schema(user_input or {}),
                                    errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        previous = dict(self.config_entry.data) | dict(self.config_entry.options)
        errors = {}
        if user_input is not None:
            try:
                return self.async_create_entry(title="", data=normalized(user_input, previous))
            except ValueError:
                errors["base"] = "invalid_settings"
        return self.async_show_form(step_id="init", data_schema=schema(user_input or previous),
                                    errors=errors)
