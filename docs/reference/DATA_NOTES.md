# Sahulat Data Notes — Chunk 1

Inspected on 2026-12-06. The original files under `Sahulat_Data_Pack/` were read only and were not modified.

## Files inspected

- `Sahulat_Data_Pack/README.md`
- `Sahulat_Data_Pack/clean/customers.csv` — 1,200 rows
- `Sahulat_Data_Pack/clean/services.csv` — 17 rows
- `Sahulat_Data_Pack/clean/providers.csv` — 180 rows
- `Sahulat_Data_Pack/clean/provider_availability.csv` — 3,166 rows
- `Sahulat_Data_Pack/clean/bookings.csv` — 8,073 rows
- `Sahulat_Data_Pack/clean/payments.csv` — 5,088 rows
- `Sahulat_Data_Pack/clean/reviews.csv` — 2,274 rows
- `Sahulat_Data_Pack/clean/sahulat_policies_faq.md` — read completely

The README also documents `customer_requests.xlsx`, `bookings_lookup.xlsx`, and `providers.json`; these were not needed for the requested CSV schema and relationship checks in this chunk.

## Relevant columns

| File | Columns relevant to the app |
|---|---|
| `customers.csv` | `customer_id`, `full_name`, `email`, `phone`, `area`, `city`, `preferred_language` |
| `services.csv` | `service_id`, `category`, `service_name`, `min_price_pkr`, `max_price_pkr` |
| `providers.csv` | `provider_id`, `provider_name`, `service_id`, `category`, `areas_served`, `rating_avg`, `years_experience`, `verified` |
| `provider_availability.csv` | `provider_id`, `date`, `slot` |
| `bookings.csv` | `booking_id`, `customer_id`, `provider_id`, `service_id`, `area`, `booked_at`, `scheduled_for`, `status`, `quoted_price_pkr`, `channel` |
| `payments.csv` | `payment_id`, `booking_id`, `method`, `amount_pkr`, `paid_at`, `is_flagged_fraud` |
| `reviews.csv` | `review_id`, `booking_id`, `rating`, `comment`, `reviewed_at` |

### Tool-to-data mapping

- `search_providers`: search `services` by service/category, then `providers` by `service_id`, `category`, area in `areas_served`, and optionally `verified`/rating.
- `check_availability`: filter `provider_availability` by `provider_id`, exact `date`, and exact `slot`.
- `create_booking`: verify the customer, provider, service, area, and available slot; use a user-confirmed quote validated against the service price range; persist the new booking separately from the source CSV.
- `cancel_booking`: identify the booking by `booking_id`, verify the requesting customer owns it, and check its current status before changing it.
- `retrieve_policy`: use `sahulat_policies_faq.md` as the only policy source.
- `simulate_wallet_charge`: validate the owned booking and confirmed amount, enforce the session spending limit and explicit payment confirmation, and persist a simulated payment separately from the source CSV.

## ID relationships

The README documents these relationships:

- `customers.customer_id` → `bookings.customer_id`
- `providers.provider_id` → `bookings.provider_id`
- `services.service_id` → `bookings.service_id`
- `services.service_id` → `providers.service_id`
- `bookings.booking_id` → `payments.booking_id`
- `bookings.booking_id` → `reviews.booking_id`

The actual read check confirmed every referenced ID in these relationships exists in its parent file. The check also found zero null cells in each of the six requested CSVs.

## Availability

`provider_availability.csv` contains slots from **2026-12-06 through 2026-12-12**, inclusive, for all 180 providers. The observed slot values are:

`09:00`, `11:00`, `13:00`, `15:00`, `17:00`, `19:00`

There are 3,166 rows and no duplicate provider/date/slot rows. Availability contains only provider, date, and slot; it does not contain a price, booking status, or customer ID.

## FAQ source note

The complete source for policy answers is `Sahulat_Data_Pack/clean/sahulat_policies_faq.md`. It covers refunds, cancellations/rescheduling, pricing, accepted payment methods, safety, and support hours/escalation. It is synthetic hackathon data and must be treated as the policy source of truth.

## Data limitations

- The data pack is synthetic; the README states that it contains no real people.
- Availability covers only seven dates and has no explicit availability status beyond the presence of a row.
- Services provide price ranges, not provider-specific final quotes. A new booking must therefore require a user-confirmed quote and validate it against the selected service range; the application must not invent a final quote.
- The source booking file is historical and includes statuses such as `Completed`, `Pending`, `In Progress`, `Cancelled`, and `No-show`. New bookings and simulated payments need persistent application storage rather than editing the source CSVs.
- `payments.csv` covers 5,088 of 8,073 bookings and is historical data; it does not provide a live wallet balance.
- Customer records contain synthetic contact fields. These are needed for ownership checks only and must not be written to logs or traces.
- The FAQ says health cancellation has no late fee, while home-service late cancellation has a PKR 200 fee; cancellation behavior must follow the FAQ rather than assumptions.

## Proposed minimum viable demo

Use one conversational entry point with three specialist paths:

1. **Home Services path:** search a real service and area, show real matching providers, check a real provider/date/slot from the seven-day availability file, ask for explicit booking confirmation and a user-confirmed quote within the service range, create a persistent booking, then optionally simulate a wallet payment only after separate payment confirmation.
2. **Health path:** search the real Health services and providers, check a real slot, create a confirmed appointment using the same guarded booking flow, and support ownership-verified cancellation.
3. **Policy & Support path:** answer refund, cancellation, pricing, payment, safety, and escalation questions grounded in the FAQ.

This smallest workflow covers the orchestrator, Home Services Agent, Health Appointments Agent, Policy & Support Agent, and all six required tools while avoiding unsupported prices, providers, slots, or payment outcomes. Booking history can be shown from the persistent application store plus read-only historical records.

## Basic data-read check

Result: **passed**. Pandas successfully loaded all six requested CSV files. The checks verified the documented ID relationships, availability date/slot values, zero null cells in those six files, and no duplicate availability rows. The FAQ was read to completion.
