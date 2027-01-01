"""CSV files as tables, so questions about totals and rankings use every row."""
import csv
import re
import sqlite3
import time
from dataclasses import dataclass

from database import DocumentTable, SessionLocal

MAX_COLUMNS = 200
MAX_RESULT_ROWS = 50
MAX_SECONDS = 3
LISTED_VALUES = 12  # a text column with this many different values or fewer is listed in full

_NUMBER = re.compile(r"[-+]?[$€£₹]?\s?(\d{1,3}(,\d{3})+|\d{1,3}(,\d{2})*,\d{3}|\d+)?(\.\d+)?\s?%?")
_ALLOWED = {sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION}


@dataclass
class Table:
    name: str
    columns: list[str]
    rows: list[list]


def _number(text: str) -> int | float | None:
    """Read "$1,200.50" or "45%" as a number. Codes such as 007 are not numbers."""
    text = text.strip()
    if not _NUMBER.fullmatch(text) or not re.search(r"\d", text):
        return None
    digits = re.sub(r"[^\d.\-]", "", text)
    if re.match(r"-?0\d", digits) or len(digits) > 15:
        return None
    return float(digits) if "." in digits else int(digits)


def _typed(values: list[str]) -> list:
    """A whole column as numbers if every filled cell is one, otherwise as text."""
    numbers = [_number(v) if v.strip() else None for v in values]
    if any(v.strip() for v in values) and all(
        n is not None for n, v in zip(numbers, values) if v.strip()
    ):
        return numbers
    return [v.strip() or None for v in values]


def read_csv(text: str) -> tuple[list[str], list[list]] | None:
    """Column names and typed rows, or None if the text is not a usable table."""
    lines = [r for r in csv.reader(text.splitlines(keepends=True)) if any(c.strip() for c in r)]
    if len(lines) < 2 or not 1 < len(lines[0]) <= MAX_COLUMNS:
        return None
    header, *body = lines
    columns: list[str] = []
    for i, cell in enumerate(header, start=1):
        # Quotes would complicate the SQL, and SQLite ignores case when it compares names.
        name = base = " ".join(cell.replace('"', "").split()) or f"column {i}"
        copy = 2
        while name.lower() in (c.lower() for c in columns):
            name, copy = f"{base} {copy}", copy + 1
        columns.append(name)
    width = len(columns)
    body = [(row + [""] * width)[:width] for row in body]
    return columns, [list(row) for row in zip(*(_typed(list(col)) for col in zip(*body)))]


def load_tables(documents: list[dict]) -> list[Table]:
    names = {d["doc_id"]: d["name"] for d in documents}
    with SessionLocal() as db:
        found = db.query(DocumentTable).filter(DocumentTable.doc_id.in_(names)).all()
        return [Table(names[t.doc_id], t.columns, t.rows) for t in found]


def _describe_column(name: str, values: list) -> str:
    filled = [v for v in values if v is not None]
    if not filled:
        return f'"{name}" (empty)'
    if not isinstance(filled[0], str):
        return f'"{name}" (number, {min(filled)} to {max(filled)})'
    different = list(dict.fromkeys(filled))
    shown = different if len(different) <= LISTED_VALUES else different[:3]
    listed = ", ".join(repr(v[:40]) for v in shown)
    return f'"{name}" (text, {"one of" if shown is different else "such as"} {listed})'


def describe(tables: list[Table]) -> str:
    return "\n\n".join(
        f"Table t{i}, from {t.name}, {len(t.rows)} rows. Columns:\n"
        + "\n".join(f"- {_describe_column(c, [r[n] for r in t.rows])}" for n, c in enumerate(t.columns))
        for i, t in enumerate(tables, start=1)
    )


def run_sql(tables: list[Table], sql: str) -> tuple[list[str], list[tuple], bool]:
    """Run one read-only query on a private copy. Returns columns, rows, and whether rows were cut.

    The model writes the SQL and may be misled by text in a file, so the database exists only in
    memory, holds only these tables, and refuses everything except reading them.
    """
    db = sqlite3.connect(":memory:")
    try:
        for i, table in enumerate(tables, start=1):
            names = ", ".join(f'"{c}"' for c in table.columns)
            db.execute(f"CREATE TABLE t{i} ({names})")
            marks = ", ".join("?" * len(table.columns))
            db.executemany(f"INSERT INTO t{i} VALUES ({marks})", table.rows)
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        db.set_authorizer(
            lambda action, *_: sqlite3.SQLITE_OK if action in _ALLOWED else sqlite3.SQLITE_DENY
        )
        deadline = time.monotonic() + MAX_SECONDS
        db.set_progress_handler(lambda: time.monotonic() > deadline, 10_000)
        cursor = db.execute(sql)
        if cursor.description is None:
            raise sqlite3.OperationalError("Write a SELECT query.")
        rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
        columns = [c[0] for c in cursor.description]
    finally:
        db.close()
    rows = [tuple(round(v, 4) if isinstance(v, float) else v for v in row) for row in rows]
    return columns, rows[:MAX_RESULT_ROWS], len(rows) > MAX_RESULT_ROWS
