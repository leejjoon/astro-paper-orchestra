# Materials for author review

Check these excerpts against the originals. Correct the source files and rerun the inventory before outlining.

## Questions

No automatic questions. Check the source passages and their interpretation.

## Source passages

    idea.md L2 p-ccd89ca06c98 [objective, method]
    Aim
    Test how calibration changes the apparent radial velocity shift of a synthetic target between nights.

    idea.md L3 p-f8a64118c6f9 [objective]
    Aim
    Alternative: instrumental drift

    idea.md L4 p-35c0c314a034 [objective]
    Aim
    Alternative: stellar variability

    experimental_log.md L2 p-391aed306eaa [results]
    Observations
    On successive nights we recorded synthetic spectra of the target and a stable comparison star through the same spectrograph.

    experimental_log.md L3 p-b0e0317d88c7 [results]
    Observations
    Time standard: UTC

    experimental_log.md L4 p-7810907cbcef [results]
    Observations
    Passband: optical

    experimental_log.md L7 p-02ff80ddc0eb [method, results]
    Methods
    Measure the second night relative to the first with a fixed wavelength solution. Positive velocities indicate recession.

    experimental_log.md L8 p-bc77053de76b [method, results]
    Methods
    For the drift correction subtract the comparison shift from the target shift. Combine independent standard errors in quadrature.

    experimental_log.md L9 p-5f800f9da35b [method, results]
    Methods
    An earlier extraction used a faulty order mask. Retain it only for provenance.

    experimental_log.md L12 p-77e10de2a0a9 [method, results]
    Results
    | Quantity | Method | Value | Unit | Sample | Uncertainty | Convention | Status |

    experimental_log.md L13 p-5457dff11ffb [results]
    Results
    | --- | --- | --- | --- | --- | --- | --- | --- |

    experimental_log.md L14 p-bbe819b9cf11 [results]
    Results
    | Velocity shift | Early extraction | +7.03 | m/s | Target | 0.30 | standard error | superseded |
    Numeric values  +7.03, 0.30

    experimental_log.md L15 p-ed79596bcd50 [method, results]
    Results
    | Velocity shift | Fixed calibration | +7.30 | m/s | Target | 0.20 | standard error | provisional |
    Numeric values  +7.30, 0.20

    experimental_log.md L16 p-ed88d050b442 [method, results]
    Results
    | Velocity shift | Fixed calibration | +7.50 | m/s | Comparison | 0.20 | standard error | provisional |
    Numeric values  +7.50, 0.20

    experimental_log.md L17 p-96e5b68259dc [results]
    Results
    | Velocity shift | Drift correction | -0.20 | m/s | Target | 0.28 | standard error | current |
    Numeric values  -0.20, 0.28

    experimental_log.md L20 p-2e11ec5d45f2 [results]
    Discussion
    The comparison shift suggests instrumental drift. The corrected target shift is consistent with zero. These observations cannot exclude stellar variability.


## Measurements

    experimental_log.md L14 m-72b27fc2d619
    Velocity shift  |  Early extraction  |  +7.03 m/s
    Sample Target. Uncertainty 0.30 m/s (standard error). Status superseded.

    experimental_log.md L15 m-4a10d1ea4918
    Velocity shift  |  Fixed calibration  |  +7.30 m/s
    Sample Target. Uncertainty 0.20 m/s (standard error). Status provisional.

    experimental_log.md L16 m-f47750289008
    Velocity shift  |  Fixed calibration  |  +7.50 m/s
    Sample Comparison. Uncertainty 0.20 m/s (standard error). Status provisional.

    experimental_log.md L17 m-2c3a5fe935e2
    Velocity shift  |  Drift correction  |  -0.20 m/s
    Sample Target. Uncertainty 0.28 m/s (standard error). Status current.


## Author figures

    f-985bc3313fd4  velocity.pdf  Velocity shifts in m/s for (a) the target and comparison under fixed calibration and (b) the corrected target. Bars show standard errors. The superseded extraction is excluded.


## Required references

    must_cite.bib L1  Calibration
