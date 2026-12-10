"""Project paths and dataset configuration.

Paths are resolved from this file's location, so commands can be run from
the project root without relying on the current working directory.
"""

import os
from pathlib import Path
from typing import Any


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


def configured_value(name: str, default: Any = "") -> Any:
    """Read an explicit environment value, then a Streamlit Secret.

    Streamlit Cloud exposes application secrets through ``st.secrets`` rather
    than requiring them to be copied into source or checked-in files. An
    explicitly present environment variable, including an intentional empty
    value such as ``FALLBACK_PROVIDER=``, always wins.
    """

    if name in os.environ:
        return os.environ[name]
    try:
        import streamlit as st
        return st.secrets.get(name, default)
    except Exception:
        return default

