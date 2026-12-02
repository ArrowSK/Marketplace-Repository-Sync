"""Safe Markdown for the native options dialog; repository names are validated."""
import re
from .registration import valid_name

REASONS = {
    "native_validation_required":"Eligible; awaiting native validation and registration.",
    "verified_uninstalled":"Registered successfully; installation is manual.",
    "registered_id":"Already in the native store.",
    "renamed_repository_id":"Already in the store under another name.",
    "missing_hacs_manifest":"Missing hacs.json; maintainer must supply compatible packaging.",
    "invalid_integration_manifest":"Integration manifest or package layout is invalid.",
    "multiple_integration_manifests":"Multiple integration manifests; category is ambiguous.",
    "ambiguous_category":"More than one supported repository category detected.",
    "unresolved_category":"No supported repository category could be established.",
    "native_category_mismatch":"Native store did not confirm the detected category.",
    "domain_conflict":"Integration domain already exists or conflicts with another repository.",
    "existing_category_or_domain_mismatch":"Existing repository has a different category or domain.",
    "subscription_identity_conflict":"Conflicting repository identity across subscriptions.",
    "catalogue_identity_conflict":"Repository name or ID conflicts with native inventory.",
    "catalogue_category_mismatch":"Catalogue category disagrees with repository content.",
    "previous_write_uncertain":"Prior registration could not be verified; inspect native store before any manual action.",
    "write_uncertain":"Native write could not be verified; automatic retry is blocked.",
    "previously_registered_now_missing":"Previously registered but now absent; no automatic re-add.",
    "native_blocked_repository":"Blocked or removed by the native store safety lists.",
    "repository_identity_changed":"Repository content or ownership changed during validation.",
    "github_rate_limit":"GitHub quota exhausted; automatically retried after reset.",
    "batch_halted":"Deferred because a global safety check stopped the batch.",
    "write_limit":"Deferred until a later synchronization.",
    "preflight_failed":"Validation could not finish; inspect diagnostics.",
}

def render_rows(rows):
    lines=[]
    for row in rows:
        name=row["repository"]
        if not valid_name(name):
            continue
        # Labels cannot inject Markdown, and link destinations are fixed GitHub.
        label=name.replace("_","\\_")
        reason=row["reason"]
        detail=REASONS.get(reason,"See diagnostic code: "+reason if re.fullmatch(r"[a-z0-9_]{1,100}",reason) else "See diagnostics.")
        lines.append(f"- [{label}](https://github.com/{name}) — **{row['status']}**: {detail}")
    return "\n".join(lines)
