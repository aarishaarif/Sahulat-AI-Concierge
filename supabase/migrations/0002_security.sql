-- Sahulat security migration, migration 0002.
-- The application uses a server-side DATABASE_URL/service role. No public
-- Supabase API role should receive direct access to private application tables.

do $$
declare
    table_name text;
begin
    foreach table_name in array array[
        'app_customers', 'app_bookings', 'booking_status_overrides',
        'simulated_payments', 'pending_actions', 'session_spend',
        'session_context', 'reference_customers', 'sahulat_schema_migrations'
    ]
    loop
        execute format('alter table %I enable row level security', table_name);
        execute format('revoke all on table %I from anon, authenticated', table_name);
        execute format('grant all on table %I to service_role', table_name);
    end loop;
end $$;

grant usage, select on all sequences in schema public to service_role;
