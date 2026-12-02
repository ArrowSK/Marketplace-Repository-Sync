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


LIST_FIELDS = ("sources", "catalogues", "exclude")


def display_list(value):
    return ", ".join(part.strip() for part in value.splitlines() if part.strip())


def hours_selector():
    return selector.NumberSelector(selector.NumberSelectorConfig(
        min=1, max=168, step=1, mode=selector.NumberSelectorMode.BOX,
        unit_of_measurement="h"))


def schema(data, section="all"):
    values = DEFAULTS | dict(data)
    # Native compact controls adapt to the HA frontend's dialog dimensions.
    # Preserve the on-disk newline-delimited format and never echo a token.
    fields = {}
    if section in ("basic", "all"):
        fields.update({
            vol.Optional("sources", default=display_list(values["sources"])): selector.TextSelector(),
            vol.Optional("catalogues", default=display_list(values["catalogues"])): selector.TextSelector(),
            vol.Required("interval_hours", default=values["interval_hours"]): hours_selector(),
            vol.Required("include_forks", default=values["include_forks"]): selector.BooleanSelector(),
        })
    if section in ("advanced", "all"):
        fields.update({
            vol.Optional("topic", default=values["topic"]): selector.TextSelector(),
            vol.Optional("exclude", default=display_list(values["exclude"])): selector.TextSelector(),
            vol.Optional("github_token", default=""): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)),
            vol.Optional("clear_token", default=False): selector.BooleanSelector(),
        })
    return vol.Schema(fields)


def normalized(user_input, previous):
    values = DEFAULTS | dict(previous) | dict(user_input)
    for key in LIST_FIELDS:
        if key in user_input:
            if not isinstance(values[key], str):
                raise ValueError("Invalid list field")
            values[key] = "\n".join(part.strip() for part in values[key].replace(",", "\n").splitlines() if part.strip())
    hours = values["interval_hours"]
    if type(hours) not in (int, float) or not 1 <= hours <= 168 or int(hours) != hours:
        raise ValueError("Invalid interval")
    values["interval_hours"] = int(hours)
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
        return self.async_show_form(step_id="user", data_schema=schema(user_input or {}, "basic"),
                                    errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return OptionsFlow()


class OptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        return self.async_show_menu(step_id="init", menu_options=[
            "subscriptions", "advanced", "repository_results", "authorize_and_sync", "authorize", "sync", "revoke"])

    async def async_step_subscriptions(self, user_input=None):
        return await self._edit_settings("subscriptions", "basic", user_input)

    async def async_step_advanced(self, user_input=None):
        return await self._edit_settings("advanced", "advanced", user_input)

    async def _edit_settings(self, step, section, user_input):
        previous = dict(self.config_entry.data) | dict(self.config_entry.options)
        errors = {}
        if user_input is not None:
            try:
                return self.async_create_entry(title="", data=normalized(user_input, previous))
            except ValueError:
                errors["base"] = "invalid_settings"
        return self.async_show_form(step_id=step, data_schema=schema(user_input or previous, section),
                                    errors=errors)


    async def async_step_repository_results(self, user_input=None):
        user_id=await options_admin(self.hass,current_request.get(),self.flow_id)
        if user_id is None:
            return self.async_abort(reason="admin_required")
        entry=self.config_entry
        if entry not in self.hass.config_entries.async_loaded_entries(DOMAIN):
            return self.async_abort(reason="not_ready")
        runtime=entry.runtime_data
        try:
            rows,fresh=await runtime.repository_results(user_id)
        except Blocked as exc:
            return self.async_abort(reason="action_failed",description_placeholders={"reason":str(exc)})
        if not rows:
            return self.async_abort(reason="no_results")
        pages=max(1,(len(rows)+7)//8)
        page=min(pages,max(1,int((user_input or {}).get("page",1))))
        from .review import render_rows
        details={"repositories":render_rows(rows[(page-1)*8:page*8]),"page":str(page),
                 "pages":str(pages),"freshness":"current" if fresh else "stale"}
        # An informational page has no persisted settings or write actions.
        return self.async_show_form(step_id="repository_results",description_placeholders=details,
            data_schema=vol.Schema({vol.Required("page",default=page):
                selector.NumberSelector(selector.NumberSelectorConfig(min=1,max=pages,step=1,
                    mode=selector.NumberSelectorMode.BOX))}))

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
            if result.state == "rate_limited":
                return "rate_limited", {"retry":retry_label(runtime)}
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
        if str(exc) == "github_rate_limit":
            return "rate_limited", {"retry":retry_label(runtime)}
        return "action_failed", {"reason": str(exc)}
    except Exception:
        return "action_failed", {"reason": "action_failed"}

def retry_label(runtime):
    from datetime import datetime, timezone
    cache=getattr(runtime,"request_cache",None)
    return datetime.fromtimestamp(cache.retry_at,timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if cache and cache.retry_at else "GitHub reset"
