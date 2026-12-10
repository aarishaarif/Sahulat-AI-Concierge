# Documentation index

## Current release

- [Chunk 10 completion report](reports/PLATFORM_UPGRADE_CHUNK10.md)
- [Chunk 9 final audit](reports/PLATFORM_UPGRADE_CHUNK9.md)
- [Streamlit Cloud deployment runbook](deployment/STREAMLIT_CLOUD.md)
- [Final architecture source](diagrams/ARCHITECTURE.md)
- [Architecture PNG](diagrams/ARCHITECTURE.png)

## Technical references

- [Database reference](database/README.md)
- [PostgreSQL schema reference](database/postgresql_schema.sql)
- [Customer access](reference/CUSTOMER_ACCESS.md)
- [Data notes](reference/DATA_NOTES.md)
- [Guardrails](reference/GUARDRAILS.md)
- [Sanitized trace sample](reports/TRACE_SAMPLE.md)

## Historical evidence

The Chunk 2–9 reports preserve the upgrade history, decisions, migration evidence, and limitations at each stage. The original deterministic evaluation evidence remains in [EVALUATION_REPORT.md](reports/EVALUATION_REPORT.md) and [evaluation/results.json](../evaluation/results.json). The Markdown synopsis and evaluation report are the canonical documentation formats.

## Format policy

- Markdown is the canonical format for technical explanations and reports.
- PNG is the canonical rendered format for the architecture diagram and future screenshots.
- Redundant PDF exports are not retained; Markdown is canonical for reports and the PNG is canonical for the architecture render.
- Backups are kept outside this folder under `.backups/` and are never removed by documentation cleanup.
