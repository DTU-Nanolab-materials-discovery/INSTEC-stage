"""
VoltageSweepFunctions_AV.py

Keithley 6487 helpers using the ALTERNATING VOLTAGE (A-V) ohms mode instead of
plain DC readings. Same structure and function names as VoltageSweepFunctions.py.

How A-V mode works (6487 Reference Manual, Section 3, "Alternating voltage ohms mode")
-------------------------------------------------------------------------------------
The source alternates between 0 V (V-Zero) and a programmed level (V-High).
Readings from both phases go into separate buffers; the instrument then
subtracts V-Zero from V-High point by point (the "V-Delta" buffer). Background
currents that do not depend on the applied voltage cancel out, so

    R = V_high / (I_high - I_zero) = V_high / I_delta

Consequences for this module
----------------------------
* There is no continuous sweep. An "IV sweep" is one A-V run per V-High value.
* Autorange is NOT allowed (ARM gives error +852). A fixed range must be set.
  Allowed ranges: 20 nA, 2 uA, 200 uA, 20 mA (others are moved up to the nearest).
* While an A-V run is active, SOUR:VOLT, SOUR:VOLT:RANG, RANG, NPLC and
  TRAC:DATA? are locked out (error +850), so everything is configured BEFORE
  OHMS:AVOL:ARM, and the data is read AFTER the run has finished.
* A run takes 2 * phase_time * cycles seconds. The manual recommends sending
  nothing but INIT after ARM.
* The stored data are CURRENT DIFFERENCES (UNIT AMPS); resistance is computed here.

Author (original): Jonas I. Balsby
"""

import serial
import time
import numpy as np


# ---------------------------------------------------------------------------
# Low-level helpers
# ---------------------------------------------------------------------------

def _send(keithley, command):
    """Write one SCPI command (LF terminated)."""
    keithley.write((command + "\n").encode())


def _read_errors(keithley, max_errors=5):
    """Drain the instrument error queue (SYST:ERR?) and return the messages."""
    errors = []
    for _ in range(max_errors):
        _send(keithley, "SYST:ERR?")
        msg = keithley.read_until().decode(errors="replace").strip()
        if not msg or msg.startswith("0,") or msg.startswith("+0,"):
            break
        errors.append(msg)
    return errors


def _open_port(port, baudrate=9600, timeout=2):
    return serial.Serial(
        port=port,
        baudrate=baudrate,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=timeout,
    )


# ---------------------------------------------------------------------------
# Keithley Initialization
# ---------------------------------------------------------------------------

def initialize_keithley_with_zero_correction(port, baudrate=9600, timeout=2,
                                             VoltageRange=10, CurrentRange=2e-6,
                                             CurrentLimit=2.5e-3):
    """
    Connect, reset, zero-correct, and configure the 6487 for A-V ohms.

    Parameters
    ----------
    port : str
        COM port (e.g. "COM4").
    VoltageRange : float
        Voltage source range in volts (10, 50 or 500). Must cover the largest
        |V-High| you intend to use; it cannot be changed during an A-V run.
    CurrentRange : float
        FIXED current range in amps. Use 20e-9, 2e-6, 200e-6 or 20e-3 (the only
        ranges A-V mode accepts). It must not overflow at V-High.
    CurrentLimit : float
        Voltage source current limit (25e-6, 250e-6, 2.5e-3 or 25e-3 A).
        50 V and 500 V ranges max out at 2.5 mA.

    Returns
    -------
    serial.Serial or None
    """
    print(f"Initializing Keithley on {port}...")
    try:
        keithley = _open_port(port, baudrate, timeout)
        time.sleep(1)

        # --- Step 1: Reset ---
        _send(keithley, "*RST")
        _send(keithley, "*CLS")
        _send(keithley, "SYST:REM")
        _send(keithley, "TRAC:CLE")          # A-V arming fails with -225 if the buffer has readings

        # --- Step 2: Zero correction (sequence from manual, Section 3) ---
        print("Performing Zero Correction...")
        _send(keithley, 'SENS:FUNC "CURR"')
        _send(keithley, "SYST:ZCH ON")
        _send(keithley, "SENS:CURR:RANG 2E-9")
        time.sleep(1)
        _send(keithley, "INIT")
        time.sleep(1)
        _send(keithley, "SYST:ZCOR:STAT OFF")
        _send(keithley, "SYST:ZCOR:ACQ")
        _send(keithley, "SYST:ZCOR ON")
        print("Zero Correction complete.")

        # --- Step 3: Configure for A-V ohms ---
        # Fixed range (autorange is not permitted in A-V mode)
        _send(keithley, "SENS:CURR:RANG:AUTO OFF")
        _send(keithley, f"SENS:CURR:RANG {CurrentRange}")
        _send(keithley, "SYST:ZCH OFF")
        _send(keithley, f"SOUR:VOLT:RANG {VoltageRange}")
        _send(keithley, f"SOUR:VOLT:ILIM {CurrentLimit}")
        _send(keithley, "FORM:ELEM READ")      # buffer returns the reading only
        _send(keithley, "OHMS:AVOL:UNIT AMPS")  # store current differences
        _send(keithley, "OHMS:AVOL:CLE:AUTO ON")

        errors = _read_errors(keithley)
        if errors:
            print(f"Instrument reported errors during setup: {errors}")

        print("Keithley initialized and configured for A-V ohms.")
        return keithley

    except serial.SerialException as e:
        print(f"Error connecting to Keithley on {port}: {e}")
        print("Please check the COM port and ensure the device is connected.")
        return None


# ---------------------------------------------------------------------------
# Single A-V measurement
# ---------------------------------------------------------------------------

def read_current_and_resistance(keithley, voltage, phase_time=1.0, cycles=3,
                                one_shot=True, read_retries=5):
    """
    Run one A-V ohms measurement with V-High = `voltage`.

    Parameters
    ----------
    keithley : serial.Serial
        Port returned by initialize_keithley_with_zero_correction().
    voltage : float
        V-High in volts (-505..505). The source alternates between 0 V and this.
    phase_time : float
        Seconds spent in each phase (V-High and V-Zero). Must be long enough
        for the DUT current to settle (several RC time constants).
    cycles : int
        Number of V-High/V-Zero cycles (1..9999); results are averaged.
    one_shot : bool
        True: one reading per phase (at the end of the phase). False: continuous
        readings during each phase, giving many delta points (step response).
    read_retries : int
        Attempts to fetch the buffer once the run should be finished.

    Returns
    -------
    tuple[float, float]
        (delta_current, resistance), with resistance = voltage / delta_current.
        (NaN, NaN) on error.
    """
    response = ""
    try:
        # --- Configure everything BEFORE arming (locked afterwards) ---
        _send(keithley, "TRAC:CLE")
        _send(keithley, f"OHMS:AVOL:VOLT {voltage}")
        _send(keithley, f"OHMS:AVOL:TIME {phase_time}")
        _send(keithley, f"OHMS:AVOL:ONES {'ON' if one_shot else 'OFF'}")
        _send(keithley, f"OHMS:AVOL:CYCL {int(cycles)}")

        # -999 means too many points per phase for this TIME / integration rate
        _send(keithley, "OHMS:AVOL:POIN?")
        points = keithley.read_until().decode(errors="replace").strip()
        if points.startswith("-999") or points.startswith("-9.99"):
            print("Phase time is incompatible with the integration rate "
                  "(>1000 points per phase). Reduce phase_time or NPLC.")
            return float("nan"), float("nan")

        # --- Arm (source -> 0 V, operate ON) and start. Nothing but INIT after ARM. ---
        _send(keithley, "OHMS:AVOL:ARM")
        _send(keithley, "INIT")

        # --- Wait for the run: 2 phases per cycle ---
        time.sleep(2 * phase_time * cycles + 1.0)

        # --- Fetch V-Delta buffer; TRAC:DATA? is locked until the run ends ---
        values = []
        for _ in range(read_retries):
            _send(keithley, "TRAC:DATA?")
            response = keithley.read_until().decode(errors="replace").strip()
            if response:
                try:
                    values = [float(x.replace("A", "").strip())
                              for x in response.split(",") if x.strip()]
                    break
                except ValueError:
                    values = []
            time.sleep(max(1.0, phase_time))

        # Return source to 0 V / standby and release the instrument
        _send(keithley, "OHMS:AVOL:ABOR")

        # Drop overflow (+9.9E37) / NaN (+9.91E37) / compliance (-9.9E36) values
        values = [v for v in values if abs(v) < 1e35]
        if not values:
            print(f"No valid A-V data. Response: '{response}' "
                  f"Errors: {_read_errors(keithley)}")
            return float("nan"), float("nan")

        delta_current = float(np.mean(values))
        resistance = float("inf") if delta_current == 0 else voltage / delta_current
        return delta_current, resistance

    except (ValueError, IndexError, serial.SerialException) as e:
        print(f"Error during A-V measurement: {e}. Response: '{response}'")
        return float("nan"), float("nan")


def FixedVoltageMeasurement(voltage, phase_time=1.0, cycles=3, n_avg=1,
                            VoltageRange=10, CurrentRange=2e-6, port="COM4"):
    """
    A-V ohms measurement at one V-High, with optional repeat runs.

    `cycles` averages inside the instrument; `n_avg` repeats whole runs and
    averages them here.

    Returns
    -------
    tuple[float, float]
        (mean_resistance_ohms, mean_delta_current_amps); (nan, nan) if no valid run.
    """
    keithley = initialize_keithley_with_zero_correction(
        port, VoltageRange=VoltageRange, CurrentRange=CurrentRange)
    if keithley is None:
        return float("nan"), float("nan")

    currents, resistances = [], []
    for _ in range(n_avg):
        current, resistance = read_current_and_resistance(
            keithley, voltage, phase_time, cycles)
        if np.isfinite(current) and np.isfinite(resistance):
            currents.append(current)
            resistances.append(resistance)

    _send(keithley, "OHMS:AVOL:ABOR")
    keithley.close()

    if currents:
        return np.mean(resistances), np.mean(currents)
    return float("nan"), float("nan")


# ---------------------------------------------------------------------------
# IV "sweep" with A-V ohms
# ---------------------------------------------------------------------------

def VoltageSweep(start_voltage, end_voltage, voltage_step, VRange,
                 phase_time=1.0, cycles=3, CurrentRange=2e-6, port="COM4"):
    """
    I-V sweep where every point is a full A-V ohms run (V-High = sweep voltage).

    The current at each point is the background-corrected difference
    I(V) - I(0 V), so the fitted line goes through the origin by construction.
    Total time ~ n_points * (2 * phase_time * cycles + ~2 s).

    Parameters
    ----------
    start_voltage, end_voltage, voltage_step : float
        Sweep definition in volts.
    VRange : float
        Voltage source range (10, 50 or 500 V); must cover max |V|.
    phase_time : float
        Seconds per A-V phase (must allow the DUT to settle).
    cycles : int
        A-V cycles averaged per point.
    CurrentRange : float
        Fixed current range (20e-9, 2e-6, 200e-6 or 20e-3 A); must not overflow
        at the largest |V|/R.

    Returns
    -------
    tuple[np.ndarray, list[float|None], list[float|None]]
        (voltages, delta_currents, resistances).
    """
    keithley = initialize_keithley_with_zero_correction(
        port, VoltageRange=VRange, CurrentRange=CurrentRange)
    if keithley is None:
        return np.array([]), [], []

    voltages = np.arange(start_voltage, end_voltage + voltage_step, voltage_step)
    currents, resistances = [], []

    print("\n Keithley 6487 configured for A-V ohms. Starting IV sweep...\n")
    print(" Voltage (V)  |  Delta I (A)  |  Resistance (Ohm) ")
    print("------------------------------------------------")

    for voltage in voltages:
        if voltage == 0:
            # V-High of 0 V is meaningless in A-V mode (delta is 0 by definition)
            currents.append(0.0)
            resistances.append(float("inf"))
            print("   0.00 V   |  0.000000e+00 A  |  inf (skipped)")
            continue

        current, resistance = read_current_and_resistance(
            keithley, float(voltage), phase_time, cycles)

        if np.isfinite(current):
            currents.append(current)
            resistances.append(resistance)
            print(f"   {voltage:.2f} V   |  {current:.6e} A  |  {resistance:.2f} Ohm")
        else:
            print(f" Failed at {voltage:.2f} V")
            currents.append(None)
            resistances.append(None)

    _send(keithley, "OHMS:AVOL:ABOR")
    keithley.close()

    print("\n IV Measurement Complete.")
    return voltages, currents, resistances


# ---------------------------------------------------------------------------
# Data Fitting (unchanged)
# ---------------------------------------------------------------------------

def FitIVData(temp, voltages, currents, output_csv):
    """
    Fit I-V data with a linear model and append results to CSV.

    Each row: temperature, V, I, point resistance, fitted resistance, R^2.
    """
    import csv
    from scipy.stats import linregress

    if len(voltages) != len(currents):
        print(
            f"[Warning] Skipping temperature {temp}°C due to mismatched data lengths: "
            f"{len(voltages)} voltages vs {len(currents)} currents."
        )
        return None, None

    slope, _, r_value, _, _ = linregress(voltages, currents)

    fit_resistance = 1 / slope if slope != 0 else np.inf
    r_squared = r_value**2

    with open(output_csv, mode="a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        for v, i in zip(voltages, currents):
            point_resistance = v / i if i != 0 else np.inf
            writer.writerow([temp, v, i, point_resistance, fit_resistance, r_squared])

    if r_squared < 0.9:
        print(f"Warning: Low R² ({r_squared:.3f}) at {temp}°C.")

    return fit_resistance, r_squared
