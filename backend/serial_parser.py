"""Turn the ESP32's human-readable serial text into readings.

The firmware is never changed, so this file adapts to its text. It looks for
labels ("Temperature", "Left Distance", ...) anywhere in a line, reads the
value after each one, and groups the values into frames (one trip round the
firmware's loop).

Nothing is guessed: a label followed by "nan" or "No echo" becomes an invalid
reading, and a label that never arrives stays missing.

Check a saved log from the terminal:  python backend/serial_parser.py log.txt
"""
import math
import re
import sys

FIELDS = ("temperature", "humidity", "voltage", "current", "vibration",
          "gas_adc", "left_distance", "right_distance")

# Labels are matched without regard to case.
LABELS = {
    "temperature": ("temperature", "temp"),
    "humidity": ("humidity", "hum"),
    "voltage": ("voltage", "volts", "volt"),
    "current": ("current",),
    "vibration": ("vibration", "vib"),
    "gas_adc": ("gas", "mq-2", "mq2"),
    "left_distance": ("left ultrasonic", "distance left", "ultrasonic left", "left"),
    "right_distance": ("right ultrasonic", "distance right", "ultrasonic right", "right"),
}

# Words allowed between a label and its value. Any other word means the line is
# about something else, such as "Gas Threshold: 2000" or "Current Time: 12".
FILLER = {"sensor", "value", "reading", "readings", "level", "adc", "analog", "raw",
          "distance", "dist", "side", "is", "in", "c", "v", "a", "cm", "deg", "celsius",
          "percent", "ao", "ultrasonic", "relative", "count", "output"}
# A label straight after one of these words is not the live reading.
NOT_LIVE = {"shunt", "threshold", "limit", "min", "max", "minimum", "maximum", "ref",
            "reference", "baseline", "average", "avg", "set", "target", "digital"}

# unit in the text -> multiplier into the unit the dashboard uses
UNITS = {
    "temperature": {"c": 1, "degc": 1, "celsius": 1, "deg": 1},
    "humidity": {"%": 1, "rh": 1, "percent": 1},
    "voltage": {"v": 1, "volt": 1, "volts": 1, "mv": 0.001},
    "current": {"a": 1, "amp": 1, "amps": 1, "ma": 0.001},
    "vibration": {},
    "gas_adc": {"adc": 1, "raw": 1},
    "left_distance": {"cm": 1, "mm": 0.1, "m": 100},
    "right_distance": {"cm": 1, "mm": 0.1, "m": 100},
}
ALL_UNITS = {u for table in UNITS.values() for u in table} | {"f", "degf", "k", "in", "inch", "ppm"}

# Values outside these cannot come from the sensor, so they are invalid.
POSSIBLE = {
    "temperature": (-55, 200), "humidity": (0, 100), "voltage": (-60, 60),
    "current": (-500, 500), "vibration": (0, 1e6), "gas_adc": (0, 4095),
    "left_distance": (0, 400), "right_distance": (0, 400),
}

NUMBER = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?![\d.])")
STATUS = re.compile(r"obstacle|clear|detected|safe\b|warning|danger|stop", re.I)
SIDE = re.compile(r"\b(left|right)\b", re.I)


class Reading:
    """One value as received. `value` is None when the text was not a usable number."""
    __slots__ = ("value", "raw", "reason")

    def __init__(self, value, raw, reason=None):
        self.value, self.raw, self.reason = value, raw, reason

    def __repr__(self):
        return f"{self.value}" if self.reason is None else f"invalid ({self.reason}: {self.raw!r})"


def _read_value(field, text):
    """Read the number at the start of `text`."""
    raw = text.strip()[:60]
    match = NUMBER.match(text.lstrip())
    if not match:
        return Reading(None, raw, "not a number")
    value = float(match.group())
    after = re.match(r"[^A-Za-z%]{0,4}([A-Za-z]+|%)", text.lstrip()[match.end():])
    unit = after.group(1).lower() if after else ""
    if unit in ALL_UNITS and UNITS[field]:
        if unit not in UNITS[field]:
            return Reading(None, raw, f"unexpected unit {unit}")
        value = round(value * UNITS[field][unit], 6)
    low, high = POSSIBLE[field]
    if not math.isfinite(value) or not low <= value <= high:
        return Reading(None, raw, "outside the sensor's range")
    # HC-SR04 code usually prints 0 or -1 when the echo never came back.
    if field.endswith("distance") and value == 0:
        return Reading(None, raw, "no echo")
    return Reading(value, raw)


class LineParser:
    """Reads one line at a time. Remembers a "LEFT SENSOR" style heading."""

    def __init__(self, custom_labels=None):
        self.custom = {}
        for field, label in (custom_labels or {}).items():
            if field in FIELDS and label and label.strip():
                self.custom[label.strip().lower()] = field
        table = {}
        for field, labels in LABELS.items():
            for label in labels:
                table[label] = field
        table.update(self.custom)
        self.table = table
        words = sorted(table, key=len, reverse=True)
        self.pattern = re.compile(
            r"(?<![A-Za-z0-9])(" + "|".join(re.escape(w) for w in words) + r")(?![A-Za-z0-9])", re.I)
        self.side = None

    def parse(self, line):
        """Return ({field: Reading}, {side: status text}) for one line."""
        found, status = {}, {}
        rule = re.match(r"\s*[=\-*#~_+|]{2,}", line)
        if rule:                             # "=== LEFT SENSOR ===" is decoration
            line = line[rule.end():].rstrip(" =-*#~_+|")
        hits = []
        for m in self.pattern.finditer(line):
            # "Left Ultrasonic Distance Left" style overlaps: keep the first per field
            hits.append((m.start(), m.end(), m.group(1).lower()))

        for i, (start, end, label) in enumerate(hits):
            stop = hits[i + 1][0] if i + 1 < len(hits) else len(line)
            field = self.table[label]
            if field in found:
                continue
            if label not in self.custom:
                before = re.findall(r"[A-Za-z]+", line[:start])
                if before and before[-1].lower() in NOT_LIVE:
                    continue
            segment = line[end:stop]
            self._segment(field, label, segment, found, status)

        if not hits or not (found or status):
            self._under_heading(line, found, status)
        side = SIDE.search(line)
        if side and not found and not status:
            self.side = side.group(1).lower()
        elif hits and any(not f.endswith("distance") for f in found):
            self.side = None
        return found, status

    def _segment(self, field, label, segment, found, status):
        named, sep, value = self._split(segment)
        words = re.findall(r"[A-Za-z]+", named)
        side = field.split("_")[0] if field.endswith("distance") else None
        if side and (STATUS.search(named) or "status" in [w.lower() for w in words]):
            if value.strip():
                status[side] = value.strip()
            return
        # Without a ":" or "=", "Humidity Sensor 1" is a name, not a reading.
        allowed = FILLER if sep else FILLER - {"sensor", "ultrasonic", "side", "in"}
        if label not in self.custom and any(w.lower() not in allowed for w in words):
            return
        value = value.strip().strip("|,;").strip()
        if not value:
            return                       # a heading, not a reading
        if not NUMBER.match(value):
            if not sep:
                return                   # prose, not a reading
            if side and STATUS.search(value) and not re.search(r"echo|range|invalid|error", value, re.I):
                status[side] = value
                return
        found[field] = _read_value(field, value)

    @staticmethod
    def _split(segment):
        """Split " Sensor (ADC): 1250" into its label tail and its value."""
        m = re.search(r"[:=]", segment)
        if m:
            return segment[:m.start()], True, segment[m.end():]
        m = NUMBER.search(segment)
        if m:
            return segment[:m.start()], False, segment[m.start():]
        return segment, False, ""

    def _under_heading(self, line, found, status):
        """"Distance: 25 cm" and "Status: Clear" below a "LEFT" heading."""
        if not self.side:
            return
        m = re.match(r"\W*(distance|dist|status|obstacle)\W*?[:=]\s*(.+)", line, re.I)
        if not m:
            return
        if m.group(1).lower().startswith("dist"):
            found[f"{self.side}_distance"] = _read_value(f"{self.side}_distance", m.group(2))
        else:
            status[self.side] = m.group(2).strip()


class FrameBuilder:
    """Groups readings into frames.

    Fields arrive in the same order every loop. A field that is not later in the
    order than the previous one therefore starts a new frame, even when some
    fields were skipped. A pause also closes a frame that already has every
    field seen so far. If we connected mid-loop, the field that follows the
    longest wait three loops running is the true first field, so the order is
    turned to match.
    """
    PAUSE = 0.6

    def __init__(self):
        self.order, self.frame, self.last, self.last_time = [], {}, None, None
        self.longest, self.leader, self.times = 0.0, None, 0

    def add(self, readings, now):
        """Add readings from one line. Returns the list of frames this closed."""
        closed = []
        for field, reading in readings.items():
            gap = now - self.last_time if self.last_time is not None else 0
            self.longest = max(gap, 0.9 * self.longest)
            if gap > max(0.05, 0.5 * self.longest):          # this field came after the loop's pause
                self.times = self.times + 1 if field == self.leader else 1
                self.leader = field
            if self.times >= 3 and field == self.leader and field in self.order[1:]:
                at = self.order.index(field)
                self.order = self.order[at:] + self.order[:at]
                if self.frame:
                    closed.append(self.take())
            if self.frame and field in self.order and \
                    self.order.index(field) <= self.order.index(self.last):
                closed.append(self.take())
            if field not in self.order:
                at = self.order.index(self.last) + 1 if self.frame else 0
                self.order.insert(at, field)
            self.frame[field] = reading
            self.last, self.last_time = field, now
        return closed

    def poll(self, now, timeout):
        """Return the frame if the ESP32 has paused after it, else None."""
        if not self.frame:
            return None
        waited = now - self.last_time
        if waited >= timeout or (waited >= self.PAUSE and len(self.frame) == len(self.order)):
            return self.take()
        return None

    def take(self):
        frame, self.frame = self.frame, {}
        return frame


if __name__ == "__main__":
    source = open(sys.argv[1], encoding="utf-8", errors="replace") if len(sys.argv) > 1 else sys.stdin
    parser, seen = LineParser(), set()
    for text in source:
        text = text.rstrip()
        got, state = parser.parse(text)
        seen |= set(got)
        notes = [f"{k} = {v}" for k, v in got.items()] + [f"{k} status = {v}" for k, v in state.items()]
        print(f"{text[:60]:<62}{'  ->  ' + ', '.join(notes) if notes else ''}")
    print("\nFound:     ", ", ".join(f for f in FIELDS if f in seen) or "nothing")
    print("Not found: ", ", ".join(f for f in FIELDS if f not in seen) or "none")
