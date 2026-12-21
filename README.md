# OEDI Electricity Dataset and Attack Builder

A graphical tool that simplifies the preparation of electricity consumption datasets from the Open Energy Data Initiative (OEDI) End-Use Load Profiles and injects labeled consumption data integrity attacks for benchmarking utility side detection methods.

The tool does not create new consumption data. It helps you manage the separate OEDI files (select consumers and features, link the files through their common identifiers) and then injects configurable attacks into the prepared dataset.

This software accompanies the paper:

> B. Achaal, M. Adda, M. Berger, and A. Awde, "Consumption Data Integrity Attacks in AMI: A Lifecycle Perspective and Experimental Detection Benchmark," submitted to IEEE Access, 2026.

## Modules

1. **Dataset Builder.** Selects the state, building category (residential, commercial, or both), and OEDI features, then merges consumption time series, building metadata, weather observations, and geographical information into one dataset. It adds temporal variables (hour, day of week, month, weekend indicator) and exports CSV or Parquet.
2. **Attack Injection.** Injects labeled attacks into the prepared dataset. The attack equation is separated from the injection protocol. You configure the percentage of attacked consumers, the minimum and maximum attack duration, the attack frequency, and the parameters of each attack model.
3. **Statistics Report.** Summarizes the number of buildings, consumer categories, geographical distribution, and attack distribution, so you can verify that the dataset matches the intended configuration.

## Attack models

Eight mathematical formulations, giving nine variants because Type 1 has a reduction and an inflation variant.

| Type | Attack | Formulation |
|------|--------|-------------|
| 1-A | Fixed ratio reduction | x'(t) = a x(t), 0 < a < 1 |
| 1-B | Fixed ratio inflation | x'(t) = a x(t), a > 1 |
| 2 | Threshold capping | x'(t) = min(x(t), s) |
| 3 | Constant subtraction | x'(t) = max(x(t) - s, 0) |
| 4 | Time varying scaling | x'(t) = a(t) x(t), 0 < a(t) < 1 |
| 5 | Scaled mean replacement | x'(t) = a(t) mean(x) |
| 6 | Zero injection window | x'(t) = 0 for t1 < t < t2 |
| 7 | Stuck at mean | x'(t) = mean(x) |
| 8 | Time reversal and replay | x'(t) = x(T - t), or a shifted block |

How the attacks are applied: each attacked consumer receives one attack episode per period (day, week, or month, according to the frequency), with a random start and a random duration between the minimum and maximum, and the attack type drawn at random among the selected types. All attacks are computed from the original consumption. Type 3 reduces the subtraction to 0.20 times the previous day mean for consumers with a mean below 5 kWh. Type 4 applies the factor 1 - (base + amplitude sin(2 pi h / 24)). Type 5 applies clip(0.87 + 0.13 sin(2 pi h / 24 - pi / 4), alpha min, alpha max) to the previous day mean. Type 7 uses the previous day mean. Type 8 replaces the second half of the attack window by the reversed first half. Random choices use a fixed seed, so runs are reproducible.

The Type 1-B allocation can be changed in code with the optional argument `type1b_mode` of `AttackInjector.apply_attacks`:

| Value | Allocation of Type 1-B events |
|-------|-------------------------------|
| `'mode1'` | Restricted cohort: the same consumers as the other attacks (default, used by the interface). |
| `'mode2'` | Population wide, fixed budget: the same number of events as `mode1`, spread over all consumers. |
| `'mode3'` | Population wide, same frequency: the `mode1` per consumer frequency applied to every consumer. |

The other attack formulations are identical in the three modes.

## Requirements

- Python 3.10 or later
- numpy, pandas, pyarrow (see `requirements.txt`)

```bash
pip install -r requirements.txt
```

## Usage

1. Download the OEDI End-Use Load Profiles for the states you want to use. The current implementation supports Arizona and Maine. Place them in `original data/` with this structure:

```
original data/
  timeseries/<state>/Commercial/*.parquet
  timeseries/<state>/Residential/*.parquet
  comstock/metadata/basic/csv/state=<state>/<county>/*upgrade0*.csv.gz
  resstock/metadata/by_state/full/parquet/state=<state>/<state>_upgrade0.parquet
  weather/<county>_2018.csv
  geo/spatial_tract_lookup_table_publish_v8 1.csv
```
2. Start the graphical interface:

```bash
python dataset_builder_gui.py
```

3. In **Dataset Builder**, select the state, building categories, and features, and export the unified dataset.
4. In **Attack Injection**, select the exported dataset, configure the attacks (percentage of consumers, duration, frequency, attack parameters, Type 1-B mode), and inject them.
5. Use **Statistics Report** to check the result.

The attacked dataset is saved as `final_dataset_with_attacks.csv` next to the input file. It contains the original columns plus two label columns: `label` (`normal` or `fraud`) and `fraud_type` (`none` or the name of the attack applied to the sample).

See the `screenshots/` folder for images of the interface.

A quick command line check on a small subset of the files is available with:

```bash
python dataset_builder_gui.py --test
```

On some Linux systems, `tkinter` must be installed separately (for example `sudo apt install python3-tk`).

## Scope

The framework can simplify the preparation of OEDI data for other smart grid applications, such as load forecasting, demand response analysis, and building load profiling. These applications are not evaluated in the paper. The software works with offline data only and is intended for research and education.

## Data

The consumption, weather, geographic, and building data come from the OEDI End-Use Load Profiles for the U.S. building stock and remain subject to the OEDI license and citation requirements. Please cite the OEDI sources when you use them: <https://data.openei.org/submissions/4520>.

## How to cite

If you use this software, please cite the archived version:

> B. Achaal, M. Adda, M. Berger, and A. Awde, "OEDI Electricity Dataset and Attack Builder," Zenodo, 2026. DOI: **TO BE ADDED**

When the paper is published, please also cite it. The reference will be added here. A machine readable citation is available in `CITATION.cff`.

## License

This software is released under the MIT License. See `LICENSE`.

## Contact

Batoul Achaal, Université du Québec à Rimouski (UQAR): batoul.achaal@uqar.ca
