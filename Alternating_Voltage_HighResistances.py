# ---------------------------------------------------------------------------
# Alternating Voltage Ohms Measurement
# ---------------------------------------------------------------------------

def _query_keithley(keithley, command):
    """
    Send a SCPI query and return the response as a string.
    """
    keithley.reset_input_buffer()
    keithley.write((command + "\n").encode())

    response = keithley.read_until().decode().strip()

    return response


def _parse_av_ohms_trace(response):
    """
    Parse resistance values returned by TRAC:DATA?.

    Parameters
    ----------
    response : str
        Raw response from the Keithley.

    Returns
    -------
    np.ndarray
        Array containing successfully parsed numerical values.

    Notes
    -----
    The exact TRAC:DATA? format should be verified on your instrument.
    This parser accepts comma-separated values with optional OHM labels.
    """

    values = []

    for item in response.split(","):

        cleaned = (
            item.strip()
            .replace("OHMS", "")
            .replace("OHM", "")
            .replace("\r", "")
            .replace("\n", "")
        )

        try:
            value = float(cleaned)

            # Keithley overflow values are extremely large.
            if abs(value) < 1e35:
                values.append(value)

        except ValueError:
            print(
                f"[Warning] Could not parse trace element: {repr(item)}"
            )

    return np.asarray(values, dtype=float)


def FixedAVOhmsMeasurement(
    voltage=5,
    current_range=2e-9,
    time_interval=10,
    cycles=5,
    port="COM4",
    baudrate=9600,
    timeout=2
):
    """
    Perform a Keithley 6487 built-in Alternating Voltage Ohms measurement.

    The Keithley internally performs the alternating-voltage sequence,
    calculates resistance, and stores the measurements in its trace buffer.

    Parameters
    ----------
    voltage : float, optional
        A-V Ohms source voltage in volts.
        Default is 5 V.

    current_range : float, optional
        Picoammeter current range in amperes.
        Default is 2e-9 A (2 nA range).

    time_interval : float, optional
        A-V Ohms time parameter in seconds.
        Default is 10 s.

    cycles : int, optional
        Number of alternating voltage cycles.
        Default is 5.

    port : str, optional
        Serial port, e.g. "COM4".

    baudrate : int, optional
        Serial communication baud rate.
        Default is 9600.

    timeout : float, optional
        Normal serial timeout.
        Default is 2 seconds.

    Returns
    -------
    tuple
        (
            mean_resistance,
            std_resistance,
            resistance_values
        )

        mean_resistance : float
            Mean A-V resistance.

        std_resistance : float
            Standard deviation between measurements.

        resistance_values : np.ndarray
            Individual resistance readings returned by the trace buffer.
    """

    print("\n--------------------------------------")
    print("A-V Ohms Measurement")
    print("--------------------------------------")

    keithley = None

    try:

        # ---------------------------------------------------------------
        # 1. Open serial connection
        # ---------------------------------------------------------------

        print(f"Connecting to {port}...")

        keithley = serial.Serial(
            port=port,
            baudrate=baudrate,
            bytesize=serial.EIGHTBITS,
            parity=serial.PARITY_NONE,
            stopbits=serial.STOPBITS_ONE,
            timeout=timeout
        )

        time.sleep(1)

        # ---------------------------------------------------------------
        # 2. Reset instrument
        # ---------------------------------------------------------------

        keithley.write(b"*RST\n")
        keithley.write(b"*CLS\n")
        keithley.write(b"SYST:REM\n")

        time.sleep(0.5)

        # ---------------------------------------------------------------
        # 3. Configure A-V Ohms
        # ---------------------------------------------------------------

        keithley.write(b"TRAC:CLE\n")

        # Current measurement range
        keithley.write(
            f"RANG {current_range}\n".encode()
        )

        # Alternating voltage magnitude
        keithley.write(
            f"OHMS:AVOL:VOLT {voltage}\n".encode()
        )

        # Continuous/cyclic A-V operation
        keithley.write(
            b"OHMS:AVOL:ONES OFF\n"
        )

        # Automatically clear buffer before measurement
        keithley.write(
            b"OHMS:AVOL:CLE:AUTO ON\n"
        )

        # A-V timing parameter
        keithley.write(
            f"OHMS:AVOL:TIME {time_interval}\n".encode()
        )

        # Number of cycles
        keithley.write(
            f"OHMS:AVOL:CYCL {cycles}\n".encode()
        )

        # Return resistance
        keithley.write(
            b"OHMS:AVOL:UNIT OHMS\n"
        )

        # Disable zero check so input is connected
        keithley.write(
            b"SYST:ZCH OFF\n"
        )

        print("\nConfiguration:")
        print(f"  Voltage       : {voltage} V")
        print(f"  Current range : {current_range:.3e} A")
        print(f"  Time          : {time_interval} s")
        print(f"  Cycles        : {cycles}")

        # ---------------------------------------------------------------
        # 4. Arm A-V Ohms
        # ---------------------------------------------------------------

        print("\nArming A-V Ohms...")

        keithley.write(
            b"OHMS:AVOL:ARM\n"
        )

        # ---------------------------------------------------------------
        # 5. Start measurement
        # ---------------------------------------------------------------

        print("Starting measurement...")

        keithley.write(
            b"INIT\n"
        )

        # ---------------------------------------------------------------
        # 6. Wait for acquisition
        # ---------------------------------------------------------------

        #
        # FIRST IMPLEMENTATION:
        #
        # We deliberately give the Keithley plenty of time.
        #
        # Later this can be replaced by status-register polling,
        # which is preferable for long automated measurements.
        #

        estimated_time = time_interval * cycles

        safety_margin = 5

        wait_time = estimated_time + safety_margin

        print(
            f"Waiting approximately {wait_time:.1f} s "
            f"for acquisition..."
        )

        time.sleep(wait_time)

        # ---------------------------------------------------------------
        # 7. Retrieve trace data
        # ---------------------------------------------------------------

        print("Retrieving A-V Ohms trace...")

        # Give serial transfer more time than usual
        keithley.timeout = 10

        response = _query_keithley(
            keithley,
            "TRAC:DATA?"
        )

        print("\nRaw Keithley response:")
        print(repr(response))

        # ---------------------------------------------------------------
        # 8. Parse returned data
        # ---------------------------------------------------------------

        resistance_values = _parse_av_ohms_trace(response)

        if len(resistance_values) == 0:

            print(
                "[Warning] No valid resistance values "
                "could be parsed."
            )

            return (
                float("nan"),
                float("nan"),
                resistance_values
            )

        # ---------------------------------------------------------------
        # 9. Calculate statistics
        # ---------------------------------------------------------------

        mean_resistance = np.mean(resistance_values)

        if len(resistance_values) > 1:

            std_resistance = np.std(
                resistance_values,
                ddof=1
            )

        else:

            std_resistance = 0.0

        print("\nResults")
        print("--------------------------------------")

        for index, resistance in enumerate(
            resistance_values,
            start=1
        ):

            print(
                f"Reading {index:02d}: "
                f"{resistance:.6e} ohm"
            )

        print("--------------------------------------")

        print(
            f"Mean R : {mean_resistance:.6e} ohm"
        )

        print(
            f"Std R  : {std_resistance:.6e} ohm"
        )

        return (
            mean_resistance,
            std_resistance,
            resistance_values
        )

    except serial.SerialException as error:

        print(
            f"Serial communication error: {error}"
        )

        return (
            float("nan"),
            float("nan"),
            np.array([])
        )

    finally:

        # ---------------------------------------------------------------
        # 10. Safe shutdown
        # ---------------------------------------------------------------

        if keithley is not None:

            print("\nShutting down voltage source...")

            try:

                keithley.write(
                    b"SOUR:VOLT 0\n"
                )

                time.sleep(0.2)

                keithley.write(
                    b"SOUR:VOLT:STAT OFF\n"
                )

            except serial.SerialException:

                pass

            keithley.close()

            print("Keithley connection closed.")