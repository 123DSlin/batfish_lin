# Stage3 compatibility regression

Run from the project directory:

```sh
python3 runs/stage3_compatibility_20261214/validate.py
```

The script copies the existing recorded Q2 raw inputs and Stage1/2 seeds when its work directory is missing. It runs Stage3 via the single-worker Python API and four-worker CLI, verifies schema/target/released-coordinate compatibility, compares all branch formulas with each other and the previous version, reads the original text reports, and runs Stage4. It also checks each final contract against the previous version. Generated work and serial output directories are intentionally omitted from the Git snapshot because the input fixture already exists in the repository.

Evidence: `tests.log` (46 tests pass), `integration.log`, `parallel_cli.log`, `validation.json`. The compatibility run covers 378 branch comparisons and 43 final-contract equivalences, 11 branches, and final 29 fields / 14 lines.

The historical `symbolic_output_0010` fixture remains outside these passing results: three line projections exceed the existing 30-second solver limit. Their targets and errors are recorded in `historical_fixture_diagnosis.log`. Timeouts are not accepted as valid projections.

No frontend, source-command granularity, configuration-domain or non-Stage3 pipeline behavior was changed.
