"""Native configuration wizard. Authorization is a separate admin action."""
from uuid import uuid4

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.components.http import KEY_AUTHENTICATED, KEY_HASS_USER, current_request

from .registration import Blocked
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
        return self.async_show_menu(step_id="init", menu_options=[
            "subscriptions", "authorize_and_sync", "authorize", "sync", "revoke"])

    async def async_step_subscriptions(self, user_input=None):
        previous = dict(self.config_entry.data) | dict(self.config_entry.options)
        errors = {}
        if user_input is not None:
            try:
                return self.async_create_entry(title="", data=normalized(user_input, previous))
            except ValueError:
                errors["base"] = "invalid_settings"
        return self.async_show_form(step_id="subscriptions", data_schema=schema(user_input or previous),
                                    errors=errors)


    async def _confirmed_action(self, action, user_input):
        if user_input is None or user_input.get("confirm") is not True:
            return self.async_show_form(step_id=action, data_schema=vol.Schema({
                vol.Required("confirm", default=False): bool}),
                errors={"base": "confirmation_required"} if user_input is not None else {})
        # Never trust a user ID supplied by the form or flow context. HA's
        # authenticated HTTP request carries the actual submitting principal.
        request = current_request.get()
        user_id = await options_admin(self.hass, request, self.flow_id)
        if user_id is None:
            return self.async_abort(reason="admin_required")
        entry = self.config_entry
        if entry not in self.hass.config_entries.async_loaded_entries(DOMAIN):
            return self.async_abort(reason="not_ready")
        runtime = entry.runtime_data
        if runtime.closed or (runtime.lock.locked() and action != "revoke"):
            return self.async_abort(reason="busy")
        if getattr(self, "_action_task", None) is not None:
            return self.async_abort(reason="busy")
        self._action_task = self.hass.async_create_task(
            run_ui_action(runtime, action, user_id), "marketplace_sync_config_action")
        return await self.async_step_action_progress()

    async def async_step_authorize_and_sync(self, user_input=None):
        return await self._confirmed_action("authorize_and_sync", user_input)

    async def async_step_authorize(self, user_input=None):
        return await self._confirmed_action("authorize", user_input)

    async def async_step_sync(self, user_input=None):
        return await self._confirmed_action("sync", user_input)

    async def async_step_revoke(self, user_input=None):
        return await self._confirmed_action("revoke", user_input)

    async def async_step_action_progress(self, user_input=None):
        task = getattr(self, "_action_task", None)
        if task is None:
            return self.async_abort(reason="not_ready")
        if not task.done():
            return self.async_show_progress(step_id="action_progress",
                progress_action="running", progress_task=task)
        return self.async_show_progress_done(next_step_id="action_result")

    async def async_step_action_result(self, user_input=None):
        task = getattr(self, "_action_task", None)
        if task is None or task.cancelled() or not task.done():
            return self.async_abort(reason="not_ready")
        reason, details = task.result()
        # Abort is an informational terminal flow result; returning CREATE_ENTRY
        # here would alter options and revoke the authorization just established.
        return self.async_abort(reason=reason, description_placeholders=details)


async def options_admin(hass, request, flow_id):
    """Authenticate the actual options-flow submission, fail closed otherwise."""
    if (request is None or request.get(KEY_AUTHENTICATED) is not True
            or request.method != "POST"
            or request.path != "/api/config/config_entries/options/flow/" + flow_id):
        return None
    user = request.get(KEY_HASS_USER)
    if user is None or not user.is_admin or not user.is_active or user.system_generated:
        return None
    from .ha_backend import admin
    return user.id if await admin(hass, user.id) else None


async def run_ui_action(runtime, action, user_id):
    """Invoke the same guarded runtime as Developer Tools actions."""
    try:
        if action in ("authorize", "authorize_and_sync"):
            await runtime.authorize(user_id)
        if action in ("sync", "authorize_and_sync"):
            result = await runtime.run(write=True, user_id=user_id)
            if result.state not in ("complete", "review_required"):
                raise Blocked(result.error or result.state)
            return "sync_result", {"registered": str(result.registered),
                "existing": str(result.existing), "review": str(result.review),
                "deferred": str(result.deferred)}
        if action == "revoke":
            await runtime.revoke(user_id)
            return "revoked", {}
        if action == "authorize":
            return "authorized", {}
        raise Blocked("unknown_action")
    except Blocked as exc:
        return "action_failed", {"reason": str(exc)}
    except Exception:
        return "action_failed", {"reason": "action_failed"}
