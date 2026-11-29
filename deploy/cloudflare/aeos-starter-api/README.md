# AEOS Starter API — Cloudflare Python Worker

Cloudflare Workers is the intended runtime for AEOS Starter. The Python Worker entrypoint is not a Vercel Python function. This Worker is separate from the existing `lumen` Worker and `ferreteriaconstruyeperu.com` zone.

## Current candidate

- Python Workers SDK 1.9.7 is included in the uploaded Worker bundle.
- `GET /health` and `GET /api/v1/capabilities` distinguish implemented work from live-verified features.
- `GET /api/v1/public-config` returns only the Supabase project URL and publishable client key; it never returns a service-role key.
- `GET /api/v1/me` verifies a bearer token through Supabase Auth and returns the canonical user ID.
- `GET /api/v1/organizations` lists only memberships returned for the authenticated user.
- `POST /api/v1/organizations` creates a tenant using an authenticated PostgREST RPC, a UUID idempotency key, and server-derived `auth.uid()`. Client-supplied user or organization IDs are ignored.
- `GET /api/v1/organizations/{organization_id}/profile` reads a tenant-scoped business profile; `PUT` validates and upserts the profile. PostgreSQL RLS limits reads to members and writes to owners/admins.
- CORS accepts HTTPS origins only from the dedicated `aeos-starter-preview.pages.dev` project and its deployment subdomains. Requests omit browser credentials.
- The static preview provides signup, login, organization creation/listing, and a business profile editor. Access tokens live in tab-scoped `sessionStorage`; no token is persisted in localStorage.
- Preview signup writes a user to the dedicated free `aeos-starter` Supabase project. Test only with a synthetic account and a fictitious organization name. Do not use customer data.

## Deployment status

Production remains on version 6. Version 9 (`ba8fedcc-287a-4f82-9dee-796fe8d8c08e`) is available through its Version URL for preview testing and is not receiving production traffic. Its Version URL uses the Worker's production bindings, including the dedicated `aeos-starter` Supabase project. No secret values were read or changed.

Live checks for version 9 from the Pages preview origin: `GET /api/v1/public-config` returns 200 with the exact `Access-Control-Allow-Origin`; preflight `OPTIONS /api/v1/me` returns 204 with CORS; unauthenticated `GET /api/v1/me` returns 401 with CORS. The fix reads lower-case header names exposed by the Python Worker adapter.

A valid user session, database request from the Worker, signup email confirmation, and end-to-end organization creation still require live verification. Do not treat unit tests or a successful version upload as live authentication proof.

## Deployment safety

An upload to the Worker script endpoint can create and immediately activate a deployment. Before any candidate upload, check the Cloudflare API operation being used and verify the resulting deployment percentages. Treat a version URL as a test surface, not an isolated environment: it shares production bindings.

## Local checks

From this directory:

```bash
uv run pytest
```

The repository CI runs lint, format, type checks, core tests, Worker adapter tests, and SDK packaging checks.

## Cost and side-effect boundaries

Keep Cloudflare Workers and Supabase on their confirmed Free tiers. Do not upgrade plans, add paid bindings, or enable paid AI services. The Worker has no model inference, agent execution, external messaging, or customer-data workflow.

## Next MVP gates

1. Verify organization profile read/write with owner and viewer roles, plus cross-tenant denial in PostgreSQL RLS.
2. Add private document artifacts only after confirming storage quota and strict tenant-scoped Storage RLS policies.
3. Build durable task and workflow persistence following the AEOS domain state machines.
4. Add evidence capture, human approvals, audit history, and a Commercial workflow. Do not automatically send external messages.
5. Add a model adapter only within confirmed free allocations with per-run limits.
