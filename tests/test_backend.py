"""Run:  .venv/bin/python -m unittest discover tests"""
import json
import os
import pty
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))
import diagnostics as dx
import reference_ranges as ref
from app import create_app
from database import thin
from serial_reader import fault_text
from serial_parser import FrameBuilder, LineParser, Reading


def values(text, **labels):
    parser, out = LineParser(labels), {}
    for line in text.splitlines():
        out.update(parser.parse(line)[0])
    return {k: v.value for k, v in out.items()}


ALL = dict(temperature=22.5, humidity=53, voltage=5.87, current=0.76, vibration=42,
           gas_adc=1250, left_distance=25.4, right_distance=48.2)


class Parser(unittest.TestCase):
    def test_many_layouts(self):
        layouts = [
            "Temperature: 22.5 °C\nHumidity: 53 %\nVoltage: 5.87 V\nCurrent: 0.76 A\nVibration: 42 %\nGas ADC: 1250\nLeft Distance: 25.4 cm\nRight Distance: 48.2 cm",
            "Temp=22.5C | Hum=53% | Volt=5.87V | Current=0.76A | Vib=42% | Gas=1250 | Left=25.4cm | Right=48.2cm",
            "Left: 25.4 cm, Right: 48.2 cm, Gas Value: 1250\nTemperature (C): 22.5  Humidity (%): 53\nBattery Voltage : 5.87V  Current : 760 mA  Vibration Level : 42",
            "--- LEFT ULTRASONIC ---\nDistance: 25.4 cm\nStatus: OBSTACLE\n--- RIGHT ULTRASONIC ---\nDistance : 48.2 cm\n--- GAS SENSOR ---\nGas sensor analog value: 1250\nTemperature 22.5\nHumidity 53\nVoltage 5.87\nCurrent 0.76\nVibration 42",
            "Distance Left (cm): 25.4\nDistance Right (cm): 48.2\nMQ-2 ADC: 1250\nTEMP: 22.5\nHUM: 53\nVOLTAGE: 5.87\nCURRENT: 0.76\nVIBRATION: 42",
        ]
        for text in layouts:
            with self.subTest(text[:30]):
                self.assertEqual(values(text), ALL)

    def test_other_lines_are_not_readings(self):
        for text in ("Gas Threshold: 2000", "Current Time: 12", "Gas Digital: 1", "Max Voltage: 15", "Shunt Voltage: 3 mV",
                     "Temperature and Humidity Sensor 1", "rst:0x1 (POWERON_RESET),boot:0x13", "Left Obstacle: YES",
                     "Left: OBSTACLE DETECTED", "=== LEFT ===", "Temperature:", "", "Voltage sensor ready"):
            with self.subTest(text):
                self.assertEqual(values(text), {})

    def test_bad_values_are_invalid_not_replaced(self):
        for text in ("Temperature: nan °C", "Left Distance: 0.00 cm", "Left Distance: -1 cm", "Right Distance: No echo",
                     "Left: Out of range", "Humidity: 140 %", "Gas ADC: 9999", "Temperature: 72 F", "Left Distance: 1189.5 cm",
                     "Voltage: --", "Voltage: 5.8.7 V"):
            with self.subTest(text):
                got = values(text)
                self.assertEqual(list(got.values()), [None])

    def test_custom_label_and_status(self):
        self.assertEqual(values("Sonar A: 25.4 cm", left_distance="Sonar A"), {"left_distance": 25.4})
        self.assertEqual(LineParser().parse("Left Obstacle: YES")[1], {"left": "YES"})


class Frames(unittest.TestCase):
    def feed(self, builder, names, now):
        out = []
        for n in names:
            out += builder.add({n: Reading(1, "1")}, now)
        return [list(f) for f in out]

    def test_missing_first_field_does_not_shift_frames(self):
        b = FrameBuilder()
        self.feed(b, ["temperature", "voltage", "gas_adc"], 0)
        self.assertEqual(self.feed(b, ["voltage", "gas_adc"], 1), [["temperature", "voltage", "gas_adc"]])
        self.assertEqual(self.feed(b, ["temperature"], 2), [["voltage", "gas_adc"]])

    def test_joining_midway_then_pause(self):
        b = FrameBuilder()
        self.feed(b, ["gas_adc"], 0)
        self.assertEqual(list(b.poll(1, 5)), ["gas_adc"])
        self.feed(b, ["temperature", "voltage", "gas_adc"], 2)
        self.assertEqual(b.order, ["temperature", "voltage", "gas_adc"])
        self.assertIsNone(b.poll(2.1, 5))
        self.assertEqual(len(b.poll(2.7, 5)), 3)


    def test_joining_midway_in_a_fast_loop(self):
        b, frames = FrameBuilder(), []
        for loop in range(9):
            names = ["temperature", "voltage", "gas_adc"][2 if loop == 0 else 0:]
            for i, n in enumerate(names):
                frames += b.add({n: Reading(loop, "")}, loop * 0.3 + i * 0.002)
        for frame in frames[4:]:
            self.assertEqual(list(frame), ["temperature", "voltage", "gas_adc"])
            self.assertEqual(len({r.value for r in frame.values()}), 1)      # never mixes two loops
        self.assertGreaterEqual(len(frames), 8)


def seen(value, t=100, reason=None, missing=False):
    return {"value": value, "raw": "", "reason": reason, "time": t, "missing": missing}


class Diagnosis(unittest.TestCase):
    def setUp(self):
        self.c = ref.demo_config()

    def check(self, field, value, over=None):
        return dx.evaluate(field, seen(value), self.c, 100, over)["status"]

    def test_limits(self):
        for field, value, want in (("voltage", 14.2, "Normal"), ("voltage", 13.7, "Normal"), ("voltage", 13.4, "Warning"),
                                   ("voltage", 12.0, "Critical"), ("gas_adc", 950, "Warning"), ("gas_adc", 1700, "Critical"),
                                   ("vibration", 31, "Warning"), ("temperature", 50, "Warning"), ("temperature", 61, "Critical"),
                                   ("left_distance", 30, "Warning"), ("right_distance", 30.1, "Normal")):
            with self.subTest(f"{field} {value}"):
                self.assertEqual(self.check(field, value), want)

    def test_high_voltage_must_be_sustained(self):
        self.assertEqual(self.check("voltage", 15.4, 95), "Warning")
        self.assertEqual(self.check("voltage", 15.4, 90), "Critical")

    def test_engine_state_changes_range(self):
        self.c["engine"] = "off"
        self.assertEqual(self.check("voltage", 12.7), "Normal")
        self.assertEqual(self.check("current", 3), "Critical")

    def test_unusable_readings_are_never_normal(self):
        for field in ref.NAMES:
            for last, note in ((None, "Not received"), (seen(20, 90), "Stale"), (seen(20, missing=True), "Missing from the last update"),
                               (seen(None, reason="not a number"), None)):
                r = dx.evaluate(field, last, self.c, 100)
                self.assertEqual(r["status"], "Insufficient Data", field)
                if note:
                    self.assertEqual(r["note"], note)

    def test_other_supply_gets_no_battery_advice(self):
        self.c["sources"]["voltage"] = "rail"
        found = dx.evaluate("voltage", seen(13.4), self.c, 100)["finding"]
        self.assertEqual(found["title"], "Supply voltage is low")

    def test_no_range_means_no_verdict(self):
        c = ref.merge(ref.DEFAULTS, {})
        self.assertEqual(dx.evaluate("voltage", seen(5.87), c, 100)["status"], "Insufficient Data")
        self.assertEqual(dx.evaluate("humidity", seen(53), c, 100)["status"], "Informational")

    def total(self, **status):
        base = dict(voltage="Normal", current="Normal", temperature="Normal", vibration="Normal", gas_adc="Normal",
                    humidity="Informational", left_distance="Warning", right_distance="Normal")
        base.update(status)
        return dx.health({k: {"status": v} for k, v in base.items()}, self.c)

    def test_overall(self):
        good = self.total()                               # an obstacle does not affect health
        self.assertEqual((good["overall"], good["score"], good["coverage"]), ("GOOD", 100, 100))
        self.assertEqual(self.total(gas_adc="Warning")["overall"], "WARNING")
        worst = self.total(gas_adc="Critical")
        self.assertEqual(worst["overall"], "CRITICAL")
        self.assertGreater(worst["score"], 80)            # high score, still critical
        few = self.total(temperature="Insufficient Data", vibration="Insufficient Data")
        self.assertEqual((few["overall"], few["score"], few["coverage"]), ("INSUFFICIENT DATA", None, 50))
        self.assertEqual(self.total(humidity="Insufficient Data")["coverage"], 100)   # no range, so not applicable
        one = self.total(vibration="Insufficient Data", voltage="Warning")
        self.assertEqual(one["score"], round((50 * 15 + 100 * 55) / 70))

    def test_settings_are_checked(self):
        for bad in ({"limits": {"humidity": {"any": {"low_warning": 80, "high_warning": 20}}}}, {"engine": "maybe"},
                    {"stale_after": None}, {"obstacle_cm": "30"}, {"limits": {"x": {}}}):
            with self.assertRaises(ValueError):
                ref.merge(self.c, bad)


class History(unittest.TestCase):
    def test_thinning_keeps_spikes_and_gaps(self):
        rows = [{"timestamp": float(i), "voltage": 14.0} for i in range(20000)]
        rows[7777]["voltage"], rows[12000]["voltage"] = 19.0, None
        points = thin(rows, "voltage")
        self.assertLess(len(points), 420)
        self.assertIn(19.0, [v for _, v in points])
        self.assertIn(None, [v for _, v in points])


class WholeApp(unittest.TestCase):
    """A fake ESP32 on a pseudo serial port, read through the real serial code."""

    def setUp(self):
        self.master, self.slave = pty.openpty()
        self.folder = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.folder.name, "t.db")
        self.app = create_app(self.path, [os.ttyname(self.slave)], 5055)
        self.web = self.app.test_client()
        self.at = {"base_url": "http://localhost:5055"}

    def tearDown(self):
        self.app.monitor.disconnect()
        self.folder.cleanup()

    def post(self, path, data):
        return self.web.post(path, json=data, **self.at)

    def state(self):
        return self.web.get("/api/state", **self.at).get_json()

    def wait(self, check, seconds=6):
        end = time.time() + seconds
        while time.time() < end:
            s = self.state()
            if check(s):
                return s
            time.sleep(0.05)
        self.fail(f"timed out: {json.dumps({k: (v['value'], v['note']) for k, v in s['params'].items()})} {s['state']}")

    def send(self, text):
        os.write(self.master, text.encode())

    FRAME = ("Left Distance: 25.4 cm\r\nRight Distance: 48.2 cm\r\nGas ADC: 1250\r\nTemperature: 22.5 °C\r\n"
             "Humidity: 53 %\r\nVoltage: 5.87 V\r\nCurrent: 0.76 A\r\nVibration: 42 %\r\n")

    def test_serial_to_screen_to_database(self):
        self.assertEqual(self.post("/api/connect", {"port": os.ttyname(self.slave)}).status_code, 200)
        self.wait(lambda s: s["state"] == "connected")
        self.send("ge: 9 V\r\n" + self.FRAME)              # starts mid-line
        s = self.wait(lambda s: all(p["value"] is not None for p in s["params"].values()))
        self.assertEqual({k: p["value"] for k, p in s["params"].items()}, ALL)
        self.assertEqual(s["health"]["overall"], "INSUFFICIENT DATA")
        self.assertEqual(s["params"]["left_distance"]["note"], "Obstacle")

        # voltage line missing, left echo lost
        self.send(self.FRAME.replace("Voltage: 5.87 V\r\n", "").replace("25.4 cm", "0.00 cm"))
        s = self.wait(lambda s: s["params"]["left_distance"]["note"] == "No echo")
        self.send(self.FRAME.replace("Voltage: 5.87 V\r\n", ""))
        s = self.wait(lambda s: s["params"]["voltage"]["note"] == "Missing from the last update")
        self.assertEqual(s["params"]["voltage"]["status"], "Insufficient Data")

        # silence becomes stale
        self.assertEqual(self.post("/api/settings", {"stale_after": 1}).status_code, 200)
        s = self.wait(lambda s: s["stale"])
        self.assertTrue(all(p["status"] == "Insufficient Data" for p in s["params"].values()))

        session = s["session"]
        self.post("/api/disconnect", {})
        history = self.web.get(f"/api/sessions/{session}/history", **self.at).get_json()
        self.assertEqual(history["readings"], 3)
        self.assertEqual([v for _, v in history["series"]["voltage"]], [5.87, None, None])
        rows = self.web.get(f"/api/sessions/{session}/readings.csv", **self.at).get_data(as_text=True)
        self.assertIn("0.00 cm", rows)
        self.assertEqual(self.web.get(f"/api/sessions/{session}/report", **self.at).status_code, 200)

    def test_unplugging(self):
        self.post("/api/connect", {"port": os.ttyname(self.slave)})
        self.wait(lambda s: s["state"] == "connected")
        os.close(self.slave)
        os.close(self.master)
        s = self.wait(lambda s: s["state"] == "disconnected")
        self.assertIn("USB cable", s["message"])

    def test_baseline(self):
        m = self.app.monitor
        self.assertEqual(self.post("/api/baseline", {"field": "vibration"}).status_code, 400)
        self.post("/api/connect", {"port": os.ttyname(self.slave)})
        for i in range(12):
            m._line(f"Vibration: {20 + i % 2}", m.token)
        self.assertEqual(self.post("/api/baseline", {"field": "vibration"}).status_code, 200)
        c = self.state()["config"]
        self.assertEqual(c["baselines"]["vibration"], 20.5)
        self.assertEqual(c["limits"]["vibration"]["any"]["high_warning"], 25.6)

    def test_simulation_stays_separate(self):
        self.post("/api/connect", {"source": "simulation"})
        s = self.wait(lambda s: s["params"]["voltage"]["value"] is not None)
        self.assertEqual((s["source"], s["config"]["sources"]["voltage"]), ("simulation", "battery12"))
        page = self.web.get(f"/api/sessions/{s['session']}/report", **self.at).get_data(as_text=True)
        self.assertIn("simulated", page)
        self.assertEqual(self.app.monitor.configs["esp32"]["sources"]["voltage"], "none")

    def test_simulated_faults_become_critical(self):
        self.post("/api/connect", {"source": "simulation", "faults": True})
        m = self.app.monitor
        with m.lock:                                      # jump past the slow ramp
            m.reader.text = lambda t, rnd: fault_text(60, rnd)
            m.configs["simulation"]["voltage_sustain"] = 0
        s = self.wait(lambda s: s["health"]["overall"] == "CRITICAL" and s["params"]["voltage"]["status"] == "Critical")
        self.assertEqual({k: p["status"] for k, p in s["params"].items() if p["status"] != "Warning"},
                         {"voltage": "Critical", "gas_adc": "Critical", "humidity": "Informational",
                          "right_distance": "Insufficient Data"})

    def test_other_sites_are_refused(self):
        self.assertEqual(self.web.get("/api/state", base_url="http://evil.example:5055").status_code, 403)
        self.assertEqual(self.web.post("/api/disconnect", data="{}", **self.at).status_code, 415)
        self.assertEqual(self.post("/api/connect", {"port": "/etc/passwd"}).status_code, 400)
        self.assertEqual(self.web.get("/../backend/app.py", **self.at).status_code, 404)


if __name__ == "__main__":
    unittest.main()
