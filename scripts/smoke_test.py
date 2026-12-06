"""Non-PII smoke test for the clean Sahulat CSV datasets."""

import sys
from pathlib import Path


# Allow this file to run directly from the project root:
# ``python scripts/smoke_test.py``.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.data_loader import load_clean_datasets  # noqa: E402


def main() -> None:
    datasets = load_clean_datasets()
    print("Sahulat data smoke test: PASSED")
    for name, frame in datasets.items():
        columns = ", ".join(str(column) for column in frame.columns)
        print(f"{name}: rows={len(frame)}, columns=[{columns}]")
    print("No row values were printed; this check does not expose customer or payment data.")


if __name__ == "__main__":
    main()

