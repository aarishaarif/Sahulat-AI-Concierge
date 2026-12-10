-- Booking lifecycle and administrative audit records.
-- Review and apply only after an operator-approved backup.

alter table app_bookings
    add column if not exists rejection_reason text;

alter table booking_status_overrides
    add column if not exists rejection_reason text;

-- Existing records include In Progress and No-show. NOT VALID preserves those
-- historical values while enforcing the supported lifecycle on new writes.
alter table app_bookings
    drop constraint if exists app_bookings_status_lifecycle_check;
alter table app_bookings
    add constraint app_bookings_status_lifecycle_check
    check (status in ('Pending', 'Confirmed', 'Rejected', 'Completed', 'Cancelled', 'In Progress', 'No-show'))
    not valid;

alter table booking_status_overrides
    drop constraint if exists booking_status_overrides_status_check;
alter table booking_status_overrides
    add constraint booking_status_overrides_status_check
    check (status in ('Pending', 'Confirmed', 'Rejected', 'Completed', 'Cancelled', 'In Progress', 'No-show'))
    not valid;

drop index if exists uq_active_provider_slot;
create unique index if not exists uq_active_provider_slot
    on app_bookings(provider_id, scheduled_date, slot)
    where status not in ('Cancelled', 'Rejected');

create table if not exists booking_admin_audit_logs (
    audit_id varchar(40) primary key,
    booking_id varchar(32) not null references app_bookings(booking_id),
    previous_status text not null,
    new_status text not null,
    admin_user_id uuid not null,
    reason text,
    operation_result text not null check (operation_result in ('success', 'failure')),
    created_at timestamptz not null default now()
);

create index if not exists idx_booking_admin_audit_booking
    on booking_admin_audit_logs(booking_id, created_at desc);
create index if not exists idx_booking_admin_audit_admin
    on booking_admin_audit_logs(admin_user_id, created_at desc);

alter table booking_admin_audit_logs enable row level security;
revoke all on table booking_admin_audit_logs from anon, authenticated;
grant all on table booking_admin_audit_logs to service_role;
