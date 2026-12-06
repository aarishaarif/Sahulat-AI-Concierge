"""Project paths and dataset configuration.

Paths are resolved from this file's location, so commands can be run from
the project root without relying on the current working directory.
"""

from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "Sahulat_Data_Pack" / "clean"

# These are the clean CSV files used by the first application increment.
DATASET_FILES = {
    "customers": "customers.csv",
    "services": "services.csv",
    "providers": "providers.csv",
    "provider_availability": "provider_availability.csv",
    "bookings": "bookings.csv",
    "payments": "payments.csv",
    "reviews": "reviews.csv",
}

