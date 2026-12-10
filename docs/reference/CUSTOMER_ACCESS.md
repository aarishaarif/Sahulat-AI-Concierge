# Customer Authentication

The Streamlit UI uses Supabase Auth email/password sessions. Customer IDs are internal references used for ownership checks and are never sufficient to authenticate or claim an account.

Registered IDs use the `CAPP` prefix, such as `CAPP000001`. Supplied dataset IDs retain their original format, such as `C00001`. These identifiers remain internal references; the UI no longer treats a customer ID as authentication.

Customer authentication uses Supabase Auth email/password sessions. Existing records require verified ownership before an Auth UUID is linked. Customer IDs alone cannot claim records. Role checks and sensitive operations are enforced server-side even though the database connection is privileged.
