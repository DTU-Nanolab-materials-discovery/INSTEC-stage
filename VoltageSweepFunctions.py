"""
VoltageSweepFunctions.py

Helper utilities for Keithley 6487 picoammeter control and voltage sweep measurements.

This module provides comprehensive functionality for:
- Initializing a Keithley 6487 with zero correction
- Performing fixed-voltage measurements
- Running I–V sweeps with automatic range selection
- Fitting I–V data with linear regression

The module focuses on serial control and basic analysis, and is intended
to be imported by measurement scripts for automated data collection.

Key Features:
- Automatic zero correction for improved accuracy
- Robust error handling and overflow detection
- CSV data logging with fit parameters
- Configurable voltage ranges and measurement parameters

Author: Jonas I. Balsby
"""

import serial
import time
import numpy as np


# ---------------------------------------------------------------------------
# Keithley Initialization
# ---------------------------------------------------------------------------

def initialize_keithley_with_zero_correction(port, baudrate=9600, timeout=2, VoltageRange=10):
    """
    Connects to the Keithley, resets it, performs a zero correction,
    and configures it for current measurement with a voltage source.
    
    This function performs a complete initialization sequence including:
    1) Serial connection establishment
    2) Device reset and remote mode activation
    3) Zero correction for improved accuracy
    4) Configuration for current measurement with voltage source

    Parameters
    ----------
    port : str
        The COM port of the Keithley (e.g., "COM4").
    baudrate : int, optional
        The baud rate for the serial connection. Default is 9600.
    timeout : int, optional
        The serial connection timeout in seconds. Default is 2.
    VoltageRange : int, optional
        The voltage range in volts for the fixed-voltage measurement. Default is 10.
        
    Returns
    -------
    serial.Serial or None
        The initialized serial object for the Keithley, or None if connection failed.
    """
    print(f"Initializing Keithley on {port}...")
    try:
        # Open Serial Connection
        keithley = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout
        )
        time.sleep(1)  # Allow connection to establish

        # --- Step 1: Reset Keithley ---
        keithley.write(b'*RST\n')      # Reset to factory defaults
        keithley.write(b'*CLS\n')      # Clear status registers
        keithley.write(b'SYST:REM\n')  # Enable Remote Mode

        # --- Step 2: Perform Zero Correction ---
        print("Performing Zero Correction...")
        keithley.write(b'SYST:ZCH ON\n')        # Enable Zero Check (disconnect input)
        keithley.write(b'SENS:CURR:RANG 2E-9\n')  # Low current range for offset measurement
        time.sleep(1)
        keithley.write(b'INIT\n')                # Trigger zero reading
        time.sleep(1)
        keithley.write(b'SYST:ZCOR:ACQ\n')       # Acquire zero correction value
        keithley.write(b'SYST:ZCOR ON\n')        # Enable zero correction
        keithley.write(b'SYST:ZCH OFF\n')        # Disable Zero Check (reconnect input)
        print("Zero Correction complete.")

        # --- Step 3: Configure for Measurement ---
        keithley.write(b'SENS:FUNC "CURR"\n')        # Measure current
        keithley.write(b"SENS:CURR:RANG:AUTO ON\n")  # Auto-range for current
        keithley.write(b"SENS:CURR:PROT 1E-2\n")     # Compliance limit (10 mA)
        keithley.write(b'SOUR:VOLT:STAT ON\n')       # Enable voltage source
        keithley.write(b'TRIG:SOUR IMM\n')           # Immediate trigger
        keithley.write(f"SOUR:VOLT:RANG {VoltageRange}\n".encode())
        print("Keithley initialized and configured successfully.")
        return keithley

    except serial.SerialException as e:
        print(f"Error connecting to Keithley on {port}: {e}")
        print("Please check the COM port and ensure the device is connected.")
        return None


# ---------------------------------------------------------------------------
# Single Measurement Functions
# ---------------------------------------------------------------------------

def read_current_and_resistance(keithley, voltage, delay=0.1):
    """
    Sets a voltage, reads the resulting current, and calculates resistance.
    
    This function performs a single voltage-current measurement and calculates
    the resistance using Ohm's law. It includes robust error handling for
    overflow conditions and communication errors.

    Parameters
    ----------
    keithley : serial.Serial
        Active serial object for the Keithley.
    voltage : float
        Voltage to apply in volts.
    delay : float, optional
        Short delay to allow voltage to stabilize before reading. Default is 0.1 s.

    Returns
    -------
    tuple[float, float]
        (current, resistance). Returns (NaN, NaN) on error.
    """
    try:
        # Set the desired voltage
        keithley.write(f"SOUR:VOLT {voltage}\n".encode())
        time.sleep(delay)

        # Trigger and read measurement
        keithley.write(b'READ?\n')
        response = keithley.read_until().decode().strip()

        # Parse response: '+1.234567E-09A,+1.234567E+01V,+1.234567E+03S'
        current_str = response.split(',')[0].replace("A", "").strip()
        current = float(current_str)

        # Handle overflow (very large number indicates error)
        if current > 1E35:
            return float('nan'), float('nan')

        # Ohm's Law (R = V / I)
        resistance = float('inf') if current == 0 else voltage / current
        return current, resistance

    except (ValueError, IndexError, serial.SerialException) as e:
        print(f"Error during measurement: {e}. Response: '{response}'")
        return float('nan'), float('nan')


def FixedVoltageMeasurement(voltage, delay=0.01, n_avg=1, VoltageRange=10):
    """
    Measure current and resistance at a fixed voltage with optional averaging.
    
    This function performs a complete measurement cycle including Keithley
    initialization, measurement execution, and cleanup. It supports averaging
    multiple readings for improved accuracy.

    Parameters
    ----------
    voltage : float
        Voltage in volts to apply.
    delay : float, optional
        Settling delay in seconds before reading current. Default is 0.01 s.
    n_avg : int, optional
        Number of repeated readings to average. Default is 1.
    VoltageRange : int, optional
        Voltage range in volts for the fixed-voltage measurement. Default is 10.
        
    Returns
    -------
    tuple[float, float]
        (mean_resistance_ohms, mean_current_amps).
        Returns (nan, nan) if no valid readings.
    """
    keithley = initialize_keithley_with_zero_correction("COM4", VoltageRange=VoltageRange)

    currents = []
    resistances = []

    for _ in range(n_avg):
        current, resistance = read_current_and_resistance(keithley, voltage, delay)
        if np.isfinite(current) and np.isfinite(resistance):
            currents.append(current)
            resistances.append(resistance)

    # Safely disable source and close connection
    keithley.write(b'SOUR:VOLT:STAT OFF\n')
    keithley.close()

    if currents and resistances:
        return np.mean(resistances), np.mean(currents)
    else:
        return float("nan"), float("nan")


# ---------------------------------------------------------------------------
# IV Sweep
# ---------------------------------------------------------------------------

def VoltageSweep(start_voltage, end_voltage, voltage_step, VRange):
    """
    Run an I–V sweep using a Keithley 6487 and return V, I, and R arrays.

    Parameters
    ----------
    start_voltage : float
        Starting voltage (V).
    end_voltage : float
        Ending voltage (V).
    voltage_step : float
        Voltage increment (V).
    VRange : float
        Voltage source range (V).

    Returns
    -------
    tuple[np.ndarray, list[float], list[float]]
        (voltages, currents, resistances).
    """
    # Open Serial Connection
    keithley = serial.Serial(
        port="COM4",  # Adjust if needed
        baudrate=9600,
        bytesize=serial.EIGHTBITS,
        parity=serial.PARITY_NONE,
        stopbits=serial.STOPBITS_ONE,
        timeout=2
    )
    time.sleep(1)

    # --- Step 1: Reset and configure Keithley ---
    keithley.write(b'*RST\n')
    keithley.write(b'*CLS\n')
    keithley.write(b'SYST:REM\n')
    keithley.write(b'SYST:ZCH OFF\n')
    keithley.write(b'SYST:ZCOR OFF\n')
    keithley.write(b'SENS:FUNC "CURR"\n')
    keithley.write(b"SENS:CURR:RANG:AUTO ON\n")
    keithley.write(b"SENS:CURR:PROT 1E-2\n")
    keithley.write(b'SOUR:VOLT:STAT ON\n')
    keithley.write(b'TRIG:SOUR IMM\n')
    keithley.write(f"SOUR:VOLT:RANG {VRange}\n".encode())

    # Voltage sweep range
    voltages = np.arange(start_voltage, end_voltage + voltage_step, voltage_step)
    currents = []
    resistances = []

    print("\n Keithley 6487 Configured. Starting IV Sweep...\n")
    print(" Voltage (V)  |  Current (I)  |  Resistance (Ω) ")
    print("------------------------------------------------")

    for voltage in voltages:
        keithley.write(f"SOUR:VOLT {voltage}\n".encode())
        time.sleep(0.5)

        # --- Step 2: Trigger and read measurement ---
        keithley.write(b'INIT\n')
        time.sleep(0.5)
        keithley.write(b'READ?\n')
        time.sleep(0.5)

        response = keithley.read_until().decode().strip()
        current_value = response.split(",")[0].replace("A", "").strip()

        try:
            current_float = float(current_value)

            if current_float > 1E35:  # Overflow check
                print(f" Overflow at {voltage:.2f} V")
                currents.append(None)
                resistances.append(None)
            else:
                resistance = voltage / current_float if current_float != 0 else float("inf")
                currents.append(current_float)
                resistances.append(resistance)
                print(f"   {voltage:.2f} V   |  {current_float:.6e} A  |  {resistance:.2f} Ω")

        except ValueError:
            print(f" Error parsing response: {response}")

    # --- Step 3: Turn off source and close connection ---
    keithley.write(b'SOUR:VOLT:STAT OFF\n')
    keithley.close()

    print("\n IV Measurement Complete.")
    return voltages, currents, resistances


# ---------------------------------------------------------------------------
# Data Fitting
# ---------------------------------------------------------------------------

def FitIVData(temp, voltages, currents, output_csv):
    """
    Fit I–V data with a linear model and append results to CSV.

    Each row: temperature, V, I, point resistance, fitted resistance, R².

    Parameters
    ----------
    temp : float
        Temperature in °C.
    voltages : list[float]
        Voltage data (V).
    currents : list[float]
        Current data (A).
    output_csv : str
        Path to CSV file (append mode).
    """
    import csv
    from scipy.stats import linregress

    # Check input lengths
    if len(voltages) != len(currents):
        print(
            f"[Warning] Skipping temperature {temp}°C due to mismatched data lengths: "
            f"{len(voltages)} voltages vs {len(currents)} currents."
        )
        return None, None

    # Linear regression: I = slope * V + intercept
    slope, _, r_value, _, _ = linregress(voltages, currents)

    fit_resistance = 1 / slope if slope != 0 else np.inf
    r_squared = r_value**2

    # Write results to CSV
    with open(output_csv, mode="a", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        for v, i in zip(voltages, currents):
            point_resistance = v / i if i != 0 else np.inf
            writer.writerow([temp, v, i, point_resistance, fit_resistance, r_squared])

    # Warn if fit quality is poor
    if r_squared < 0.9:
        print(f"Warning: Low R² ({r_squared:.3f}) at {temp}°C.")

    return fit_resistance, r_squared
