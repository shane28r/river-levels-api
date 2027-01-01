# Architecture decision records

This folder records the significant design choices in this project, with the reasons behind them, so the trade-offs stay visible after the code has moved on.

## Format

Each ADR is a Markdown file named `NNNN-short-title.md`, numbered in order, with these sections:

- **Status:** Proposed, Accepted, or Superseded by ADR NNNN.
- **Context:** the situation and the forces that shaped the decision.
- **Decision:** what was decided.
- **Consequences:** what becomes easier, what becomes harder, and when to revisit it.

An accepted ADR is not edited to change its decision. A later decision gets a new ADR, and the old one is marked as superseded.

## Index

| ADR | Title | Status |
|---|---|---|
| [0001](0001-float-for-measurements.md) | `float` for measured values | Accepted |
| [0002](0002-read-the-java-schema.md) | Read the Java ingestor's schema | Accepted |
| [0003](0003-read-model-dtos.md) | Read model: views return DTOs | Accepted |
| [0004](0004-problem-details.md) | Problem Details for errors | Accepted |
| [0005](0005-daily-readings-dates.md) | Daily readings take UTC dates | Accepted |
| [0006](0006-search-in-memory-index.md) | Search an in-memory index, not the database | Accepted |
| [0007](0007-image-tags-and-promotion.md) | Image tags, and promoting by hand | Accepted |
| [0008](0008-daily-maximums-table.md) | Daily maximums come from a small table | Accepted |
| – | Imperative SQLAlchemy mapping over declarative | To be written |
| – | Readings outside the `Station` aggregate's in-memory state | To be written |
| – | Synchronous service layer and database access to start | To be written |
| – | Idempotent ingestion through a composite primary key and `ON CONFLICT DO NOTHING` | To be written |
| – | Cursor pagination over offset pagination | To be written |
