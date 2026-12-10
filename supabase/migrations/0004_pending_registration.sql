-- Durable, password-free registration intent for email-verification redirects.

create table if not exists pending_customer_registrations (
    auth_user_id uuid primary key,
    email text not null,
    full_name text not null,
    phone text,
    area text not null,
    preferred_language text not null,
    status text not null default 'pending' check (status in ('pending', 'completed', 'expired')),
    created_at timestamptz not null default now(),
    expires_at timestamptz not null default (now() + interval '48 hours'),
    completed_at timestamptz
);

create index if not exists idx_pending_registration_email on pending_customer_registrations(lower(email));
alter table pending_customer_registrations enable row level security;
revoke all on table pending_customer_registrations from anon, authenticated;
grant all on table pending_customer_registrations to service_role;
