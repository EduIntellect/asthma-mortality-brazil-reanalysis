# Asthma mortality in Brazil, 2014–2021

This repository provides analysis code, public-input manifests and aggregate
results for peer review. It includes the historical reproduction, the corrected
scenarios and sensitivity analyses. Individual-level mortality records are
obtained from the public source by the downloader.

## Inspect the archived results

- `revision/results/corrected/ibge2018/` contains the primary outputs.
- `revision/results/corrected/ibge2024/` contains the alternative denominator revision.
- `revision/results/historical/` contains the historical reproduction outputs.
- Other directories under `revision/results/` contain the sensitivity analyses.
- `revision/results/consolidated_annual_table.csv` contains the annual table for both IBGE revisions.

## Reproduce from public inputs

Run the following commands at the repository root with Python 3 and R.

```sh
Rscript revision/scripts/install.R
python3 revision/scripts/fetch_inputs.py --data-dir ./public-inputs
python3 revision/scripts/extract_verified_candidates.py --data-dir ./public-inputs
python3 revision/scripts/execute.py --data-dir ./public-inputs --output-dir ./run-primary --scenario corrected --ibge-revision 2018
```

The downloader checks the expected SHA-256 of each public input. The workflow
creates individual-level working files locally during reproduction. Use a new
output directory for each run.
