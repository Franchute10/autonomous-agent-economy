"""Tenant-scoped business profile operations over Supabase PostgREST."""

import json
import re
from collections.abc import Awaitable, Callable
from urllib.parse import quote

from auth import URL_PATTERN, bearer_token, verify_identity

UUID_PATTERN = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)
MAX_BODY_BYTES = 8192
PROFILE_LIMITS = {
    "business_name": 120,
    "industry": 100,
    "website": 300,
    "description": 2000,
    "products_services": 2000,
    "target_customer": 1000,
}
RequestDatabase = Callable[..., Awaitable[tuple[int, object]]]


def _error(status: int, code: str) -> tuple[int, dict[str, object]]:
    return status, {"error": code}


def _profile_payload(raw_body: str | None) -> dict[str, object] | None:
    if not isinstance(raw_body, str) or len(raw_body.encode("utf-8")) > MAX_BODY_BYTES:
        return None
    try:
        value = json.loads(raw_body)
    except (json.JSONDecodeError, UnicodeError):
        return None
    if not isinstance(value, dict) or set(value) != set(PROFILE_LIMITS):
        return None
    result: dict[str, object] = {}
    for key, limit in PROFILE_LIMITS.items():
        item = value.get(key)
        if item is not None and not isinstance(item, str):
            return None
        if isinstance(item, str):
            item = item.strip()
            if len(item) > limit or any(
                ord(char) < 32 and char not in "\n\t" for char in item
            ):
                return None
            if item == "":
                item = None
        result[key] = item
    website = result["website"]
    if website is not None and (
        not isinstance(website, str)
        or not website.startswith("https://")
        or len(website) > PROFILE_LIMITS["website"]
    ):
        return None
    return result


def _sanitize_profile(data: object, organization_id: str) -> dict[str, object] | None:
    if not isinstance(data, dict) or data.get("organization_id") != organization_id:
        return None
    sanitized: dict[str, object] = {"organization_id": organization_id}
    for key, limit in PROFILE_LIMITS.items():
        value = data.get(key)
        if value is not None and (
            not isinstance(value, str)
            or len(value) > limit
            or any(ord(char) < 32 and char not in "\n\t" for char in value)
        ):
            return None
        sanitized[key] = value
    website = sanitized["website"]
    if website is not None and (
        not isinstance(website, str) or not website.startswith("https://")
    ):
        return None
    updated_at = data.get("updated_at")
    if not isinstance(updated_at, str):
        return None
    sanitized["updated_at"] = updated_at
    return sanitized


async def organization_profile(
    method: str,
    organization_id: str,
    raw_body: str | None,
    authorization: str | None,
    supabase_url: str | None,
    publishable_key: str | None,
    request_user: Callable[..., Awaitable[tuple[int, object]]],
    request_database: RequestDatabase,
) -> tuple[int, dict[str, object]]:
    """Read or upsert one profile; Postgres RLS is the tenant authorization boundary."""
    if method not in {"GET", "PUT"}:
        return 405, {
            "error": "method_not_allowed",
            "allowed_methods": ["GET", "PUT"],
        }
    if UUID_PATTERN.fullmatch(organization_id) is None:
        return _error(404, "not_found")
    token = bearer_token(authorization)
    if token is None:
        return _error(401, "authentication_required")
    status, identity = await verify_identity(
        authorization, supabase_url, publishable_key, request_user
    )
    if status != 200:
        return status, identity
    if (
        not isinstance(identity, dict)
        or identity.get("authenticated") is not True
        or not isinstance(identity.get("user_id"), str)
        or UUID_PATTERN.fullmatch(identity["user_id"]) is None
        or not isinstance(supabase_url, str)
        or URL_PATTERN.fullmatch(supabase_url) is None
        or not isinstance(publishable_key, str)
    ):
        return _error(503, "service_unavailable")

    headers: dict[str, str] = {}
    if method == "GET":
        fields = ",".join(("organization_id", *PROFILE_LIMITS.keys(), "updated_at"))
        endpoint = (
            supabase_url
            + "/rest/v1/organization_profiles?select="
            + quote(fields, safe="")
            + "&organization_id=eq."
            + organization_id
        )
        payload = None
    else:
        payload = _profile_payload(raw_body)
        if payload is None:
            return _error(400, "invalid_profile")
        payload["organization_id"] = organization_id
        endpoint = (
            supabase_url + "/rest/v1/organization_profiles?on_conflict=organization_id"
        )
        headers["Prefer"] = "resolution=merge-duplicates,return=representation"

    try:
        database_method = "POST" if method == "PUT" else method
        db_status, data = await request_database(
            endpoint, database_method, publishable_key, token, payload, headers
        )
    except Exception:
        return _error(503, "database_unavailable")
    if db_status < 200 or db_status >= 300:
        # RLS deliberately makes a cross-tenant write indistinguishable from no access.
        if db_status in {401, 403}:
            return _error(403, "organization_access_denied")
        return _error(503, "database_unavailable")
    if method == "GET":
        if not isinstance(data, list) or len(data) > 1:
            return _error(503, "database_unavailable")
        if not data:
            return 200, {"profile": None}
        profile = _sanitize_profile(data[0], organization_id)
        if profile is None:
            return _error(503, "database_unavailable")
        return 200, {"profile": profile}
    if isinstance(data, list) and len(data) == 1:
        data = data[0]
    profile = _sanitize_profile(data, organization_id)
    if profile is None:
        return _error(503, "database_unavailable")
    return 200, {"profile": profile}
