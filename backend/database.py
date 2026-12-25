"""SQLite storage: sessions, readings, diagnostic changes and settings."""
import json
import os
import sqlite3
import threading
from datetime import datetime

from serial_parser import FIELDS

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
  id INTEGER PRIMARY KEY, started REAL NOT NULL, ended REAL, source TEXT NOT NULL, port TEXT);
CREATE TABLE IF NOT EXISTS sensor_readings (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(id), timestamp REAL NOT NULL,
  temperature REAL, humidity REAL, voltage REAL, current REAL, vibration REAL,
  gas_adc INTEGER, left_distance REAL, right_distance REAL,
  invalid TEXT);
CREATE TABLE IF NOT EXISTS diagnostic_history (
  id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES sessions(id), timestamp REAL NOT NULL,
  parameter TEXT NOT NULL, reading REAL, status TEXT NOT NULL, note TEXT,
  possible_causes TEXT, recommendation TEXT);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS readings_by_time ON sensor_readings (session_id, timestamp);
CREATE INDEX IF NOT EXISTS diagnostics_by_time ON diagnostic_history (session_id, timestamp);
"""


class Database:
    def __init__(self, path):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        # A session left open by a crash ends at its last reading.
        self.db.execute("""UPDATE sessions SET ended = COALESCE(
            (SELECT MAX(timestamp) FROM sensor_readings WHERE session_id = sessions.id), started)
            WHERE ended IS NULL""")
        self.db.commit()

    def _write(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    def _all(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    # settings
    def load(self, name):
        rows = self._all("SELECT value FROM settings WHERE name = ?", (name,))
        return json.loads(rows[0]["value"]) if rows else None

    def save(self, name, value):
        self._write("INSERT INTO settings VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET value = excluded.value",
                    (name, json.dumps(value)))

    # sessions
    def start_session(self, now, source, port):
        return self._write("INSERT INTO sessions (started, source, port) VALUES (?, ?, ?)", (now, source, port))

    def end_session(self, session, now):
        self._write("UPDATE sessions SET ended = ? WHERE id = ?", (now, session))

    def sessions(self):
        """Newest first. Sessions that never received a reading are left out."""
        return self._all("""SELECT s.*, COUNT(r.id) AS readings, MAX(r.timestamp) AS last
            FROM sessions s JOIN sensor_readings r ON r.session_id = s.id
            GROUP BY s.id ORDER BY s.id DESC LIMIT 100""")

    def session(self, session):
        rows = self._all("SELECT * FROM sessions WHERE id = ?", (session,))
        return rows[0] if rows else None

    # readings
    def add_reading(self, session, now, frame):
        values = [frame[f].value if f in frame else None for f in FIELDS]
        invalid = {f: r.raw for f, r in frame.items() if r.value is None}
        self._write(f"""INSERT INTO sensor_readings (session_id, timestamp, {', '.join(FIELDS)}, invalid)
            VALUES ({', '.join('?' * (len(FIELDS) + 3))})""",
                    [session, now, *values, json.dumps(invalid) if invalid else None])

    def readings(self, session, minutes=None):
        since = 0
        if minutes:
            last = self._all("SELECT MAX(timestamp) AS t FROM sensor_readings WHERE session_id = ?", (session,))[0]["t"]
            since = (last or 0) - minutes * 60
        return self._all("SELECT * FROM sensor_readings WHERE session_id = ? AND timestamp >= ? ORDER BY timestamp",
                         (session, since))

    # diagnostics
    def add_diagnostic(self, session, now, parameter, reading, status, note, finding):
        self._write("""INSERT INTO diagnostic_history
            (session_id, timestamp, parameter, reading, status, note, possible_causes, recommendation)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                    (session, now, parameter, reading, status, note,
                     "; ".join(finding["causes"]) if finding else None,
                     "; ".join(finding["checks"]) if finding else None))

    def diagnostics(self, session, limit=500):
        return self._all("SELECT * FROM diagnostic_history WHERE session_id = ? ORDER BY id DESC LIMIT ?",
                         (session, limit))


def thin(rows, field, points=400, gap=15):
    """Reduce a long series for drawing. Keeps the real lowest and highest reading
    of each slice, so spikes survive and no value is averaged or made up.
    Returns [[ms, value or None], ...]; None breaks the line."""
    out, step = [], max(1, -(-len(rows) // (points // 2)))
    previous = None
    for i in range(0, len(rows), step):
        part = rows[i:i + step]
        if previous is not None and part[0]["timestamp"] - previous > gap:
            out.append([previous * 1000 + 1, None])
        previous = part[-1]["timestamp"]
        real = [r for r in part if r[field] is not None]
        if len(real) < len(part):
            out.append([round(part[0]["timestamp"] * 1000), None])
        if real:
            ends = {id(r): r for r in (min(real, key=lambda r: r[field]), max(real, key=lambda r: r[field]))}
            out += [[round(r["timestamp"] * 1000), r[field]]
                    for r in sorted(ends.values(), key=lambda r: r["timestamp"])]
    return sorted(out, key=lambda p: p[0])


def clock(t, form="%Y-%m-%d %H:%M:%S"):
    return datetime.fromtimestamp(t).strftime(form)
