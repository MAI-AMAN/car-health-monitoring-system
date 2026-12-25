"""Where serial text comes from: a real USB port, or a labelled simulator.

Both only call back with plain lines, so they go through the same parser.
The port is opened read-only in practice: nothing is ever written to the ESP32.
"""
import math
import random
import threading
import time

import serial
from serial.tools import list_ports

BAUD = 115200
USB_CHIPS = {0x10C4: "CP210x", 0x1A86: "CH340", 0x0403: "FTDI", 0x303A: "Espressif"}


def ports():
    """USB serial ports, likely ESP32 boards first."""
    found = []
    for p in list_ports.comports():
        if p.vid is None:
            continue                       # Bluetooth and system ports
        chip = USB_CHIPS.get(p.vid)
        found.append({"port": p.device, "name": p.product or p.description or p.device,
                      "chip": chip, "likely": chip is not None})
    return sorted(found, key=lambda p: (not p["likely"], p["port"]))


class Reader(threading.Thread):
    """Base thread. Calls on_line(text) and on_state(state, message)."""

    def __init__(self, on_line, on_state):
        super().__init__(daemon=True)
        self.on_line, self.on_state, self.stopping = on_line, on_state, threading.Event()

    def stop(self):
        self.stopping.set()


class SerialReader(Reader):
    """Reads one port and reconnects if the cable comes out."""

    def __init__(self, port, on_line, on_state, retry=2.0):
        super().__init__(on_line, on_state)
        self.port, self.retry = port, retry

    def run(self):
        while not self.stopping.is_set():
            link = serial.Serial()
            link.port, link.baudrate, link.timeout = self.port, BAUD, 0.25
            link.dtr = link.rts = False    # both low lets an ESP32 DevKit run normally
            try:
                link.open()
                self.on_state("connected", None)
                self._read(link)
            except (serial.SerialException, OSError) as error:
                if not self.stopping.is_set():
                    self.on_state("disconnected", explain(error))
            finally:
                try:
                    link.close()
                except OSError:
                    pass
            self.stopping.wait(self.retry)

    def _read(self, link):
        buffer, joined = b"", False
        while not self.stopping.is_set():
            data = link.read(max(1, link.in_waiting))
            if not data:
                continue
            buffer += data
            *lines, buffer = buffer.replace(b"\r\n", b"\n").split(b"\n")
            for line in lines:
                if not joined:             # we may have joined halfway through a line
                    joined = True
                    continue
                self.on_line(line.decode("utf-8", "replace").strip("\r\x00 "))
            if len(buffer) > 4096:         # wrong baud rate or no line endings
                buffer = b""


def explain(error):
    text = str(error).lower()
    if "busy" in text or "in use" in text or "access is denied" in text or "exclusively" in text:
        return "The port is in use. Close the Arduino Serial Monitor."
    if "permission" in text:
        return "No permission to open the port."
    return "ESP32 not found. Check the USB cable."


class Simulator(Reader):
    """Prints text like an ESP32 would. Used to try the dashboard without hardware."""
    PERIOD = 1.0

    def __init__(self, on_line, on_state, faults=False):
        super().__init__(on_line, on_state)
        self.text = fault_text if faults else frame_text

    def run(self):
        self.on_state("connected", None)
        start = time.time()
        while not self.stopping.is_set():
            for line in self.text(time.time() - start, random):
                self.on_line(line)
            self.stopping.wait(self.PERIOD)


def bump(t, start, length):
    """0 to 1 and back, smoothly, between start and start + length."""
    return math.sin(math.pi * (t - start) / length) if start <= t <= start + length else 0.0


def frame_text(t, rnd):
    """One loop of output. A 150-second cycle: healthy, weak charging, vibration, an obstacle."""
    c, wave = t % 150, math.sin(t / 9)
    left = 96 + 38 * math.sin(t / 13) - 88 * bump(c, 100, 26)
    right = 118 + 30 * math.sin(t / 17 + 1)
    volts = 14.15 + 0.06 * wave + rnd.gauss(0, 0.02) - 1.0 * bump(c, 28, 34)
    amps = 3.4 + 0.5 * math.sin(t / 7) + rnd.gauss(0, 0.08)
    vib = max(0, 18 + 2 * wave + rnd.gauss(0, 1.1) + 20 * bump(c, 66, 30))
    gas = int(620 + 18 * wave + rnd.gauss(0, 7))
    temp, hum = 27.5 + 1.6 * math.sin(t / 60), 53 - 3 * math.sin(t / 60)

    def side(name, cm):
        if cm > 400 or rnd.random() < 0.004:
            return [f"{name} Distance: No echo"]
        return [f"{name} Distance: {cm:.1f} cm", f"{name} Obstacle: {'YES' if cm <= 30 else 'NO'}"]

    return ["===== CAR HEALTH MONITOR =====", *side("Left", left), *side("Right", right),
            f"Gas ADC: {gas}", f"Temperature: {temp:.1f} °C", f"Humidity: {hum:.0f} %",
            f"Voltage: {volts:.2f} V", f"Current: {amps:.2f} A", f"Vibration: {vib:.0f} %", ""]


def fault_text(t, rnd):
    """Starts healthy, then several things go wrong over 12 seconds and stay wrong."""
    bad = min(1, max(0, (t - 4) / 12))
    left = 96 - 78 * bad + rnd.gauss(0, 0.4)
    return ["===== CAR HEALTH MONITOR =====",
            f"Left Distance: {left:.1f} cm", f"Left Obstacle: {'YES' if left <= 30 else 'NO'}",
            "Right Distance: No echo" if bad == 1 else "Right Distance: 118.0 cm",
            f"Gas ADC: {int(620 + 1280 * bad + rnd.gauss(0, 12))}",
            f"Temperature: {27.5 + 21 * bad + rnd.gauss(0, 0.1):.1f} °C", "Humidity: 53 %",
            f"Voltage: {14.15 + 1.45 * bad + rnd.gauss(0, 0.03):.2f} V",
            f"Current: {3.4 + 4.2 * bad + rnd.gauss(0, 0.1):.2f} A",
            f"Vibration: {18 + 21 * bad + rnd.gauss(0, 1.2):.0f} %", ""]
