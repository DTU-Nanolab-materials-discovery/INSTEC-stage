# Temperature-dependent measurements

Python scripts for Hall, I-V and light filter measurements on an Instec MK2000B temperature stage.

## Files

| File | Purpose |
|---|---|
| `UserFriendlyMeasurements_AV.py` | **Run this to measure** |
| `UserFriendlyPlotting.py` | **Run this to re-plot saved data** |
| `VoltageSweepFunctions.py` | Normal DC I-V sweep (Keithley 6487) |
| `VoltageSweepFunctions_AV.py` | Alternating-voltage (A-V) I-V sweep (Keithley 6487) |

Also required in the same folder: `HallMeasurementFunctions.py`, `LightFilterFunctions.py` and `PlotFunctions.py`.

## Setup

```bash
pip install instec pyserial numpy scipy matplotlib
```

Default ports:

- Instec MK2000B: `COM3` (set in `UserFriendlyMeasurements_AV.py`)
- Keithley 6487: `COM4`, 9600 baud (set in the measurement script and both voltage sweep files)

Other instruments may have port settings in their own files.

## Measuring

```bash
python UserFriendlyMeasurements_AV.py
```

Answer the prompts (press Enter to accept a default), then press Enter to start.

| Type | What it does |
|---|---|
| `Hall` | Hall coefficient and carrier concentration |
| `VSweep` | DC I-V sweep with a linear resistance fit |
| `AVSweep` | I-V sweep where each point is `I(V) - I(0 V)`, removing background current |
| `ODFilter` | Photoresponse with 12-position filters |
| `ColorFilter` | Photoresponse with 6-position filters |

For a single temperature, set the start and end temperatures to the same value.

### AVSweep settings

- **Current range:** fixed at 20e-9, 2e-6, 200e-6 or 20e-3 A. It must not overflow at your highest voltage.
- **Phase time:** long enough for the current to settle.
- **Duration:** each nonzero voltage takes more than `2 × phase time × cycles` seconds. The defaults (-10 to 10 V, 1 V steps, 1 s, 3 cycles) take at least 2 minutes per temperature.

## Plotting

```bash
python UserFriendlyPlotting.py
```

Choose `Hall`, `VSweep` or `LightFilter`. Use `VSweep` for `AVSweep` data too. It can also merge a dark and a light I-V dataset into one plot.

## Output

Data and plots are saved in `Results/`, using the filename you enter. Hall data is `.txt`; everything else is `.csv`. **Reusing a filename overwrites the old data.**

## Things to know

- If the temperature does not stabilize within the maximum wait time, the measurement runs anyway.
- In `VSweep`, an overflow can crash the run at the fitting step, and an unreadable reading discards that temperature’s data.
- Sweeps can use up to 500 V. Check your wiring and sample limits before starting.
