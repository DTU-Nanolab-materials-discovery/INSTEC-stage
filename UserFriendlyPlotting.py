"""
UserFriendlyPlotting.py

User-friendly plotting script for measurement data.

This script provides an interactive interface for generating plots from various
types of measurement data. It automatically detects the measurement type,
validates input files, and generates appropriate visualizations.

Supports:
- Hall Effect measurements
- Voltage Sweep (VSweep) measurements  
- Light Filter measurements

Automatically:
1) Prompts for measurement type and base filename.
2) Checks if the data file exists in the Results directory.
3) Generates appropriate plots using PlotFunctions.
4) Saves plots to the Results directory.

Author: Jonas I. Balsby
"""

# =============================================================================
# IMPORTS
# =============================================================================

import os
import sys
from PlotFunctions import PlotHallMeasurements, plot_vsweep_iv_curves, plot_light_filter_measurements, plot_vsweep_iv_curves_merged

# =============================================================================
# INITIALIZATION
# =============================================================================

# Set working directory to script location for consistent relative file paths
os.chdir(os.path.dirname(os.path.abspath(sys.argv[0])))

# Ensure a Results directory exists alongside the Python files
results_dir = os.path.join(os.getcwd(), "Results")
os.makedirs(results_dir, exist_ok=True)

# =============================================================================
# UTILITY FUNCTIONS
# =============================================================================

def _prompt_required(text):
    """
    Prompt the user repeatedly until a non-empty input is provided.
    
    This function ensures that critical user inputs are not empty by repeatedly
    prompting until a valid response is received.

    Parameters
    ----------
    text : str
        The prompt text to display to the user.

    Returns
    -------
    str
        User input (guaranteed to be non-empty).
    """
    while True:
        value = input(text).strip()
        if value != "":
            return value
        print("Input is required. Please enter a value.")


def _normalize_basename(name):
    """
    Remove file extension from a filename if present.
    
    This utility function ensures that filenames are processed consistently
    regardless of whether the user includes file extensions.

    Parameters
    ----------
    name : str
        Original filename (may include extension).

    Returns
    -------
    str
        Base filename without extension.
    """
    base, _ = os.path.splitext(name)
    return base

# =============================================================================
# MAIN FUNCTION
# =============================================================================

def main():
    """
    Main user-friendly plotting workflow.
    
    This function orchestrates the entire plotting process by:
    1) Prompting for measurement type
    2) Validating input files
    3) Generating appropriate plots
    4) Providing user feedback
    """
    
    print("\nUser-Friendly Plotter\n----------------------")

    # -------------------------------------------------------------------------
    # Select measurement type
    # -------------------------------------------------------------------------
    mtype_raw = _prompt_required("Select measurement type (Hall/VSweep/LightFilter): ")
    mkey = mtype_raw.replace(" ", "").lower()
    type_map = {"hall": "Hall", "vsweep": "VSweep", "lightfilter": "LightFilter"}

    if mkey not in type_map:
        print("Invalid type. Choose 'Hall', 'VSweep', or 'LightFilter'.")
        sys.exit(1)

    mtype = type_map[mkey]

    # -------------------------------------------------------------------------
    # Generate plots based on measurement type
    # -------------------------------------------------------------------------
    if mtype == "Hall":
        # Hall measurement plotting
        fname_raw = _prompt_required("Enter base filename (without extension): ")
        base = _normalize_basename(fname_raw)
        data_file = os.path.join(results_dir, base + ".txt")
        
        if not os.path.exists(data_file):
            print(f"File not found: {data_file}")
            sys.exit(1)
            
        PlotHallMeasurements(data_file, output_base_name=os.path.join(results_dir, base))
        print(f"Hall plots saved to: {os.path.abspath(results_dir)}")

    elif mtype == "VSweep":
        # Voltage sweep measurement plotting
        # Ask first whether to merge two files
        merged_raw = input("Create merged IV plot (dark vs light) (y/N)? ").strip().lower()
        if merged_raw in ("y", "yes", "true", "1"):
            # Merged plot workflow
            dark_base = _normalize_basename(_prompt_required("Enter base filename for DARK dataset (without extension): "))
            light_base = _normalize_basename(_prompt_required("Enter base filename for LIGHT dataset (without extension): "))
            out_base = _normalize_basename(_prompt_required("Enter base filename for the MERGED output: "))
            
            dark_file = os.path.join(results_dir, dark_base + ".csv")
            light_file = os.path.join(results_dir, light_base + ".csv")
            
            if not os.path.exists(dark_file):
                print(f"File not found: {dark_file}")
                sys.exit(1)
            if not os.path.exists(light_file):
                print(f"File not found: {light_file}")
                sys.exit(1)
                
            plot_vsweep_iv_curves_merged(dark_file, light_file, output_base_name=os.path.join(results_dir, out_base))
            print(f"VSweep merged plots saved to: {os.path.abspath(results_dir)}")
        else:
            # Single-file workflow
            fname_raw = _prompt_required("Enter base filename (without extension): ")
            base = _normalize_basename(fname_raw)
            data_file = os.path.join(results_dir, base + ".csv")
            
            if not os.path.exists(data_file):
                print(f"File not found: {data_file}")
                sys.exit(1)
                
            plot_vsweep_iv_curves(data_file, output_base_name=os.path.join(results_dir, base))
        print(f"VSweep plots saved to: {os.path.abspath(results_dir)}")

    else:  # LightFilter
        # Light filter measurement plotting
        fname_raw = _prompt_required("Enter base filename (without extension): ")
        base = _normalize_basename(fname_raw)
        data_file = os.path.join(results_dir, base + ".csv")
        
        if not os.path.exists(data_file):
            print(f"File not found: {data_file}")
            sys.exit(1)
            
        # Ask if this LightFilter dataset is an OD filter measurement
        is_od_raw = input("Is this an OD filter dataset (y/N)? ").strip().lower()
        is_od = is_od_raw in ("y", "yes", "true", "1")
        
        plot_light_filter_measurements(
            data_file,
            output_base_name=os.path.join(results_dir, base),
            is_od=is_od,
        )
        print(f"LightFilter plots saved to: {os.path.abspath(results_dir)}")

# =============================================================================
# ENTRY POINT
# =============================================================================

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"An error occurred while plotting: {exc}")
        raise
