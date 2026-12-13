"""Custom reports: a standard report's rows, narrowed and rearranged.

The builder never queries anything. It takes the rows a standard report produced for the
person running it (services.report_catalogue), so it can only ever show less than that
report: fewer columns, fewer rows, or the same rows counted and totalled.

In order:

1. **Filters.** Every filter must match. Text compares ignoring case. A blank cell
   matches only "is empty", and the negative tests ("is not", "isn't equal to").
2. **Either** the chosen columns in the chosen order, **or** a summary: rows grouped by
   up to two columns (a date by month or year), each group with its row count and the
   totals asked for. A summary with no grouping is one row for the whole report.
3. **Sorting** by up to three of the output columns. Blanks always come last.

Everything is plain comparison and arithmetic. Averages are rounded half-up to two
decimal places; sums of whole numbers stay whole.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from app.core.errors import BusinessRuleError
from app.schemas.reports import CustomSpec, ReportFilter, ReportGroup, ReportTotal
from app.services.exports import Column

TEXT_OPS = ("is", "is_not", "contains", "empty", "not_empty")
NUMBER_OPS = ("eq", "ne", "gt", "ge", "lt", "le", "empty", "not_empty")
DATE_OPS = ("on_or_after", "on_or_before", "last_days", "next_days", "empty", "not_empty")
OPS = {"text": TEXT_OPS, "integer": NUMBER_OPS, "number": NUMBER_OPS, "date": DATE_OPS}
NO_VALUE = ("empty", "not_empty")
MAX_VALUES = 50
MAX_TEXT = 200
MAX_DAYS = 3660
ROWS = "rows"


@dataclass(frozen=True)
class Built:
    columns: list[Column]
    rows: list[list]


def is_summary(spec: CustomSpec) -> bool:
    return bool(spec.group_by or spec.totals)


# --- Checking a definition -----------------------------------------------------------------

def _columns(report) -> dict[str, Column]:
    return {c.key: c for c in report.columns}


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _number(value: object) -> bool:
    return (isinstance(value, int | float) and not isinstance(value, bool)
            and math.isfinite(value))


def _filter(f: ReportFilter, col: Column) -> ReportFilter:
    name = col.label
    if f.op not in OPS[col.kind]:
        raise BusinessRuleError(f"{name} can't be filtered with {f.op!r}")
    value = f.value
    if f.op in NO_VALUE:
        value = None
    elif f.op in ("is", "is_not"):
        values = value if isinstance(value, list) else [value]
        values = [" ".join(str(v).split()) for v in values if v is not None]
        values = list(dict.fromkeys(v for v in values if v))
        if not values:
            raise BusinessRuleError(f"Give at least one value for {name}")
        if len(values) > MAX_VALUES or any(len(v) > MAX_TEXT for v in values):
            raise BusinessRuleError(f"Give at most {MAX_VALUES} values for {name}, each up to "
                                    f"{MAX_TEXT} characters")
        value = values
    elif f.op == "contains":
        value = " ".join(str(value or "").split())
        if not value or len(value) > MAX_TEXT:
            raise BusinessRuleError(f"Give the text {name} should contain (up to {MAX_TEXT} "
                                    "characters)")
    elif col.kind in ("integer", "number"):
        if isinstance(value, str):
            try:
                value = float(value)
            except ValueError:
                value = None
        if not _number(value):
            raise BusinessRuleError(f"Give a number for {name}")
        value = int(value) if float(value).is_integer() else float(value)
    elif f.op in ("last_days", "next_days"):
        if isinstance(value, str) and value.strip().isdigit():
            value = int(value)
        if not (_number(value) and float(value).is_integer() and 1 <= value <= MAX_DAYS):
            raise BusinessRuleError(f"Give a number of days from 1 to {MAX_DAYS} for {name}")
        value = int(value)
    else:  # on_or_after, on_or_before
        try:
            value = date.fromisoformat(str(value)).isoformat()
        except ValueError:
            raise BusinessRuleError(f"Give a date for {name}") from None
    return ReportFilter(column=f.column, op=f.op, value=value)


def output_columns(report, spec: CustomSpec) -> list[Column]:
    """The columns a custom report produces, in order."""
    cols = _columns(report)
    if not is_summary(spec):
        return [cols[k] for k in spec.columns]
    out = [_group_column(g, cols[g.column]) for g in spec.group_by]
    out.append(Column(ROWS, "Rows", "integer"))
    out += [_total_column(t, cols[t.column]) for t in spec.totals]
    return out


def _group_column(g: ReportGroup, col: Column) -> Column:
    if g.by == "month":
        return Column(g.column, f"{col.label} (month)", "text")
    if g.by == "year":
        return Column(g.column, f"{col.label} (year)", "integer")
    return col


WORDS = {"sum": "Total", "avg": "Average", "min": "Lowest", "max": "Highest"}


def _total_column(t: ReportTotal, col: Column) -> Column:
    word = WORDS[t.fn]
    if col.kind == "date":
        word = {"min": "Earliest", "max": "Latest"}[t.fn]
    kind = ("number" if t.fn == "avg" else
            "integer" if t.fn == "sum" and col.kind == "integer" else col.kind)
    return Column(f"{t.fn}_{t.column}", f"{word} {_lower_first(col.label)}", kind)


def normalise(report, spec: CustomSpec) -> CustomSpec:
    """Checks a definition against its standard report and returns it tidied: values
    trimmed and typed, values dropped where the test takes none."""
    cols = _columns(report)
    what = f"The {report.name.lower()} report"

    def known(key: str) -> Column:
        if key not in cols:
            raise BusinessRuleError(f"{what} has no column {key!r}. Edit the custom report "
                                    "to choose from the columns it has.")
        return cols[key]

    for key in spec.columns:
        known(key)
    if len(set(spec.columns)) != len(spec.columns):
        raise BusinessRuleError("Choose each column once")
    filters = [_filter(f, known(f.column)) for f in spec.filters]
    groups = []
    for g in spec.group_by:
        col = known(g.column)
        if g.by != "value" and col.kind != "date":
            raise BusinessRuleError(f"Only dates can be grouped by {g.by}; group "
                                    f"{col.label} by its value")
        groups.append(g)
    if len({g.column for g in groups}) != len(groups):
        raise BusinessRuleError("Group by each column once")
    totals = []
    for t in spec.totals:
        col = known(t.column)
        if t.fn in ("sum", "avg") and col.kind not in ("integer", "number"):
            raise BusinessRuleError(f"{col.label} isn't a number, so it can't be added up or "
                                    "averaged")
        if col.kind == "text":
            raise BusinessRuleError(f"{col.label} is text: count rows by grouping on it instead")
        totals.append(t)
    if len({(t.fn, t.column) for t in totals}) != len(totals):
        raise BusinessRuleError("Ask for each total once")
    tidy = CustomSpec(columns=list(spec.columns), filters=filters, sort=list(spec.sort),
                      group_by=groups, totals=totals)
    if not is_summary(tidy) and not tidy.columns:
        raise BusinessRuleError("Choose at least one column")
    outputs = {c.key for c in output_columns(report, tidy)}
    for s in tidy.sort:
        if s.column not in outputs:
            raise BusinessRuleError(
                "Sort by a column the report shows" if not is_summary(tidy) else
                "Sort a summary by a grouping, the row count or a total")
    if len({s.column for s in tidy.sort}) != len(tidy.sort):
        raise BusinessRuleError("Sort by each column once")
    return tidy


# --- Applying it ---------------------------------------------------------------------------

def _text(value: object) -> str:
    return "" if value is None else str(value).casefold()


def _day(value: object) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else None


def _blank(value: object) -> bool:
    return value is None or value == ""


def _matches(f: ReportFilter, kind: str, value: object, today: date) -> bool:
    if f.op == "empty":
        return _blank(value)
    if f.op == "not_empty":
        return not _blank(value)
    if f.op in ("is_not", "ne") and _blank(value):
        return True
    if _blank(value):
        return False
    if kind == "text":
        text = _text(value)
        if f.op == "contains":
            return _text(f.value) in text
        hit = text in {_text(v) for v in f.value}
        return hit if f.op == "is" else not hit
    if kind == "date":
        d = _day(value)
        if d is None:
            return False
        match f.op:
            case "on_or_after":
                return d >= date.fromisoformat(f.value)
            case "on_or_before":
                return d <= date.fromisoformat(f.value)
            case "last_days":
                return today - timedelta(days=f.value) <= d <= today
            case "next_days":
                return today <= d <= today + timedelta(days=f.value)
        return False
    try:
        number = float(value)
    except (TypeError, ValueError):
        return False
    target = float(f.value)
    return {"eq": number == target, "ne": number != target, "gt": number > target,
            "ge": number >= target, "lt": number < target, "le": number <= target}[f.op]


def _bucket(value: object, by: str) -> object:
    if by == "value" or _blank(value):
        return None if _blank(value) else value
    d = _day(value)
    if d is None:
        return None
    return f"{d.year:04d}-{d.month:02d}" if by == "month" else d.year


def _round(x: Decimal) -> float:
    return float(x.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _total(t: ReportTotal, kind: str, values: list) -> object:
    present = [v for v in values if not _blank(v)]
    if t.fn == "sum":
        total = sum((Decimal(str(v)) for v in present), Decimal(0))
        return int(total) if kind == "integer" else _round(total)
    if not present:
        return None
    if t.fn == "avg":
        return _round(sum(Decimal(str(v)) for v in present) / len(present))
    return min(present) if t.fn == "min" else max(present)


def _summarise(report, spec: CustomSpec, rows: list[list]) -> list[list]:
    idx = {c.key: i for i, c in enumerate(report.columns)}
    cols = _columns(report)
    groups: dict[tuple, list[list]] = {}
    for row in rows:
        key = tuple(_bucket(row[idx[g.column]], g.by) for g in spec.group_by)
        groups.setdefault(key, []).append(row)
    if not spec.group_by and not groups:
        groups[()] = []  # a summary of the whole report still says it found nothing
    out = []
    for key, members in groups.items():
        out.append([*key, len(members),
                    *(_total(t, cols[t.column].kind, [m[idx[t.column]] for m in members])
                      for t in spec.totals)])
    _sort(out, [(i, False) for i in range(len(spec.group_by))])
    return out


def _sort_key(value: object) -> object:
    if isinstance(value, str):
        return value.casefold()
    if isinstance(value, datetime):
        return value.date()
    return value


def _sort(rows: list[list], keys: list[tuple[int, bool]]) -> None:
    """Stable sort by several columns, the first most significant; blanks last."""
    for i, descending in reversed(keys):
        present = [r for r in rows if not _blank(r[i])]
        blank = [r for r in rows if _blank(r[i])]
        try:
            present.sort(key=lambda r: _sort_key(r[i]), reverse=descending)
        except TypeError:  # mixed kinds in one column: compare as text
            present.sort(key=lambda r: _text(r[i]), reverse=descending)
        rows[:] = present + blank


def apply(report, spec: CustomSpec, rows: list[list], today: date) -> Built:
    """``spec`` must have been through ``normalise`` for this report."""
    idx = {c.key: i for i, c in enumerate(report.columns)}
    cols = _columns(report)
    for f in spec.filters:
        i, kind = idx[f.column], cols[f.column].kind
        rows = [r for r in rows if _matches(f, kind, r[i], today)]
    columns = output_columns(report, spec)
    if is_summary(spec):
        out = _summarise(report, spec, rows)
    else:
        out = [[r[idx[k]] for k in spec.columns] for r in rows]
    position = {c.key: i for i, c in enumerate(columns)}
    if spec.sort:
        _sort(out, [(position[s.column], s.descending) for s in spec.sort])
    return Built(columns, out)
