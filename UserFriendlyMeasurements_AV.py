"""
UserFriendlyMeasurements.py

Automated temperature-dependent measurement runner for the Instec MK2000B controller.
Supports Hall, voltage sweep, A-V ohms sweep, and light filter measurements with temperature ramping,
stabilization, and data logging.

Supported measurement types:
- Hall Effect: Hall coefficient and carrier concentration (Lakeshore FastHall)
- Voltage Sweep: I–V characteristics with resistance fitting
- AVSweep: I–V sweep using the Keithley 6487 alternating-voltage (A-V) ohms mode
  (background-corrected current differences; one A-V run per voltage point)
- ODFilter: Photoresponse under 12-position optical filters
- ColorFilter: Photoresponse under 6-position optical filters

Usage:
1) Set 'measurement_type' to "Hall", "VSweep", "AVSweep", "ODFilter", or "ColorFilter".
2) Configure temperature range, ramp rates, and measurement parameters below.
3) Verify hardware connections and COM ports.
4) Run the script; it handles temperature control and data collection.

Output files:
- Hall: HallMeasurementData.txt
- VSweep: VSweepData.csv
- AVSweep: AVSweepData.csv
- ODFilter: ODFilterData.csv
- ColorFilter: ColorFilterData.csv

Dependencies:
- instec, HallMeasurementFunctions, PlotFunctions, VoltageSweepFunctions, VoltageSweepFunctions_AV, LightFilterFunctions

Author: Jonas I. Balsby
"""

# =============================================================================
# IMPORTS
# =============================================================================

# Standard library imports
import time
import os
import sys
import csv

# Third-party imports
import instec
from instec import system_status

# Local measurement function imports
from HallMeasurementFunctions import RunHallMeasurement, FullStop
from PlotFunctions import PlotHallMeasurements, plot_vsweep_iv_curves, plot_light_filter_measurements
from VoltageSweepFunctions import VoltageSweep, FitIVData, initialize_keithley_with_zero_correction
from VoltageSweepFunctions_AV import VoltageSweep as AVVoltageSweep
from LightFilterFunctions import LightFilterMeasurement

# =============================================================================
# INITIALIZATION
# =============================================================================

# Set working directory to the script's location for consistent file paths
os.chdir(os.path.dirname(os.path.abspath(sys.argv[0])))

# Ensure a Results directory exists alongside the Python files
results_dir = os.path.join(os.getcwd(), "Results")
os.makedirs(results_dir, exist_ok=True)

# =============================================================================
# USER CONFIGURATION PARAMETERS
# =============================================================================

# -------------------------------------------------------------------------
# PROMPT UTILITIES
# -------------------------------------------------------------------------

def _prompt_required(text):
    """
    Prompt the user for required input until a non-empty value is entered.
    
    Parameters
    ----------
    text : str
        The prompt text to display to the user.
        
    Returns
    -------
    str
        The user's input (guaranteed to be non-empty).
    """
    while True:
        value = input(text).strip()
        if value != "":
            return value
        print("Input is required. Please enter a value.")


def _prompt_with_default(text, cast_func, default_value):
    """
    Prompt the user for input with a default value.
    Converts input using cast_func; returns default if input is empty.
    
    Parameters
    ----------
    text : str
        The prompt text to display to the user.
    cast_func : callable
        Function to convert the input string to the desired type.
    default_value : any
        The default value to return if input is empty.
        
    Returns
    -------
    any
        The converted user input or the default value.
    """
    prompt_text = f"{text} [{default_value}]: "
    while True:
        raw = input(prompt_text).strip()
        if raw == "":
            return default_value
        try:
            return cast_func(raw)
        except Exception:
            print("Invalid input. Please try again.")

# -------------------------------------------------------------------------
# MEASUREMENT TYPE SELECTION
# -------------------------------------------------------------------------

# Get measurement type from user
_measurement_type_raw = _prompt_required("Select measurement type (Hall/VSweep/AVSweep/ODFilter/ColorFilter): ")

# Map user input to internal measurement type
_measurement_type_map = {
    "hall": "Hall",
    "vsweep": "VSweep",
    "avsweep": "AVSweep",
    "odfilter": "ODFilter",
    "colorfilter": "ColorFilter"
}

# Validate and convert measurement type
measurement_type_key = _measurement_type_raw.replace(" ", "").lower()
if measurement_type_key not in _measurement_type_map:
    raise ValueError("Invalid measurement type. Choose 'Hall', 'VSweep', 'AVSweep', 'ODFilter', or 'ColorFilter'.")
measurement_type = _measurement_type_map[measurement_type_key]

# Get output filename from user
FileName = _prompt_required("Enter output base filename (no extension): ")
FileName, _ = os.path.splitext(FileName)  # Ensure no extension is included


# -------------------------------------------------------------------------
# TEMPERATURE CONTROL PARAMETERS
# -------------------------------------------------------------------------

# Basic temperature sweep parameters
start_temp = _prompt_with_default("Start temperature (°C), default:", int, 25)
end_temp = _prompt_with_default("End temperature (°C), default:", int, 35)
step_size = _prompt_with_default("Temperature step (°C), default:", int, 10)

# Temperature control parameters
RT = _prompt_with_default("Ramp rate (°C/min), default:", int, 10)
tolerance = _prompt_with_default("Temperature tolerance (±°C), default:", float, 0.5)
max_wait_time = _prompt_with_default("Max wait time for target temperature (s), default:", int, 1000)
stabilization_wait = _prompt_with_default("Sample temperature stabilization time (s), default:", int, 30)

# Bidirectional sweep option
_bidir_raw = _prompt_with_default("Enable bidirectional temperature sweep? (y/N), default:", str, "n")
bidirectional_sweep = str(_bidir_raw).strip().lower() in ("y", "yes", "true", "1")

# -------------------------------------------------------------------------
# CONDITIONAL MEASUREMENT PARAMETERS
# -------------------------------------------------------------------------

if measurement_type in ("VSweep", "AVSweep"):
    # Voltage sweep parameters
    start_voltage = _prompt_with_default("Start voltage (V), default:", float, -10)
    end_voltage = _prompt_with_default("End voltage (V), default:", float, 10)
    voltage_step = _prompt_with_default("Voltage step (V), default:", float, 1)

    # Auto-select voltage range based on sweep span
    max_abs_voltage = max(abs(start_voltage), abs(end_voltage))
    _allowed_ranges = [10, 50, 500]
    voltage_range = next((r for r in _allowed_ranges if r >= max_abs_voltage), _allowed_ranges[-1])
    
    if max_abs_voltage > 500:
        print("Warning: Requested voltage span exceeds 500 V range. Using 500 V, which may be insufficient.")
    print(f"Auto-selected voltage range: {voltage_range} V")

    if measurement_type == "AVSweep":
        # A-V ohms parameters (source alternates between 0 V and each sweep voltage)
        _allowed_current_ranges = [20e-9, 2e-6, 200e-6, 20e-3]

        def _cast_current_range(raw):
            value = float(raw)
            if not any(abs(value - r) < 1e-12 for r in _allowed_current_ranges):
                raise ValueError("Not an allowed A-V current range")
            return value

        print("A-V mode needs a FIXED current range (no autorange). Allowed: 20e-9, 2e-6, 200e-6, 20e-3 A.")
        av_current_range = _prompt_with_default("Current range (A), default:", _cast_current_range, 2e-6)
        av_phase_time = _prompt_with_default("Time per A-V phase (s), must allow settling, default:", float, 1.0)
        av_cycles = _prompt_with_default("A-V cycles averaged per voltage point, default:", int, 3)
        print("Note: each voltage point takes about "
              "2 x phase time x cycles seconds.")

elif measurement_type == "Hall":
    # Hall effect measurement parameters
    hall_max_voltage = _prompt_with_default("Hall max voltage (V), default:", float, 10)
    hall_min_r_squared_contact = _prompt_with_default("Min R^2 contact, default:", float, 0.9)
    hall_sample_thickness = _prompt_with_default("Sample thickness (m), default:", float, 200*10**(-9))
    hall_magnetic_field = _prompt_with_default("Magnetic field (T), positive with south pole upwards, default:", float, 0.5)

elif measurement_type in ("ODFilter", "ColorFilter"):
    # Light filter measurement parameters
    light_filter_sampling_interval = _prompt_with_default("Sampling interval (s), default:", float, 0.01)
    light_filter_fixed_voltage = _prompt_with_default("Fixed voltage for resistance (V), default:", float, 0.01)
    light_filter_time_per_filter = _prompt_with_default("Time per filter (s), default:", int, 15)
    light_filter_final_delay_time = _prompt_with_default("Delay before final measurement (s), default:", int, 1)
    light_filter_final_filter_time = _prompt_with_default("Final filter duration (s), default:", int, 30)

    # Auto-select voltage range based on fixed voltage
    _allowed_ranges = [10, 50, 500]
    voltage_range = next((r for r in _allowed_ranges if r >= light_filter_fixed_voltage), _allowed_ranges[-1])
    
    if light_filter_fixed_voltage > 500:
        print("Warning: Requested voltage span exceeds 500 V range. Using 500 V, which may be insufficient.")
    print(f"Auto-selected voltage range: {voltage_range} V")

# =============================================================================
# HARDWARE CONNECTION AND INITIALIZATION
# =============================================================================

# Final user confirmation before starting measurements
while True:
    _resp = input("\nPress Enter to start measurements, or type 'c' to cancel: ").strip().lower()
    if _resp == "":
        break
    if _resp == "c":
        print("Measurement run cancelled by user before starting.")
        sys.exit(0)
    print("Invalid input. Press Enter to start, or 'c' to cancel.")

# Connect to Instec MK2000B temperature controller
print("Connecting to temperature controller...")
controller = instec.MK2000B(instec.mode.USB, baudrate=38400, port='COM3')
controller.connect()

# Determine temperature step direction (heating or cooling)
step = step_size if start_temp < end_temp else -step_size

# =============================================================================
# DATA FILE SETUP
# =============================================================================

if measurement_type == "Hall":
    # Hall effect measurement data file (text format)
    Results = os.path.join(results_dir, FileName + ".txt")
    open(Results, "w").close()  # Clear existing file

elif measurement_type in ("VSweep", "AVSweep"):
    # Voltage sweep data file (CSV format). Same columns for both sweep types so the
    # existing plotting works; for AVSweep "Current (A)" is the A-V current difference.
    csv_file = os.path.join(results_dir, FileName + ".csv")
    with open(csv_file, mode="w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["Temperature (°C)", "Voltage (V)", "Current (A)", "Resistance (Ω)", "Fit Resistance (Ω)", "R²"])

elif measurement_type in ("ODFilter", "ColorFilter"):
    # Light filter measurement data file (CSV format)
    ResultsFile = os.path.join(results_dir, FileName + ".csv")
    with open(ResultsFile, mode="w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["Time (s)", "Filter", "Voltage (V)", "Current (A)", "Resistance (Ω)", "Temp (°C)"])

else:
    raise ValueError("Invalid measurement type. Choose 'Hall', 'VSweep', 'AVSweep', 'ODFilter', or 'ColorFilter'.")

# =============================================================================
# MEASUREMENT FUNCTION
# =============================================================================

def perform_measurement_at_temperature(temp):
    """
    Perform full temperature sequence and execute the chosen measurement.
    
    This function handles the complete temperature control and measurement process:
    1) Ramp to target temperature
    2) Wait for stabilization
    3) Equilibrate sample
    4) Run selected measurement
    
    Parameters
    ----------
    temp : float
        Target temperature in °C.
        
    Returns
    -------
    bool
        True if measurement completed successfully, False otherwise.
    """
    print(f"\n--- Target temperature: {temp}°C ---")

    # STEP 1: TEMPERATURE RAMPING
    if temp < 15:
        controller.hold(temp)
    else:
        controller.ramp(temp, RT)

    # STEP 2: RAMP COMPLETION MONITORING
    start_time = time.time()
    while True:
        status = controller.get_runtime_information()
        measured_temp = status[1]

        if status[7] != system_status.RAMP:
            controller.hold(temp)
            break

        if time.time() - start_time > max_wait_time:
            controller.hold(temp)
            break

        time.sleep(5)

    # STEP 3: TEMPERATURE STABILIZATION
    start_time = time.time()
    while True:
        status = controller.get_runtime_information()
        measured_temp = status[1]

        # Check if temperature is within tolerance range
        if abs(measured_temp - temp) <= tolerance:
            print(f"Waiting {stabilization_wait} seconds for stabilization of sample temp.")
            time.sleep(stabilization_wait)
            status = controller.get_runtime_information()
            measured_temp = status[1]

            if abs(measured_temp - temp) <= tolerance:
                print(f"Stabilized at {measured_temp:.2f}°C (target: {temp}°C).")
                break
            else:
                print(f"Temperature entered range but was not stable after {stabilization_wait}s (current: {measured_temp:.2f}°C). Continuing to wait...")

        # Timeout condition
        if time.time() - start_time > max_wait_time:
            print(f"Stabilization timeout. Current temp: {measured_temp:.2f}°C. Proceeding.")
            break

        time.sleep(5)

    # STEP 4: MEASUREMENT EXECUTION
    controller.hold(temp)  # Ensure hold mode

    if measurement_type == "Hall":
        # Hall measurement
        with open(Results, "a") as f:
            f.write(f"\nTemperature: {temp}°C\n")

        print(f"Starting Hall measurement at {temp}°C.")
        RunHallMeasurement(
            MaxVoltage=hall_max_voltage,
            MinRSquaredContact=hall_min_r_squared_contact,
            SampleThickness=hall_sample_thickness,
            MagneticField=hall_magnetic_field,
            ResultsFile=Results
        )
        print("Hall measurement completed.")

    elif measurement_type == "VSweep":
        # Voltage sweep
        print(f"Starting voltage sweep at {temp}°C.")
        initialize_keithley_with_zero_correction("COM4")
        voltages, currents, _ = VoltageSweep(start_voltage, end_voltage, voltage_step, voltage_range)

        # Fit I-V data
        print("Fitting data before continuing.")
        fit_resistance, _ = FitIVData(temp, voltages, currents, csv_file)
        if fit_resistance is None:
            return False

    elif measurement_type == "AVSweep":
        # A-V ohms sweep (the AV module opens/configures the Keithley itself)
        print(f"Starting A-V ohms sweep at {temp}°C.")
        voltages, currents, _ = AVVoltageSweep(
            start_voltage, end_voltage, voltage_step, voltage_range,
            phase_time=av_phase_time,
            cycles=av_cycles,
            CurrentRange=av_current_range
        )

        # Drop failed points (None) before fitting
        valid = [(v, i) for v, i in zip(voltages, currents) if i is not None]
        if len(valid) < 2:
            print("Too few valid A-V points to fit.")
            return False
        voltages, currents = zip(*valid)

        print("Fitting data before continuing.")
        fit_resistance, _ = FitIVData(temp, list(voltages), list(currents), csv_file)
        if fit_resistance is None:
            return False

    elif measurement_type in ("ODFilter", "ColorFilter"):
        # Light filter measurement
        print(f"Starting {measurement_type} measurement at {temp}°C.")
        LightFilterMeasurement(
            ResultsFile,
            light_filter_final_delay_time,
            light_filter_final_filter_time,
            light_filter_fixed_voltage,
            light_filter_time_per_filter,
            light_filter_sampling_interval,
            temp,
            FilterType=measurement_type,
            VoltageRange=voltage_range
        )
        print(f"{measurement_type} measurement completed.")

    return True

# =============================================================================
# MAIN MEASUREMENT EXECUTION
# =============================================================================

if start_temp == end_temp:
    # Single temperature measurement
    print(f"Performing single measurement at {start_temp}°C.")
    perform_measurement_at_temperature(start_temp)
else:
    # Multi-temperature sweep
    forward_sequence = list(range(start_temp, end_temp + (step if step > 0 else -step), step))
    
    if bidirectional_sweep:
        print(f"Performing bidirectional measurements from {start_temp}°C to {end_temp}°C and back in {step_size}°C steps.")
        backward_sequence = list(reversed(forward_sequence[:-1]))
        temperature_sequence = forward_sequence + backward_sequence
    else:
        print(f"Performing measurements from {start_temp}°C to {end_temp}°C in {step_size}°C steps.")
        temperature_sequence = forward_sequence

    # Execute measurements at each temperature
    for temp in temperature_sequence:
        perform_measurement_at_temperature(temp)

# =============================================================================
# CLEANUP AND DATA VISUALIZATION
# =============================================================================

# Disconnect from temperature controller
print("Disconnecting from temperature controller...")
controller.stop()
controller.disconnect()

# Generate plots based on measurement type
print("Generating plots...")
if measurement_type == "Hall":
    PlotHallMeasurements(Results, output_base_name=os.path.join(results_dir, FileName))
    FullStop()

elif measurement_type in ("VSweep", "AVSweep"):
    plot_vsweep_iv_curves(csv_file, output_base_name=os.path.join(results_dir, FileName))

elif measurement_type in ("ODFilter", "ColorFilter"):
    plot_light_filter_measurements(
        ResultsFile,
        output_base_name=os.path.join(results_dir, FileName),
        is_od=(measurement_type == "ODFilter")
    )

# Completion message
print(f"\nMeasurements complete. Data saved to: {results_dir}")
