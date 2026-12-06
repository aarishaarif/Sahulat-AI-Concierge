# Customer ID Access (Demo)

The Streamlit UI asks an existing customer to enter their own customer ID. It validates that ID against either the read-only supplied `customers.csv` records or the SQLite `app_customers` records created through registration.

Registered IDs use the `CAPP` prefix, such as `CAPP000001`. Supplied dataset IDs retain their original format, such as `C00001`. The UI does not display a directory or dropdown containing all customer IDs.

This Customer ID mechanism is a simplified demo identity check, not production-grade authentication. It does not provide password protection, OTP, email verification, or proof that the person entering an ID owns it. Production deployment would require a proper authentication and authorization system.
