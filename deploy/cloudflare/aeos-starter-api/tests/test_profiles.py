import asyncio
import json

from profiles import organization_profile

USER_ID = "01aa0000-0000-4000-8000-000000000001"
ORGANIZATION_ID = "01bb0000-0000-4000-8000-000000000002"
URL = "https://testproject.supabase.co"
KEY = "sb_publishable_test"
TOKEN = "a.b.c"
PROFILE = {
    "business_name": "Acme Demo",
    "industry": "Servicios",
    "website": "https://example.test",
    "description": "Empresa ficticia para probar AEOS.",
    "products_services": "Mantenimiento preventivo",
    "target_customer": "Pequeñas empresas",
}
ROW = {
    "organization_id": ORGANIZATION_ID,
    **PROFILE,
    "updated_at": "2026-11-28T00:00:00Z",
}


def run(method, organization_id, raw_body, database_response):
    calls = []

    async def request_user(url, key, token):
        return 200, {"id": USER_ID, "is_anonymous": False}

    async def request_database(url, method, key, token, payload, headers):
        calls.append((url, method, key, token, payload, headers))
        return database_response

    result = asyncio.run(
        organization_profile(
            method,
            organization_id,
            raw_body,
            "Bearer " + TOKEN,
            URL,
            KEY,
            request_user,
            request_database,
        )
    )
    return result, calls


def test_get_profile_scopes_request_and_returns_only_known_fields():
    result, calls = run(
        "GET",
        ORGANIZATION_ID,
        None,
        (200, [{**ROW, "private_column": "must not escape"}]),
    )

    assert result == (200, {"profile": ROW})
    assert len(calls) == 1
    url, method, key, token, payload, headers = calls[0]
    assert url.endswith("organization_id=eq." + ORGANIZATION_ID)
    assert method == "GET"
    assert key == KEY
    assert token == TOKEN
    assert payload is None
    assert headers == {}


def test_missing_profile_is_an_empty_form_not_an_error():
    result, _ = run("GET", ORGANIZATION_ID, None, (200, []))
    assert result == (200, {"profile": None})


def test_put_profile_upserts_for_the_route_organization():
    result, calls = run(
        "PUT",
        ORGANIZATION_ID,
        json.dumps(PROFILE),
        (200, [ROW]),
    )

    assert result == (200, {"profile": ROW})
    url, method, key, token, payload, headers = calls[0]
    assert url.endswith("?on_conflict=organization_id")
    assert method == "POST"
    assert key == KEY
    assert token == TOKEN
    assert payload == {**PROFILE, "organization_id": ORGANIZATION_ID}
    assert headers == {"Prefer": "resolution=merge-duplicates,return=representation"}


def test_invalid_profile_is_rejected_before_database_call():
    for body in (
        "not-json",
        json.dumps({**PROFILE, "organization_id": "forged"}),
        json.dumps({**PROFILE, "website": "http://example.test"}),
        json.dumps({**PROFILE, "description": "x" * 2001}),
        json.dumps({**PROFILE, "industry": 42}),
    ):
        result, calls = run("PUT", ORGANIZATION_ID, body, (200, [ROW]))
        assert result == (400, {"error": "invalid_profile"})
        assert calls == []


def test_invalid_organization_and_missing_identity_fail_closed():
    result, calls = run("GET", "not-a-uuid", None, (200, []))
    assert result == (404, {"error": "not_found"})
    assert calls == []

    async def request_user(*args):
        return 401, None

    async def request_database(*args):
        raise AssertionError("database must not be called")

    result = asyncio.run(
        organization_profile(
            "GET",
            ORGANIZATION_ID,
            None,
            None,
            URL,
            KEY,
            request_user,
            request_database,
        )
    )
    assert result == (401, {"error": "authentication_required"})


def test_database_errors_are_sanitized_and_cross_tenant_is_denied():
    unavailable, _ = run(
        "GET", ORGANIZATION_ID, None, (500, {"message": "private details"})
    )
    assert unavailable == (503, {"error": "database_unavailable"})

    denied, _ = run("PUT", ORGANIZATION_ID, json.dumps(PROFILE), (403, None))
    assert denied == (403, {"error": "organization_access_denied"})


def test_profile_response_rejects_mismatched_tenant_id():
    result, _ = run(
        "GET", ORGANIZATION_ID, None, (200, [{**ROW, "organization_id": USER_ID}])
    )
    assert result == (503, {"error": "database_unavailable"})
