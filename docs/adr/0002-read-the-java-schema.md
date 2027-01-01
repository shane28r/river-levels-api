# ADR 0002: Read the Java ingestor's schema

**Status:** Accepted (2026-12-17). [ADR 0008](0008-daily-maximums-table.md) adds one table that the ingestor doesn't create

## Context

A Java ingestor loads Environment Agency readings into a PostgreSQL database (`river_levels`). Hibernate creates and changes its tables with `ddl-auto: update`, and the ingestor keeps running. This Python service is the API layer: it serves that data and writes nothing.

Two processes sharing one database need one owner of the schema. If both changed it, each could break the other. The schema also has known weaknesses (no unique station reference, sentinel values, missing indexes; see `docs/PORT_PLAN.md` section 3), and fixing them is a schema change.

## Decision

- The Java ingestor owns the schema for now. This service does not create, migrate or change tables.
- The API reads through sessions whose transactions are read-only (`postgresql_readonly`), so PostgreSQL rejects any write, even one added by mistake. Routes never get the writable engine: the app hands them only the read-only session factory and a readiness check.
- The schema is kept in the repo as `db/schema.sql`, the unedited output of `pg_dump --schema-only --no-owner --no-privileges` plus a header comment. Integration tests build their database from it, so they run against the real table shapes.
- No migration tool yet. The read side works around the schema's weaknesses in its queries.

## Consequences

- A bug in this service can't damage data it doesn't own. Read-only transactions guard against mistakes, not deliberate code (a transaction can be switched back with `SET TRANSACTION READ WRITE`), so in production the API should also connect as a role with only `SELECT` on these tables.
- Schema fixes wait. Constraints, indexes and a per-measure daily view are not added until this service owns the schema.
- `db/schema.sql` can drift when the Java entities change. Re-dump it then, and review the diff.
- Later, Alembic takes over: the dump becomes a baseline migration, `alembic stamp head` records it on the live database without running it, and the Java ingestor switches to `ddl-auto: validate` so only Alembic changes the schema. That move gets its own ADR, which supersedes this one.
