import argparse
import contextlib
import os
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime, timedelta

import xml.etree.ElementTree as etree  # standard library, no lxml needed

import marks as mk

SWE_DAYS = ["mån", "tis", "ons", "tor", "fre"]
SERVICE = "tidslogg.service"
DEFAULT_ODS = os.path.expanduser("~/Documents/TimeSheets/Timesheet-2026.ods")
LUNCH_CELL = ("Settings", 4, 4)  # sheet, row index, column index = $Settings.$E$5

TIME_RE = re.compile(r"^(\d{1,2})(?:[.:,](\d{2}))?$")           # 7  7.30  07:30  7,30
DUR_HM_RE = re.compile(r"^(\d{1,2})h(?:(\d{1,2})m?)?$")         # 7h  7h30  7h30m
DUR_DEC_RE = re.compile(r"^(\d{1,2})[.,](\d)h$")                # 7.5h  7,5h
DUR_AMBIGUOUS_RE = re.compile(r"^\d{1,2}[.,]\d{2,}h$")          # 7.25h -> rejected


def parse_clock(text):
    """'7' -> 420, '15.30' -> 930. Returns minutes since midnight."""
    m = TIME_RE.match(text)
    if not m:
        raise ValueError(f"cannot read '{text}' as a time (use e.g. 7, 7.30 or 07:30)")
    hours, minutes = int(m.group(1)), int(m.group(2) or 0)
    if hours > 23 or minutes > 59:
        raise ValueError(f"'{text}' is not a valid time")
    return hours * 60 + minutes


def parse_duration(text):
    """'7h' -> 420, '7h30' -> 450, '7.5h' -> 450. Returns minutes."""
    if DUR_AMBIGUOUS_RE.match(text):
        raise ValueError(f"'{text}' is ambiguous, write 7h30 or 7.5h")
    m = DUR_HM_RE.match(text)
    if m:
        minutes = int(m.group(2) or 0)
        if minutes > 59:
            raise ValueError(f"'{text}' is not a valid duration")
        return int(m.group(1)) * 60 + minutes
    m = DUR_DEC_RE.match(text)
    if m:
        return int(m.group(1)) * 60 + int(m.group(2)) * 6
    raise ValueError(f"cannot read '{text}' as a duration (use e.g. 7h, 7h30 or 7.5h)")


def read_lunch(ods_path):
    """Return the lunch break in minutes, read from $Settings.$E$5 in the timesheet."""
    sheet_name, want_row, want_col = LUNCH_CELL
    t = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    o = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
    try:
        root = etree.fromstring(zipfile.ZipFile(ods_path).read("content.xml"))
    except (OSError, zipfile.BadZipFile, KeyError, etree.ParseError):
        raise ValueError(f"cannot read the lunch value, timesheet not found: {ods_path} (use --ods)")
    for table in root.iter(f"{{{t}}}table"):
        if table.get(f"{{{t}}}name") != sheet_name:
            continue
        row_no = 0
        for row in table.findall(f"{{{t}}}table-row"):
            row_no += int(row.get(f"{{{t}}}number-rows-repeated", "1"))
            if row_no <= want_row:
                continue
            col_no = 0
            for cell in row:
                col_no += int(cell.get(f"{{{t}}}number-columns-repeated", "1"))
                if col_no <= want_col:
                    continue
                value = cell.get(f"{{{o}}}time-value", "")
                m = re.match(r"^PT(\d+)H(\d+)M", value)
                if not m:
                    raise ValueError(f"$Settings.$E$5 in {ods_path} is not a time value")
                return int(m.group(1)) * 60 + int(m.group(2))
            break
    raise ValueError(f"cannot find $Settings.$E$5 in {ods_path}")


def parse_times(text, get_lunch=lambda: 0):
    """'7-15.30' or '8.30-7h' -> (start_minutes, end_minutes, lunch_minutes).

    With a duration the lunch break is added: 8-7h gives out 15:30 for a 30 minute lunch.
    `get_lunch` is only called when a duration is used.
    """
    text = text.lower().replace(" ", "")
    if "-" not in text:
        raise ValueError("use the form IN-OUT, e.g. 7-15.30 or 8.30-7h")
    first, second = text.split("-", 1)
    start = parse_clock(first)
    lunch = 0
    if "h" in second:
        duration = parse_duration(second)
        lunch = get_lunch()
        end = start + duration + lunch
    else:
        end = parse_clock(second)
    if end <= start:
        raise ValueError("the out time must be after the in time")
    if end >= 24 * 60:
        raise ValueError("the out time would be after midnight")
    return start, end, lunch


def fmt(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def describe(start, end, lunch):
    note = f"{fmt(end - start - lunch)} + {fmt(lunch)} lunch" if lunch else fmt(end - start)
    return f"in {fmt(start)}, ut {fmt(end)} ({note})"


def _systemctl(*args):
    try:
        return subprocess.run(["systemctl", "--user", *args], capture_output=True).returncode
    except FileNotFoundError:
        return 1  # no systemd here, so there is no service to stop


@contextlib.contextmanager
def service_paused():
    """Stop tidslogg.service while the log is edited.

    The service rewrites the whole log file every minute, so an edit made while
    it runs could be overwritten. The service is started again afterwards.
    """
    was_active = _systemctl("is-active", "--quiet", SERVICE) == 0
    if was_active and _systemctl("stop", SERVICE) != 0:
        raise RuntimeError(f"could not stop {SERVICE}, the log was not changed")
    try:
        yield
    finally:
        if was_active:
            _systemctl("start", SERVICE)


_backed_up = False


def set_times(file_path, day, start, end):
    """Write in/out times (minutes since midnight) for `day` into the log file."""
    global _backed_up
    idx = day.weekday()
    if idx > 4:
        raise ValueError(f"{day} is a weekend day")
    monday = (day - timedelta(days=idx)).isoformat()

    with service_paused():
        with open(file_path, "r") as f:
            lines = f.read().splitlines()
        for n, line in enumerate(lines):
            parts = line.strip().replace('\t', ',').split(',')
            if parts[0] != monday:
                continue
            while len(parts) < 11:
                parts.append("00:00")
            parts[1 + 2 * idx] = fmt(start)
            parts[2 + 2 * idx] = fmt(end)
            lines[n] = ",".join(parts)
            break
        else:
            raise ValueError(f"no line for the week starting {monday} in {file_path}")

        if not _backed_up:  # one backup per run, before the first change
            shutil.copy2(file_path, file_path + ".bak")
            _backed_up = True
        tmp = file_path + ".tmp"
        with open(tmp, "w") as f:
            f.write("\n".join(lines) + "\n")
        shutil.copymode(file_path, tmp)
        os.replace(tmp, file_path)  # atomic


def missing_days(file_path):
    """Yield (date, weekday_index) for every past weekday without a start time."""
    today = datetime.now().date()
    with open(file_path, 'r') as f:
        for line in f:
            line = line.strip()
            if not line:
                continue

            parts = line.replace('\t', ',').split(',')
            if len(parts) < 11:
                continue

            try:
                # The first field is the Monday of the week
                base_date = datetime.strptime(parts[0], '%Y-%m-%d').date()
            except ValueError:
                continue

            for i in range(5):
                current_date = base_date + timedelta(days=i)

                # Skip days in the future (and so are all following days in the row)
                if current_date > today:
                    break

                if parts[1 + (i * 2)].strip() == "00:00":
                    yield current_date, i


def print_missing(file_path, marks, show_all):
    last_month = None
    hidden = 0
    for day, i in missing_days(file_path):
        mark_type = marks.get(day)
        if mark_type and not show_all:
            hidden += 1
            continue

        # Separator line when the month changes
        if last_month is not None and day.month != last_month:
            print("---------------------------------")
        last_month = day.month

        suffix = f" [{mark_type}]" if mark_type else " saknas!"
        print(f"{day.isoformat()} ({SWE_DAYS[i]}){suffix}")

    if hidden:
        print(f"({hidden} markerade dagar dolda, visa med --all)")


def parse_end_date(text, day):
    """Accept YYYY-MM-DD or MM-DD (year taken from `day`)."""
    try:
        return mk.parse_date(text)
    except ValueError:
        return mk.parse_date(f"{day.year}-{text}")


def interactive(file_path, marks, marks_path, ods_path):
    """Ask for a mark for every unmarked missing day."""
    todo = [(d, i) for d, i in missing_days(file_path) if d not in marks]
    if not todo:
        print("Inga omarkerade dagar saknas.")
        return

    print("Tider:  7-15.30 (in 07:00, ut 15:30)  eller  8-7h (in 08:00, ut 7 timmar + lunch senare)")
    print("Märk:   l = ledig/helgdag, s = semester, k = komp, j = sjuk")
    print("        lägg till slutdatum för flera dagar, t.ex.: s 2026-08-28  (eller: s 08-28)")
    print("Enter = hoppa över, q = avsluta")
    for day, i in todo:
        if day in marks:  # already covered by a range entered earlier
            continue
        while True:
            try:
                answer = input(f"{day.isoformat()} ({SWE_DAYS[i]}) saknas > ").split()
            except EOFError:
                print()
                return
            if not answer:
                break
            if answer[0].lower() in ("q", "quit"):
                return
            if answer[0][0].isdigit():  # times, e.g. 7-15.30
                try:
                    start, end, lunch = parse_times("".join(answer), lambda: read_lunch(ods_path))
                    set_times(file_path, day, start, end)
                except (ValueError, RuntimeError, OSError) as e:
                    print(f"  {e}")
                    continue
                print(f"  -> {describe(start, end, lunch)}")
                break
            mark_type = mk.normalize_type(answer[0])
            if mark_type is None:
                print("  Okänt val.")
                continue
            end = day
            if len(answer) > 1:
                try:
                    end = parse_end_date(answer[1], day)
                except ValueError:
                    print("  Ogiltigt slutdatum.")
                    continue
                if end < day:
                    print("  Slutdatum ligger före startdatum.")
                    continue
            mk.add_mark(marks_path, mark_type, day, end)
            for d in mk.weekdays_between(day, end):
                marks[d] = mark_type
            print(f"  -> {mark_type} {day}" + (f"..{end}" if end != day else ""))
            break


def main():
    ap = argparse.ArgumentParser(description="List weekdays without a logged start time.")
    ap.add_argument("logfile", nargs="?", help="log file, e.g. ~/tidslogg.txt")
    ap.add_argument("--marks", default=mk.DEFAULT_PATH,
                    help=f"marks file (default: {mk.DEFAULT_PATH})")
    ap.add_argument("--mark", action="store_true",
                    help="ask interactively how each missing day should be marked")
    ap.add_argument("--add", nargs="+", metavar=("TYPE", "START"),
                    help="add a mark directly: --add semester 2026-08-03 [2026-08-28]")
    ap.add_argument("--ods", default=DEFAULT_ODS,
                    help=f"timesheet holding the lunch value (default: {DEFAULT_ODS})")
    ap.add_argument("--set", nargs=2, metavar=("DATE", "TIMES"),
                    help="set times for a day directly: --set 2026-05-15 7-15.30")
    ap.add_argument("--all", action="store_true", help="also list already marked days")
    args = ap.parse_args()

    try:
        marks = mk.load_marks(args.marks)
    except ValueError as e:
        sys.exit(f"Fel: {e}")

    if args.add:
        if len(args.add) not in (2, 3):
            sys.exit("Användning: --add TYP START [SLUT]")
        mark_type = mk.normalize_type(args.add[0])
        if mark_type is None:
            sys.exit(f"Okänd typ '{args.add[0]}'. Använd: {', '.join(mk.TYPES)}")
        try:
            start = mk.parse_date(args.add[1])
            end = mk.parse_date(args.add[2]) if len(args.add) == 3 else start
        except ValueError:
            sys.exit("Ogiltigt datum, använd YYYY-MM-DD.")
        if end < start:
            sys.exit("Slutdatum ligger före startdatum.")
        mk.add_mark(args.marks, mark_type, start, end)
        print(f"Lade till {mark_type} {start}" + (f"..{end}" if end != start else "")
              + f" i {args.marks}")
        return

    if not args.logfile:
        ap.error("logfile is required")

    if args.set:
        try:
            day = mk.parse_date(args.set[0])
            start, end, lunch = parse_times(args.set[1], lambda: read_lunch(args.ods))
            set_times(args.logfile, day, start, end)
        except (ValueError, RuntimeError, OSError) as e:
            sys.exit(f"Fel: {e}")
        print(f"{day} ({SWE_DAYS[day.weekday()]}): {describe(start, end, lunch)}")
        return

    try:
        if args.mark:
            interactive(args.logfile, marks, args.marks, args.ods)
        else:
            print_missing(args.logfile, marks, args.all)
    except FileNotFoundError:
        print(f"Fel: Hittade inte filen '{args.logfile}'")


if __name__ == "__main__":
    main()