"""Day marks (vacation, public holidays, ...) shared by check-time.py and insert-time.py.

The marks live in a plain text file, by default ~/tidslogg-dagar.txt.
The tidslogg service never reads or writes this file.

File format (one entry per line, '#' starts a comment):

    2026-04-06                 helgdag
    2026-08-03..2026-08-28     semester    # summer holiday, Mon-Fri only
    2026-11-16                 sjuk
"""
import os
import re
from datetime import date, datetime, timedelta

DEFAULT_PATH = os.path.expanduser("~/tidslogg-dagar.txt")

# Mark type -> (cell background colour, legend text).
# The colours are the ones in the legend at the top of the "2026" sheet.
TYPES = {
    "helgdag":  ("#ffff00", "Helgdag/ledig"),
    "semester": ("#ffbf00", "Semester"),
    "komp":     ("#81d41a", "Kompledigt"),
    "sjuk":     ("#e0c2cd", "Sjuk"),
}

# Alternative spellings and the one-letter keys used by `check-time.py --mark`.
ALIASES = {
    "ledig": "helgdag", "ledigt": "helgdag", "l": "helgdag",
    "s": "semester",
    "kompledigt": "komp", "k": "komp",
    "j": "sjuk",
}

_DATE = r"\d{4}-\d{2}-\d{2}"
_LINE = re.compile(rf"^({_DATE})(?:\s*\.\.\s*({_DATE}))?\s+(\S+)$")


def normalize_type(name):
    """Return the canonical mark type for `name`, or None if it is unknown."""
    name = name.strip().lower()
    name = ALIASES.get(name, name)
    return name if name in TYPES else None


def parse_date(text):
    return datetime.strptime(text, "%Y-%m-%d").date()


def weekdays_between(start, end):
    """All dates from start to end (inclusive), weekends excluded."""
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def load_marks(path=DEFAULT_PATH):
    """Read the marks file. Returns {date: type}. A missing file gives {}.

    Raises ValueError (with the line number) on a malformed line.
    """
    marks = {}
    try:
        f = open(path, encoding="utf-8")
    except FileNotFoundError:
        return marks
    with f:
        for no, raw in enumerate(f, 1):
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            m = _LINE.match(line)
            if not m:
                raise ValueError(f"{path}:{no}: cannot parse '{raw.strip()}'")
            mark_type = normalize_type(m.group(3))
            if mark_type is None:
                raise ValueError(f"{path}:{no}: unknown type '{m.group(3)}' "
                                 f"(use one of: {', '.join(TYPES)})")
            try:
                start = parse_date(m.group(1))
                end = parse_date(m.group(2)) if m.group(2) else start
            except ValueError:
                raise ValueError(f"{path}:{no}: invalid date in '{raw.strip()}'")
            if end < start:
                raise ValueError(f"{path}:{no}: end date is before start date")
            for day in weekdays_between(start, end):
                marks[day] = mark_type  # later lines win
    return marks


def add_mark(path, mark_type, start, end=None):
    """Append one entry to the marks file (created if missing)."""
    end = end or start
    span = start.isoformat() if end == start else f"{start.isoformat()}..{end.isoformat()}"
    needs_newline = False
    if os.path.exists(path) and os.path.getsize(path) > 0:
        with open(path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            needs_newline = f.read(1) != b"\n"
    with open(path, "a", encoding="utf-8") as f:
        if needs_newline:
            f.write("\n")
        f.write(f"{span} {mark_type}\n")