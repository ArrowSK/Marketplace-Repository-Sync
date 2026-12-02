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


def schema(data, section="all", *, navigation=False):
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
    if navigation:
        fields[vol.Optional("back_to_menu", default=False)] = selector.BooleanSelector()
    return vol.Schema(fields)


def normalized(user_input, previous):
    values = DEFAULTS | dict(previous) | dict(user_input)
    values.pop("back_to_menu", None)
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
        self._pending_action = None
        self._selected = None
        self._review_page = 1
        self._review_choices = ()
        self._detail_index = None
        self._last_result = None
        return self.async_show_menu(step_id="init", menu_options=[
            "subscriptions", "advanced", "repository_results", "authorize_and_sync",
            "authorize", "sync", "revoke"])

    async def async_step_back(self, user_input=None):
        return await self.async_step_init()

    async def async_step_subscriptions(self, user_input=None):
        return await self._edit_settings("subscriptions", "basic", user_input)

    async def async_step_advanced(self, user_input=None):
        return await self._edit_settings("advanced", "advanced", user_input)

    async def _edit_settings(self, step, section, user_input):
        if user_input is not None and user_input.get("back_to_menu") is True:
            return await self.async_step_back()
        previous = dict(self.config_entry.data) | dict(self.config_entry.options)
        errors = {}
        if user_input is not None:
            try:
                return self.async_create_entry(title="", data=normalized(user_input, previous))
            except ValueError:
                errors["base"] = "invalid_settings"
        return self.async_show_form(step_id=step,
            data_schema=schema(user_input or previous, section, navigation=True), errors=errors)

    def _result_menu(self, reason, details=None):
        self._last_result = (reason, dict(details or {}))
        return self.async_show_menu(step_id="result_" + reason,
            menu_options=["back", "repository_results"],
            description_placeholders=details or {})

    async def _redisplay_result(self, reason):
        saved = getattr(self, "_last_result", None)
        if saved is None or saved[0] != reason:
            return await self.async_step_init()
        return self._result_menu(reason, saved[1])

    async def async_step_result_not_ready(self, user_input=None):
        return await self._redisplay_result("not_ready")

    async def async_step_result_busy(self, user_input=None):
        return await self._redisplay_result("busy")

    async def async_step_result_authorized(self, user_input=None):
        return await self._redisplay_result("authorized")

    async def async_step_result_revoked(self, user_input=None):
        return await self._redisplay_result("revoked")

    async def async_step_result_sync_result(self, user_input=None):
        return await self._redisplay_result("sync_result")

    async def async_step_result_action_failed(self, user_input=None):
        return await self._redisplay_result("action_failed")

    async def async_step_result_no_results(self, user_input=None):
        return await self._redisplay_result("no_results")

    async def async_step_result_rate_limited(self, user_input=None):
        return await self._redisplay_result("rate_limited")

    async def async_step_result_selected_result(self, user_input=None):
        return await self._redisplay_result("selected_result")

    async def async_step_repository_results(self, user_input=None):
        self._review_page = 1
        return await self._show_repository_results()

    async def async_step_review_list(self, user_input=None):
        self._selected = None
        self._pending_action = None
        return await self._show_repository_results()

    async def async_step_previous_page(self, user_input=None):
        self._review_page = max(1, getattr(self, "_review_page", 1) - 1)
        return await self._show_repository_results()

    async def async_step_next_page(self, user_input=None):
        self._review_page = getattr(self, "_review_page", 1) + 1
        return await self._show_repository_results()

    async def _show_repository_results(self):
        user_id = await options_admin(self.hass, current_request.get(), self.flow_id)
        if user_id is None:
            return self.async_abort(reason="admin_required")
        entry = self.config_entry
        if entry not in self.hass.config_entries.async_loaded_entries(DOMAIN):
            return self._result_menu("not_ready")
        try:
            rows, fresh = await entry.runtime_data.repository_results(user_id, include_targets=True)
        except Blocked as exc:
            return self._result_menu("action_failed", {"reason": str(exc)})
        if not rows:
            return self._result_menu("no_results")
        pages = max(1, (len(rows) + 7) // 8)
        page = min(pages, max(1, getattr(self, "_review_page", 1)))
        self._review_page = page
        self._review_choices = tuple(rows[(page-1)*8:page*8])
        details = {"page": str(page), "pages": str(pages),
                   "freshness": "current" if fresh else "stale"}
        choices = []
        for i, row in enumerate(self._review_choices):
            choices.append("repository_" + str(i))
            details["repo" + str(i)] = row["repository"]
            details["status" + str(i)] = row["status"]
        if page > 1:
            choices.append("previous_page")
        if page < pages:
            choices.append("next_page")
        choices.append("back")
        return self.async_show_menu(step_id="repository_results", menu_options=choices,
                                    description_placeholders=details)

    async def _select_repository(self, index):
        user_id = await options_admin(self.hass, current_request.get(), self.flow_id)
        if user_id is None:
            return self.async_abort(reason="admin_required")
        choices = getattr(self, "_review_choices", ())
        if not 0 <= index < len(choices):
            return self._result_menu("not_ready")
        entry = self.config_entry
        if entry not in self.hass.config_entries.async_loaded_entries(DOMAIN):
            return self._result_menu("not_ready")
        row = choices[index]
        # Pin the actual selected immutable ID from the same cached snapshot;
        # never let a newly reused name inherit the selection.
        try:
            target = await entry.runtime_data.repository_target(user_id, row["repository"])
        except Blocked as exc:
            return self._result_menu("action_failed", {"reason": str(exc)})
        if row.get("repository_id") is not None and (target is None or target[0] != row["repository_id"]):
            return self._result_menu("action_failed", {"reason": "repository_selection_changed"})
        self._selected = target if row.get("repository_id") is not None else None
        self._detail_index = index
        from .review import render_rows
        options = ["review_list", "back"]
        if self._selected is not None and row["status"] in ("review", "deferred", "ready"):
            options.insert(0, "retry_selected")
        return self.async_show_menu(step_id="repository_detail",
            menu_options=options, description_placeholders={"repository": render_rows((row,))})

    async def async_step_repository_detail(self, user_input=None):
        # Every menu returned to HA must have an actual matching step handler.
        index = getattr(self, "_detail_index", None)
        if index is None:
            return await self.async_step_review_list()
        return await self._select_repository(index)

    async def async_step_repository_0(self, user_input=None):
        return await self._select_repository(0)

    async def async_step_repository_1(self, user_input=None):
        return await self._select_repository(1)

    async def async_step_repository_2(self, user_input=None):
        return await self._select_repository(2)

    async def async_step_repository_3(self, user_input=None):
        return await self._select_repository(3)

    async def async_step_repository_4(self, user_input=None):
        return await self._select_repository(4)

    async def async_step_repository_5(self, user_input=None):
        return await self._select_repository(5)

    async def async_step_repository_6(self, user_input=None):
        return await self._select_repository(6)

    async def async_step_repository_7(self, user_input=None):
        return await self._select_repository(7)

    async def async_step_retry_selected(self, user_input=None):
        if getattr(self, "_selected", None) is None:
            return self._result_menu("not_ready")
        return self._confirm_menu("retry_selected")

    def _confirm_menu(self, action):
        self._pending_action = action
        return self.async_show_menu(step_id=action, menu_options=["execute", "back"])

    async def async_step_authorize_and_sync(self, user_input=None):
        return self._confirm_menu("authorize_and_sync")

    async def async_step_authorize(self, user_input=None):
        return self._confirm_menu("authorize")

    async def async_step_sync(self, user_input=None):
        return self._confirm_menu("sync")

    async def async_step_revoke(self, user_input=None):
        return self._confirm_menu("revoke")

    async def async_step_execute(self, user_input=None):
        action, self._pending_action = getattr(self, "_pending_action", None), None
        if action not in ("authorize", "authorize_and_sync", "sync", "revoke", "retry_selected"):
            return self._result_menu("not_ready")
        user_id = await options_admin(self.hass, current_request.get(), self.flow_id)
        if user_id is None:
            return self.async_abort(reason="admin_required")
        entry = self.config_entry
        if entry not in self.hass.config_entries.async_loaded_entries(DOMAIN):
            return self._result_menu("not_ready")
        runtime = entry.runtime_data
        if runtime.closed or (runtime.lock.locked() and action != "revoke"):
            return self._result_menu("busy")
        if getattr(self, "_action_task", None) is not None:
            return self._result_menu("busy")
        target = getattr(self, "_selected", None) if action == "retry_selected" else None
        if action == "retry_selected" and target is None:
            return self._result_menu("not_ready")
        self._action_task = self.hass.async_create_task(
            run_ui_action(runtime, action, user_id, target=target), "marketplace_sync_config_action")
        return await self.async_step_action_progress()

    async def async_step_action_progress(self, user_input=None):
        task = getattr(self, "_action_task", None)
        if task is None:
            return self._result_menu("not_ready")
        if not task.done():
            return self.async_show_progress(step_id="action_progress",
                progress_action="running", progress_task=task)
        return self.async_show_progress_done(next_step_id="action_result")

    async def async_step_action_result(self, user_input=None):
        task = getattr(self, "_action_task", None)
        if task is None or not task.done():
            return self._result_menu("not_ready")
        self._action_task = None
        if task.cancelled():
            return self._result_menu("not_ready")
        reason, details = task.result()
        return self._result_menu(reason, details)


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


async def run_ui_action(runtime, action, user_id, *, target=None):
    """Invoke the same guarded runtime as Developer Tools actions."""
    try:
        if action in ("authorize", "authorize_and_sync"):
            await runtime.authorize(user_id)
        if action in ("sync", "authorize_and_sync", "retry_selected"):
            if action == "retry_selected":
                if target is None:
                    raise Blocked("repository_selection_invalid")
                result = await runtime.run(write=True, user_id=user_id, target=target)
            else:
                result = await runtime.run(write=True, user_id=user_id)
            if result.state == "rate_limited":
                return "rate_limited", {"retry":retry_label(runtime)}
            if result.state not in ("complete", "review_required"):
                raise Blocked(result.error or result.state)
            if action == "retry_selected":
                rows, _ = await runtime.repository_results(user_id)
                from .review import render_rows
                selected = [r for r in rows if r["repository"].casefold() == target[1].casefold()]
                if not selected:
                    raise Blocked("repository_no_longer_in_subscription")
                return "selected_result", {"repository": render_rows(selected[:1])}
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
