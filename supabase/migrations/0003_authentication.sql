-- Sahulat authentication and role mappings, migration 0003.
-- This migration is intentionally applied only after explicit review.

alter table app_customers
    add column if not exists auth_user_id uuid,
    add column if not exists auth_linked_at timestamptz,
    add column if not exists account_status text not null default 'active';

alter table reference_customers
    add column if not exists auth_user_id uuid,
    add column if not exists auth_linked_at timestamptz;

alter table pending_actions add column if not exists auth_user_id uuid;
alter table session_context add column if not exists auth_user_id uuid;
alter table session_spend add column if not exists auth_user_id uuid;

alter table app_customers
    drop constraint if exists app_customers_account_status_check;
alter table app_customers
    add constraint app_customers_account_status_check
    check (account_status in ('active', 'pending_link', 'disabled'));

create unique index if not exists uq_app_customers_auth_user_id
    on app_customers(auth_user_id) where auth_user_id is not null;
create unique index if not exists uq_reference_customers_auth_user_id
    on reference_customers(auth_user_id) where auth_user_id is not null;

create table if not exists app_user_roles (
    user_id uuid not null,
    role text not null check (role in ('customer', 'admin', 'provider')),
    granted_at timestamptz not null default now(),
    granted_by uuid,
    primary key (user_id, role)
);

create index if not exists idx_app_user_roles_user on app_user_roles(user_id);
create index if not exists idx_app_bookings_customer_status on app_bookings(customer_id, status);
create index if not exists idx_pending_actions_session_created on pending_actions(session_id, created_at desc);
create index if not exists idx_pending_actions_auth_user on pending_actions(auth_user_id, status);
create index if not exists idx_session_context_auth_user on session_context(auth_user_id);

alter table app_user_roles enable row level security;
revoke all on table app_user_roles from anon, authenticated;
grant select on table app_user_roles to authenticated;
grant all on table app_user_roles to service_role;

-- Service-role writes profiles and roles. Authenticated users can only read
-- their own profile and role rows through Supabase APIs; the Python backend
-- still performs explicit UUID checks because it uses a privileged DB role.
drop policy if exists app_user_roles_self_read on app_user_roles;
create policy app_user_roles_self_read on app_user_roles
    for select to authenticated using (user_id = auth.uid());

drop policy if exists app_customers_self_read on app_customers;
create policy app_customers_self_read on app_customers
    for select to authenticated using (auth_user_id = auth.uid());

grant select on table app_customers to authenticated;
