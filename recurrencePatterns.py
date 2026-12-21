"""Load and validate named recurrence patterns from recurrence_patterns.json.

The file format is described by recurrence_schema.json. A pattern combines:
    weekdays  1-7 different weekday names
    weeks     1-4 different occurrences in the month (1 = first ... 4 = fourth)
    occurrences  how many dates to list in total (1-MAX_OCCURRENCES)
"""
import json
from dataclasses import dataclass
from pathlib import Path

from wildApricotCommon import MAX_OCCURRENCES, WEEKDAY_NAMES, WEEKDAYS, nth_xday_multi, parse_weekday

PATTERNS_FILE = Path(__file__).with_name("recurrence_patterns.json")
PATTERN_KEYS = {"description", "weekdays", "weeks", "occurrences"}


@dataclass(frozen=True)
class RecurrencePattern:
    name: str
    weekdays: tuple  # indexes into WEEKDAY_NAMES
    weeks: tuple
    occurrences: int
    description: str = ""

    @classmethod
    def from_dict(cls, name, data):
        def bad(message):
            return ValueError(f"pattern {name!r}: {message}")

        if not isinstance(data, dict):
            raise bad("must be an object")
        unknown = set(data) - PATTERN_KEYS
        if unknown:
            raise bad(f"unknown keys {sorted(unknown)}")
        missing = {"weekdays", "weeks", "occurrences"} - set(data)
        if missing:
            raise bad(f"missing keys {sorted(missing)}")

        names = data["weekdays"]
        if not isinstance(names, list) or not all(isinstance(w, str) for w in names):
            raise bad("weekdays must be a list of weekday names")
        try:
            weekdays = tuple(dict.fromkeys(parse_weekday(w) for w in names))
        except ValueError as exc:
            raise bad(f"unknown weekday {exc}") from None
        if len(weekdays) != len(names) or not 1 <= len(weekdays) <= 7:
            raise bad("weekdays must have 1 to 7 different days")

        weeks = data["weeks"]
        if not isinstance(weeks, list) or not all(type(w) is int and 1 <= w <= 4 for w in weeks):
            raise bad("weeks must be a list of whole numbers from 1 to 4")
        if len(set(weeks)) != len(weeks) or not 1 <= len(weeks) <= 4:
            raise bad("weeks must have 1 to 4 different numbers")

        occurrences = data["occurrences"]
        if type(occurrences) is not int or not 1 <= occurrences <= MAX_OCCURRENCES:
            raise bad(f"occurrences must be a whole number from 1 to {MAX_OCCURRENCES}")

        return cls(name, weekdays, tuple(weeks), occurrences, str(data.get("description", "")))

    def dates(self, start=None, occurrences=None):
        """Return the pattern's dates on or after `start` (default today).

        `occurrences` overrides how many dates to return (default: the pattern's own).
        """
        return nth_xday_multi(
            [WEEKDAYS[i] for i in self.weekdays],
            list(self.weeks),
            occurrences or self.occurrences,
            start,
        )

    def summary(self):
        days = ", ".join(WEEKDAY_NAMES[i].title() for i in self.weekdays)
        return f"{days}; number {', '.join(map(str, self.weeks))} of the month; {self.occurrences} dates"


def load_patterns(path=PATTERNS_FILE):
    """Return {name: RecurrencePattern} from the JSON file, validating every pattern."""
    with open(path) as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("patterns"), dict) or not data["patterns"]:
        raise ValueError(f"{path}: expected an object with a non-empty 'patterns' object")
    return {name: RecurrencePattern.from_dict(name, p) for name, p in data["patterns"].items()}
