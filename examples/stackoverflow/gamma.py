# Based on https://stackoverflow.com/a/32978931/3912576
# Install pymedphys[user] before running this example.

if __name__ == "__main__":
    import pydicom

    import pymedphys

    reference_filepath = pymedphys.data_path("original_dose_beam_4.dcm")
    evaluation_filepath = pymedphys.data_path("logfile_dose_beam_4.dcm")

    reference = pydicom.dcmread(reference_filepath)
    evaluation = pydicom.dcmread(evaluation_filepath)

    # For your own datasets, first check the physical frame, registration,
    # dose units, dose types, and summations.
    result = pymedphys.gamma(
        pymedphys.dicom.dose_grid(reference),
        pymedphys.dicom.dose_grid(evaluation),
        dose_criterion_percent=1,
        distance_criterion_mm=1,
        lower_dose_cutoff_percent=20,
        normalisation="local",
        gamma_cap=2,
        memory_budget_bytes=2**29,
    )

    # Gamma follows the reference grid. NaN marks points left out of analysis.
    gamma = result.values
    counts = result.counts
    if counts.analysed:
        print(
            f"{counts.percent_passed:.1f}% passed "
            f"({counts.passed} of {counts.analysed} analysed points)"
        )
    else:
        print("No points analysed. Check the dose cutoff.")
