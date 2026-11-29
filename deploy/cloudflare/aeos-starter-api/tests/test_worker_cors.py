import asyncio
import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace


def test_worker_applies_cors_to_get_responses_and_preflight(
    monkeypatch,
) -> None:
    class FakeResponse:
        def __init__(self, body, status=200, headers=None):
            self.body = body
            self.status = status
            self.headers = dict(headers or {})

    class FakeWorkerEntrypoint:
        pass

    async def unexpected_fetch(*args, **kwargs):
        raise AssertionError(
            "Una respuesta sin token no debe consultar servicios externos"
        )

    fake_workers = ModuleType("workers")
    fake_workers.Response = FakeResponse
    fake_workers.WorkerEntrypoint = FakeWorkerEntrypoint
    fake_workers.fetch = unexpected_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    spec = importlib.util.spec_from_file_location(
        "_aeos_worker_cors_test", Path("src/worker.py")
    )
    assert spec is not None and spec.loader is not None
    worker_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker_module)

    worker = worker_module.Default()
    worker.env = SimpleNamespace(
        SUPABASE_URL="https://testproject.supabase.co",
        SUPABASE_PUBLISHABLE_KEY="sb_publishable_test",
    )
    origin = "https://3cb7544f.aeos-starter-preview.pages.dev"

    async def request(method: str, path: str, headers: dict[str, str]):
        class FakeRequest:
            url = "https://aeos-starter-api.example" + path

            def __init__(self):
                self.method = method
                self.headers = headers

        return await worker.fetch(FakeRequest())

    # Cloudflare's live request exposed lowercase header names to this adapter.
    config = asyncio.run(request("GET", "/api/v1/public-config", {"origin": origin}))
    assert config.status == 200
    assert config.headers["access-control-allow-origin"] == origin

    identity = asyncio.run(request("GET", "/api/v1/me", {"origin": origin}))
    assert identity.status == 401
    assert identity.headers["access-control-allow-origin"] == origin

    memberships = asyncio.run(
        request("GET", "/api/v1/organizations", {"origin": origin})
    )
    assert memberships.status == 401
    assert memberships.headers["access-control-allow-origin"] == origin

    preflight = asyncio.run(
        request("OPTIONS", "/api/v1/public-config", {"origin": origin})
    )
    assert preflight.status == 204
    assert preflight.headers["access-control-allow-origin"] == origin

    profile_preflight = asyncio.run(
        request(
            "OPTIONS",
            "/api/v1/organizations/01bb0000-0000-4000-8000-000000000002/profile",
            {"origin": origin},
        )
    )
    assert profile_preflight.status == 204
    assert profile_preflight.headers["access-control-allow-origin"] == origin

    profile_without_session = asyncio.run(
        request(
            "GET",
            "/api/v1/organizations/01bb0000-0000-4000-8000-000000000002/profile",
            {"origin": origin},
        )
    )
    assert profile_without_session.status == 401
    assert profile_without_session.headers["access-control-allow-origin"] == origin


def test_supabase_fetches_use_supported_runtime_options(monkeypatch) -> None:
    class FakeResponse:
        status = 200

        async def json(self):
            return {"id": "00000000-0000-4000-8000-000000000001"}

    async def fake_fetch(url, **options):
        assert "redirect" not in options
        assert url.startswith("https://testproject.supabase.co")
        return FakeResponse()

    fake_workers = ModuleType("workers")
    fake_workers.Response = type("Response", (), {})
    fake_workers.WorkerEntrypoint = type("WorkerEntrypoint", (), {})
    fake_workers.fetch = fake_fetch
    monkeypatch.setitem(sys.modules, "workers", fake_workers)

    spec = importlib.util.spec_from_file_location(
        "_aeos_worker_fetch_options_test", Path("src/worker.py")
    )
    assert spec is not None and spec.loader is not None
    worker_module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker_module)

    user_result = asyncio.run(
        worker_module.request_user(
            "https://testproject.supabase.co", "sb_publishable_test", "a.b.c"
        )
    )
    database_result = asyncio.run(
        worker_module.request_database(
            "https://testproject.supabase.co/rest/v1/organizations",
            "GET",
            "sb_publishable_test",
            "a.b.c",
            None,
        )
    )
    assert user_result == (200, {"id": "00000000-0000-4000-8000-000000000001"})
    assert database_result == (200, {"id": "00000000-0000-4000-8000-000000000001"})
