"""Local web server for the Car Health dashboard.

Run:  python backend/app.py            then open http://localhost:5055
"""
import argparse
import csv
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from flask import Flask, Response, abort, jsonify, request, send_from_directory

import reference_ranges as ref
from database import Database, clock, thin
from monitor import Monitor
from report import build_report
from serial_parser import FIELDS
from serial_reader import ports

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def create_app(db_path, extra_ports=(), port=5055):
    app = Flask(__name__, static_folder=None)
    app.config["MAX_CONTENT_LENGTH"] = 64 * 1024
    app.json.sort_keys = False            # keep parameters in their set order
    app.monitor = monitor = Monitor(Database(db_path))
    db = monitor.db

    @app.before_request
    def only_this_computer():
        """Stop other websites from reaching the dashboard through the browser."""
        if request.host not in (f"localhost:{port}", f"127.0.0.1:{port}"):
            abort(403)
        if request.method != "GET" and not request.is_json:
            abort(415)

    @app.errorhandler(ValueError)
    def bad_value(error):
        return jsonify(error=str(error)), 400

    @app.after_request
    def fresh(response):
        response.headers["Cache-Control"] = "no-store" if request.path.startswith("/api") else "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/")
    def page():
        return send_from_directory(os.path.join(ROOT, "frontend"), "index.html")

    @app.get("/<path:name>")
    def asset(name):
        return send_from_directory(os.path.join(ROOT, "frontend"), name)

    def body():
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            raise ValueError("Expected a JSON object")
        return data

    def find_ports():
        return [{"port": p, "name": p, "chip": None, "likely": True} for p in extra_ports] + ports()

    @app.get("/api/state")
    def state():
        return jsonify(monitor.snapshot())

    @app.get("/api/ports")
    def list_ports():
        return jsonify(find_ports())

    @app.post("/api/connect")
    def connect():
        data = body()
        if data.get("source") == "simulation":
            monitor.connect("simulation", "faults" if data.get("faults") else None)
        elif data.get("port") in [p["port"] for p in find_ports()]:
            monitor.connect("esp32", data["port"])
        else:
            raise ValueError("That port is no longer available")
        return jsonify(monitor.snapshot())

    @app.post("/api/disconnect")
    def disconnect():
        body()
        monitor.disconnect()
        return jsonify(monitor.snapshot())

    @app.get("/api/presets")
    def presets():
        return jsonify(ref.PRESETS)

    @app.post("/api/settings")
    def settings():
        monitor.change(body())
        return jsonify(monitor.snapshot())

    @app.post("/api/baseline")
    def baseline():
        monitor.record_baseline(body().get("field"))
        return jsonify(monitor.snapshot())

    @app.get("/api/serial")
    def serial_lines():
        after = request.args.get("after", 0, int)
        with monitor.lock:
            return jsonify([line for line in monitor.console if line["n"] > after])

    @app.get("/api/sessions")
    def sessions():
        return jsonify(db.sessions())

    def session_or_404(session):
        return db.session(session) or abort(404)

    @app.get("/api/sessions/<int:session>/history")
    def history(session):
        session_or_404(session)
        rows = db.readings(session, request.args.get("minutes", None, float))
        return jsonify(rows=rows[-200:][::-1], series={f: thin(rows, f) for f in FIELDS}, readings=len(rows),
                       start=rows[0]["timestamp"] if rows else None, end=rows[-1]["timestamp"] if rows else None)

    @app.get("/api/sessions/<int:session>/diagnostics")
    def diagnostic_history(session):
        session_or_404(session)
        return jsonify(db.diagnostics(session))

    @app.get("/api/sessions/<int:session>/readings.csv")
    def export(session):
        info, out = session_or_404(session), io.StringIO()
        writer = csv.writer(out)
        writer.writerow(["id", "timestamp", "source", *FIELDS, "invalid"])
        for r in db.readings(session):
            writer.writerow([r["id"], clock(r["timestamp"], "%Y-%m-%d %H:%M:%S.%f")[:-3], info["source"],
                             *(r[f] for f in FIELDS), r["invalid"]])
        return Response(out.getvalue(), mimetype="text/csv", headers={
            "Content-Disposition": f"attachment; filename=car-health-session-{session}.csv"})

    @app.get("/api/sessions/<int:session>/report")
    def report(session):
        info = session_or_404(session)
        config = monitor.configs[info["source"]]
        html = build_report(info, db.readings(session), db.diagnostics(session, 100000), config)
        return Response(html, mimetype="text/html")

    return app


def main():
    args = argparse.ArgumentParser(description="Car Health dashboard")
    args.add_argument("--port", type=int, default=5055, help="web page port")
    args.add_argument("--serial", action="append", default=[], help="also offer this serial port")
    args.add_argument("--db", default=os.path.join(ROOT, "database", "car_health.db"))
    a = args.parse_args()
    app = create_app(a.db, a.serial, a.port)
    print(f"Car Health is running at http://localhost:{a.port}   (Ctrl+C to stop)")
    try:
        app.run(host="127.0.0.1", port=a.port, threaded=True)
    finally:
        app.monitor.disconnect()


if __name__ == "__main__":
    main()
