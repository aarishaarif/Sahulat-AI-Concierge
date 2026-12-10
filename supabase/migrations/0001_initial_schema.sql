-- Sahulat application schema, migration 0001.
-- Apply through Supabase migrations before running the data migration script.

create table if not exists sahulat_schema_migrations (
    version varchar(128) primary key,
    checksum varchar(64) not null,
    applied_at timestamptz not null default now()
);

create sequence if not exists app_customer_id_seq start 1;
create sequence if not exists app_booking_id_seq start 1;
create sequence if not exists simulated_payment_id_seq start 1;

create table if not exists reference_customers (
    customer_id varchar(32) primary key,
    full_name text not null,
    gender text,
    email text,
    phone text,
    area text not null,
    city text not null,
    signup_date date,
    preferred_language text not null,
    imported_at timestamptz not null default now()
);

create table if not exists app_customers (
    customer_id varchar(32) primary key,
    full_name text not null,
    email text,
    phone text,
    email_normalized text unique,
    phone_normalized text unique,
    area text not null,
    city text not null,
    preferred_language text not null,
    created_at timestamptz not null
);

create table if not exists app_bookings (
    booking_id varchar(32) primary key,
    customer_id varchar(32) not null,
    provider_id varchar(64) not null,
    service_id varchar(64) not null,
    area text not null,
    scheduled_date date not null,
    slot time not null,
    status text not null,
    quoted_price_pkr integer not null check (quoted_price_pkr > 0),
    booked_at timestamptz not null,
    channel text not null
);

create table if not exists booking_status_overrides (
    booking_id varchar(32) primary key references app_bookings(booking_id),
    status text not null,
    updated_at timestamptz not null
);

create table if not exists simulated_payments (
    payment_id varchar(32) primary key,
    booking_id varchar(32) not null references app_bookings(booking_id),
    customer_id varchar(32) not null,
    amount_pkr integer not null check (amount_pkr > 0),
    method text not null,
    paid_at timestamptz not null,
    unique (booking_id)
);

create table if not exists pending_actions (
    action_id varchar(32) primary key,
    session_id varchar(100) not null,
    action_type text not null,
    payload_json jsonb not null,
    summary text not null,
    status text not null,
    original_status text,
    created_at timestamptz not null,
    confirmed_at timestamptz,
    consumed_at timestamptz
);

create table if not exists session_spend (
    session_id varchar(100) primary key,
    total_spent_pkr integer not null default 0 check (total_spent_pkr >= 0)
);

create table if not exists session_context (
    session_id varchar(100) primary key,
    area text,
    preferred_language text,
    updated_at timestamptz not null
);

create index if not exists idx_app_bookings_customer on app_bookings(customer_id);
create index if not exists idx_app_bookings_provider_slot on app_bookings(provider_id, scheduled_date, slot);
create unique index if not exists uq_active_provider_slot
    on app_bookings(provider_id, scheduled_date, slot)
    where status <> 'Cancelled';
create index if not exists idx_booking_overrides_booking on booking_status_overrides(booking_id);
create index if not exists idx_payments_booking on simulated_payments(booking_id);
create index if not exists idx_pending_actions_session_status on pending_actions(session_id, status);
