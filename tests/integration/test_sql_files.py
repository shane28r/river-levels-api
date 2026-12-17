"""The SQL loader drops pg_dump's restrict lines and refuses other psql meta-commands."""

import pytest

from tests.integration.sql_files import strip_meta_commands


def test_restrict_lines_are_dropped() -> None:
    sql = "\\restrict abc123\nCREATE TABLE t (id int);\n  \\unrestrict abc123\n"

    assert strip_meta_commands(sql) == "CREATE TABLE t (id int);"


def test_sql_is_kept_as_written() -> None:
    sql = "-- comment\nSELECT 'a\\b';\n\nSELECT 2;"

    assert strip_meta_commands(sql) == sql


@pytest.mark.parametrize("command", ["\\connect river_levels", "\\.", "\\restricted x"])
def test_other_meta_commands_are_refused(command: str) -> None:
    with pytest.raises(ValueError, match=r"line 2: psql meta-command .* is not supported"):
        strip_meta_commands(f"SELECT 1;\n{command}\n")
