# Testing procedure

## Automatic

`.venv/bin/python -m unittest discover tests`

The tests use a fake ESP32 on a pseudo serial port. They cover text layouts, invalid and missing fields, limits, stale data, unplugging, storage and the report. They do not test real sensors.

## With the ESP32

| Do this | Expect |
|---|---|
| Connect the board | "ESP32 connected" |
| Compare the serial view with the cards | Same values |
| Pull the USB cable | "ESP32 disconnected", readings become stale |
| Plug it back in | Reconnects within a few seconds |
| Unplug the DHT data wire | Temperature: invalid or missing, never normal |
| Hold a hand 20 cm from the left sensor | Left: Obstacle |
| Point a sensor at open space | "No echo" if the firmware prints 0, -1 or text; never "Clear" from a lost echo |
| Set a voltage limit just below the reading | Warning with causes |
| Press the board's reset button | Boot text is ignored |

Check one thing by hand: some HC-SR04 code prints a large distance such as 357 cm when the echo is lost. The dashboard cannot tell that from a real reading if it is under 400 cm.

## With the car

Compare voltage, current and temperature with calibrated instruments before trusting any status. Record the baselines at the same engine speed you will test at.
