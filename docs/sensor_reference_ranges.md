# Reference ranges

Everything starts unset, because no range suits every car or circuit. Values marked "starting point" were chosen for this project and need checking against the actual car.

| Parameter | Choice in Setup | Warning | Critical | Source |
|---|---|---|---|---|
| Voltage, engine off | 12 V lead-acid | below 12.4 V | | Brief (RAC) |
| | | above 13.0 V | below 11.8 V | Starting point |
| Voltage, running | 12 V lead-acid | outside 13.7 to 14.7 V | above 15.0 V for 10 s | Brief (RAC); the 10 s is a starting point |
| | | | below 12.6 V | Starting point |
| Voltage | Another supply rail | you set it | you set it | Its rated voltage |
| Current | One monitored circuit | you set it | you set it | That circuit's rating |
| Temperature | Cabin or ambient | above 45 °C | above 60 °C | Starting point |
| Temperature | Engine coolant | above 105 °C | above 115 °C | Starting point. Needs a coolant sensor, not a DHT11 |
| Vibration, gas | Recorded baseline | baseline + 1 step | baseline + 3 steps | Starting point |
| Distance | | 30 cm or less | | Brief |

One step is the largest of 25% of the baseline, 4 standard deviations, and 5 units.

## Health score

Normal 100, Warning 50, Critical 0. Weights: voltage 15, current 15, temperature 25, vibration 20, gas 15, and humidity 10 only if it has a range.

Score = sum(points x weight) / sum(weights with valid data)

- Any critical reading makes the result Critical, whatever the score.
- If valid data covers less than 60% of the weight, the result is Insufficient Data.
- Any warning makes the result Warning, even with a score above 85.
- Distance is shown separately and never affects the score.
