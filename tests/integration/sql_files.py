"""Load SQL files such as ``db/schema.sql`` without needing the ``psql`` client."""

import re
from pathlib import Path
from typing import Any

import psycopg

# pg_dump 18 wraps each dump in \restrict and \unrestrict to guard restores through psql.
_RESTRICT = re.compile(r"\\(un)?restrict\b")


def strip_meta_commands(sql: str) -> str:
    r"""Drop pg_dump's ``\restrict`` and ``\unrestrict`` lines, which are psql, not SQL.

    Any other psql meta-command (``\connect``, ``\copy``, a ``COPY ... FROM stdin`` block)
    raises ``ValueError`` instead of being dropped, so a dump that needs psql fails loudly
    rather than loading half its contents.
    """
    kept: list[str] = []
    for number, line in enumerate(sql.splitlines(), start=1):
        command = line.lstrip()
        if not command.startswith("\\"):
            kept.append(line)
        elif not _RESTRICT.match(command):
            name = command.split()[0]
            message = f"line {number}: psql meta-command {name} is not supported"
            raise ValueError(message)
    return "\n".join(kept)


def load_sql_file(connection: psycopg.Connection[Any], path: Path) -> None:
    """Run every statement in a SQL file on ``connection``, skipping ``\\restrict`` lines.

    psycopg runs several statements in one ``execute`` call when there are no parameters.
    The caller commits.
    """
    sql = strip_meta_commands(path.read_text(encoding="utf-8"))
    # execute() only takes str queries typed as LiteralString; bytes are its documented
    # way to run SQL built at runtime, such as a file's contents.
    connection.execute(sql.encode("utf-8"))
