from pathlib import Path


MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "supabase"
    / "migrations"
    / "20261129010000_starter_organization_profiles.sql"
)


def test_profile_table_is_private_and_organization_scoped() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "create table if not exists public.organization_profiles" in sql
    assert "organization_id uuid primary key" in sql
    assert "references public.organizations(id) on delete cascade" in sql
    assert "enable row level security" in sql
    assert "force row level security" in sql
    assert (
        "revoke all on table public.organization_profiles from public, anon, authenticated"
        in sql
    )
    assert (
        "grant select, insert, update on table public.organization_profiles to authenticated"
        in sql
    )


def test_profile_policies_scope_members_and_restrict_writes_to_admins() -> None:
    sql = MIGRATION.read_text(encoding="utf-8").lower()
    assert "organization_profiles_member_read" in sql
    assert "m.user_id = (select auth.uid())" in sql
    assert "organization_profiles_admin_insert" in sql
    assert "organization_profiles_admin_update" in sql
    assert "m.role in ('owner', 'admin')" in sql
    assert "with check" in sql
