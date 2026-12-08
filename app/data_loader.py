"""Load and validate the clean Sahulat CSV datasets."""

from pathlib import Path
from functools import lru_cache

import pandas as pd

from app.config import DATA_DIR, DATASET_FILES


REQUIRED_COLUMNS = {
    "customers": {
        "customer_id",
        "full_name",
        "gender",
        "email",
        "phone",
        "area",
        "city",
        "signup_date",
        "preferred_language",
    },
    "services": {
        "service_id",
        "category",
        "service_name",
        "min_price_pkr",
        "max_price_pkr",
    },
    "providers": {
        "provider_id",
        "provider_name",
        "service_id",
        "category",
        "areas_served",
        "rating_avg",
        "years_experience",
        "verified",
        "joined_date",
    },
    "provider_availability": {"provider_id", "date", "slot"},
    "bookings": {
        "booking_id",
        "customer_id",
        "provider_id",
        "service_id",
        "area",
        "booked_at",
        "scheduled_for",
        "status",
        "quoted_price_pkr",
        "channel",
    },
    "payments": {
        "payment_id",
        "booking_id",
        "method",
        "amount_pkr",
        "paid_at",
        "is_flagged_fraud",
    },
    "reviews": {"review_id", "booking_id", "rating", "comment", "reviewed_at"},
}


class DataLoadError(RuntimeError):
    """Raised when a required Sahulat dataset is missing or malformed."""


def _validate_columns(dataset_name: str, frame: pd.DataFrame) -> None:
    """Ensure a loaded dataset contains every required column."""

    required = REQUIRED_COLUMNS[dataset_name]
    missing = sorted(required - set(frame.columns))
    if missing:
        missing_text = ", ".join(missing)
        raise DataLoadError(
            f"Dataset '{dataset_name}' is missing required columns: {missing_text}"
        )


@lru_cache(maxsize=8)
def load_clean_datasets(data_dir: Path | None = None) -> dict[str, pd.DataFrame]:
    """Load all configured clean CSVs and validate their schemas.

    Args:
        data_dir: Optional directory override, useful for tests. By default,
            the path is resolved from the project root in ``app.config``.

    Returns:
        A mapping from dataset name to its Pandas DataFrame.

    Raises:
        DataLoadError: If a CSV is missing, unreadable, or has missing columns.
    """

    clean_dir = Path(data_dir) if data_dir is not None else DATA_DIR
    datasets: dict[str, pd.DataFrame] = {}

    for dataset_name, filename in DATASET_FILES.items():
        csv_path = clean_dir / filename
        if not csv_path.is_file():
            raise DataLoadError(f"Dataset file not found: {csv_path}")

        try:
            frame = pd.read_csv(csv_path)
        except (OSError, pd.errors.ParserError, UnicodeDecodeError) as exc:
            raise DataLoadError(f"Could not read dataset '{csv_path}': {exc}") from exc

        _validate_columns(dataset_name, frame)
        datasets[dataset_name] = frame

    return datasets

