-- Tenant-scoped organization profile for the Starter onboarding flow.
create table if not exists public.organization_profiles (
    organization_id uuid primary key
        references public.organizations(id) on delete cascade,
    business_name text,
    industry text,
    website text,
    description text,
    products_services text,
    target_customer text,
    updated_at timestamptz not null default now(),
    constraint organization_profiles_business_name_length
        check (business_name is null or char_length(business_name) <= 120),
    constraint organization_profiles_industry_length
        check (industry is null or char_length(industry) <= 100),
    constraint organization_profiles_website_https
        check (website is null or website ~ '^https://[^[:space:]]{1,290}$'),
    constraint organization_profiles_description_length
        check (description is null or char_length(description) <= 2000),
    constraint organization_profiles_products_length
        check (products_services is null or char_length(products_services) <= 2000),
    constraint organization_profiles_customer_length
        check (target_customer is null or char_length(target_customer) <= 1000)
);

create schema if not exists aeos_private;
revoke all on schema aeos_private from public, anon, authenticated;
create or replace function aeos_private.set_profile_updated_at()
returns trigger
language plpgsql
set search_path = pg_catalog
as $function$
begin
    new.updated_at := pg_catalog.now();
    return new;
end;
$function$;
revoke all on function aeos_private.set_profile_updated_at()
    from public, anon, authenticated;

drop trigger if exists organization_profiles_set_updated_at
    on public.organization_profiles;
create trigger organization_profiles_set_updated_at
    before update on public.organization_profiles
    for each row execute function aeos_private.set_profile_updated_at();

alter table public.organization_profiles enable row level security;
alter table public.organization_profiles force row level security;
revoke all on table public.organization_profiles from public, anon, authenticated;
grant select, insert, update on table public.organization_profiles to authenticated;

drop policy if exists organization_profiles_member_read
    on public.organization_profiles;
create policy organization_profiles_member_read
    on public.organization_profiles
    for select
    to authenticated
    using (
        exists (
            select 1
            from public.organization_memberships m
            where m.organization_id = organization_profiles.organization_id
              and m.user_id = (select auth.uid())
        )
    );

drop policy if exists organization_profiles_admin_insert
    on public.organization_profiles;
create policy organization_profiles_admin_insert
    on public.organization_profiles
    for insert
    to authenticated
    with check (
        exists (
            select 1
            from public.organization_memberships m
            where m.organization_id = organization_profiles.organization_id
              and m.user_id = (select auth.uid())
              and m.role in ('owner', 'admin')
        )
    );

drop policy if exists organization_profiles_admin_update
    on public.organization_profiles;
create policy organization_profiles_admin_update
    on public.organization_profiles
    for update
    to authenticated
    using (
        exists (
            select 1
            from public.organization_memberships m
            where m.organization_id = organization_profiles.organization_id
              and m.user_id = (select auth.uid())
              and m.role in ('owner', 'admin')
        )
    )
    with check (
        exists (
            select 1
            from public.organization_memberships m
            where m.organization_id = organization_profiles.organization_id
              and m.user_id = (select auth.uid())
              and m.role in ('owner', 'admin')
        )
    );
