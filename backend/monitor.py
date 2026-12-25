"""Joins the reader, parser, reference ranges and database into one live state."""
import copy
import statistics
import threading
import time
from collections import deque

import diagnostics
import reference_ranges as ref
from serial_parser import FIELDS, FrameBuilder, LineParser
from serial_reader import SerialReader, Simulator

TREND = 60          # points kept for the small graphs
CONSOLE = 400       # serial lines kept for the serial view


class Monitor:
    def __init__(self, database, clock=time.time):
        self.db, self.clock, self.lock = database, clock, threading.RLock()
        self.configs = {"esp32": database.load("esp32") or copy.deepcopy(ref.DEFAULTS),
                        "simulation": database.load("simulation") or ref.demo_config()}
        self.source, self.port, self.reader, self.session = "esp32", None, None, None
        self.state, self.message = "idle", None
        self.console, self.line_number = deque(maxlen=CONSOLE), 0
        self._clear()
        threading.Thread(target=self._ticker, daemon=True).start()

    @property
    def config(self):
        return self.configs[self.source]

    def _clear(self):
        self.parser, self.frames = LineParser(self.config["labels"]), FrameBuilder()
        self.latest, self.device_status = {}, {}
        self.trend = {f: deque(maxlen=TREND) for f in FIELDS}
        self.logged, self.over_since, self.last_data = {}, None, None

    # connection
    def connect(self, source, port=None):
        self.disconnect()
        with self.lock:
            self.source, self.port, self.state, self.message = source, port, "connecting", None
            self._clear()
            self.console.clear()
            self.session = self.db.start_session(self.clock(), source, port)
            token = object()
            self.token = token
            on_line = lambda text: self._line(text, token)
            on_state = lambda state, message: self._state(state, message, token)
            self.reader = (Simulator(on_line, on_state, port == "faults") if source == "simulation"
                           else SerialReader(port, on_line, on_state))
            self.reader.start()

    def disconnect(self):
        with self.lock:
            reader, self.reader = self.reader, None
            self.token = None                 # late lines from the old reader are ignored
            if self.session:
                self._commit(self.frames.take())
                self.db.end_session(self.session, self.clock())
            self.session, self.state, self.message = None, "idle", None
        if reader:
            reader.stop()
            reader.join(timeout=2)

    def _state(self, state, message, token):
        with self.lock:
            if token is self.token:
                if state == "connected" and self.state == "disconnected":
                    self.frames = FrameBuilder()
                self.state, self.message = state, message

    # data
    def _line(self, text, token):
        with self.lock:
            if token is not self.token:
                return
            now = self.clock()
            found, status = self.parser.parse(text)
            self.line_number += 1
            self.console.append({"n": self.line_number, "t": now, "text": text[:300],
                                 "fields": {ref.NAMES[f]: r.value for f, r in found.items()}})
            self.device_status.update(status)
            if not found:
                return
            self.last_data = now
            for frame in self.frames.add(found, now):
                self._commit(frame)
            for field, r in found.items():
                self.latest[field] = {"value": r.value, "raw": r.raw, "reason": r.reason,
                                      "time": now, "missing": False}
                self.trend[field].append([round(now * 1000), r.value])
            self._watch_voltage(now)

    def _watch_voltage(self, now):
        lim, v = ref.active_limits(self.config, "voltage"), self.latest.get("voltage")
        over = v and v["value"] is not None and lim["high_critical"] is not None and v["value"] > lim["high_critical"]
        self.over_since = (self.over_since or now) if over else None

    def _commit(self, frame):
        """A finished frame: store it, and mark known fields it did not contain."""
        if not frame or not self.session:
            return
        for field, last in self.latest.items():
            if field not in frame and not last["missing"]:
                last["missing"] = True
                self.trend[field].append([round(self.clock() * 1000), None])
        self.db.add_reading(self.session, self.clock(), frame)

    def _ticker(self):
        while True:
            time.sleep(0.25)
            try:
                self.tick()
            except Exception as error:        # keep monitoring if one write fails
                print("monitor:", error)

    def tick(self):
        with self.lock:
            if not self.session:
                return
            now = self.clock()
            frame = self.frames.poll(now, self.config["stale_after"])
            if frame:
                self._commit(frame)
            if self.last_data:
                self._log(now)

    def _results(self, now):
        return {f: diagnostics.evaluate(f, self.latest.get(f), self.config, now, self.over_since) for f in FIELDS}

    def _log(self, now):
        """Record a diagnostic only when a status changes."""
        results = self._results(now)
        for field, r in results.items():
            mark = (r["status"], r["side"], r["note"])
            if self.logged.get(field) == mark:
                continue
            if field not in self.logged and self.latest.get(field) is None and now - self.last_data < 3:
                continue                      # give the first frame time to arrive
            self.logged[field] = mark
            last = self.latest.get(field)
            self.db.add_diagnostic(self.session, now, field, last["value"] if last else None,
                                   r["status"], r["finding"]["title"] if r["finding"] else r["note"], r["finding"])

    # settings
    def change(self, update):
        with self.lock:
            self.configs[self.source] = ref.merge(self.config, update)
            self.db.save(self.source, self.config)
            if "labels" in update:
                self.parser = LineParser(self.config["labels"])
            self._watch_voltage(self.clock())

    def record_baseline(self, field):
        """Use the last 30 readings as "normal" and suggest limits from their spread."""
        if field not in ref.BY_BASELINE:
            raise ValueError("Only vibration and gas use a baseline")
        with self.lock:
            now = self.clock()
            values = [v for t, v in list(self.trend[field])[-30:] if v is not None and now - t / 1000 < 120]
            if len(values) < 10 or now - self.latest[field]["time"] > self.config["stale_after"]:
                raise ValueError(f"Needs 10 recent readings, has {len(values)}")
            base = statistics.fmean(values)
            step = max(4 * statistics.pstdev(values), 0.25 * base, 5)
            digits = 0 if base >= 100 else 1
            self.change({"baselines": {field: round(base, digits)}, "limits": {field: {"any": ref.limits(
                None, None, round(base + step, digits), round(base + 3 * step, digits))}}})

    # what the page shows
    def snapshot(self):
        with self.lock:
            now = self.clock()
            results = self._results(now)
            params = {}
            for field, r in results.items():
                last = self.latest.get(field)
                params[field] = {
                    "name": ref.NAMES[field], "unit": ref.UNITS[field],
                    "value": last["value"] if last else None,
                    "raw": last["raw"] if last and last["value"] is None else None,
                    "time": last["time"] if last else None,
                    "trend": list(self.trend[field]), **r}
                if field.endswith("distance"):
                    params[field]["device_status"] = self.device_status.get(field.split("_")[0])
            return {"now": now, "source": self.source, "port": self.port, "state": self.state,
                    "message": self.message, "last_data": self.last_data, "session": self.session,
                    "stale": bool(self.last_data and now - self.last_data > self.config["stale_after"]),
                    "health": diagnostics.health(results, self.config), "params": params,
                    "config": self.config}
