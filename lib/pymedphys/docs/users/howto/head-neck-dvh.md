# Head & Neck DVH Constraint Checking

`pymedphys._constraints.head_neck_dvh` checks head and neck
radiotherapy DVH summary measurements against a table of organ-at-risk
constraints. The caller supplies the measurements; only the organs the
caller supplies are checked. It also provides BED/EQD2 helpers and a
prescription-level re-irradiation dose estimator.

```{note}
The constraint table is the single source of truth and lives in
`pymedphys._constraints.head_neck_constraints` (imported into this
module; the names remain importable from `head_neck_dvh`). This page explains how to call
the tool and how to read its output; it does not duplicate the numbers.

The module is documented under its current private import path. The
input and result fields are still settling, so the intended path once
they are stable is `pymedphys.experimental`, which leaves room to revise
the interface after people try it; no public API is promised before
then.
```

## What each measurement means

* **Physical dose basis.** Every measurement must be the physical
  quantity that the cited source's limit refers to: physical point or
  mean dose in Gy, or a volume in percent. Do **not** pre-convert
  measurements to BED or EQD2 — the table's limits are physical-dose
  limits, and a biological-adjusted value checked against them would be
  graded on the wrong basis (for example, 25 Gy delivered in 5 fractions
  is below the 25.3 Gy SBRT limit as a physical dose, while the same
  dose expressed as 66.7 Gy BED would be a hard failure against that
  limit). Use the `bed()` and `eqd2()` helpers for biological
  calculations separately.
* Dose values are in **Gy**.
* `dmax` is the maximum point dose to the structure.
* `dmean` is the mean dose to the structure.
* `v60` is a **percentage** of the structure volume (for example `30.0`
  means 30% of the volume receives at least 60 Gy).
* `d0_035cc` is the near-maximum dose to the hottest **0.035 cc** of the
  structure. This is the metric used by the UK SABR 2022 rows (Tables 5
  and 6); it is a different measurement from D0.03 cc and the two must
  not be interchanged.
* For the **brachial plexus under SBRT**, AAPM TG-101 defines the
  maximum point dose as the dose to **0.035 cc or less** (Table III
  footnote, pp. 4086-4087); Table III also lists a separate **&lt;3 cc**
  volume criterion for the same organ. Supply the point dose for the
  `dmax` key.
* For spinal cord under SBRT, the cited UK consensus applies the limit to
  the **cord planning organ-at-risk volume (PRV)** for spinal targets, or
  the **bony canal** for non-spinal targets. Under conventional
  fractionation the limit applies to the anatomical cord. Each check
  reports which structure it expects in the result's `structure` field;
  supply the measurement for that structure.
* For brainstem under SBRT, the cited UK SABR 2022 row applies to the
  **brainstem excluding the medulla**; under conventional fractionation it
  applies to the whole brainstem. This is likewise reported in the
  result's `structure` field.
* Doses must be non-negative and volume percentages between 0 and 100.
  A measurement outside those ranges is reported as `incomplete` rather
  than checked against the limit.
* Fractionation is selected with `Modality`: `CONVENTIONAL` (1.8-2.0
  Gy/fx), `SBRT_1FX`, `SBRT_3FX` or `SBRT_5FX`. A modality without a
  defined limit returns `not_evaluated` rather than borrowing another
  modality's limit.

## Example

```python
from pymedphys._constraints.head_neck_dvh import Modality, check_plan

metrics = {
    "spinal_cord": {"dmax": 43.0},
    "brainstem": {"dmax": 53.0},
    "parotid_contralateral": {"dmean": 24.0},
}
result = check_plan(Modality.CONVENTIONAL, metrics)
print(result["plan_pass"], result["plan_status"])
# True pass
```

A pass covers **only the supplied measurements** — organs that were not
listed were never checked. An empty measurement set can never be
certified as passing:

```python
empty = check_plan(Modality.CONVENTIONAL, {})
print(empty["plan_pass"], empty["plan_status"])
print(empty["reason"])
# False incomplete
# empty input: no measurements supplied; a pass covers only the measurements provided
```

An exceeded hard limit fails the plan:

```python
hard = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": 47.0}})
print(hard["plan_pass"], hard["plan_status"])
# False fail
```

A missing required measurement is not a pass — it is incomplete:

```python
missing = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmean": 100.0}})
print(missing["plan_pass"], missing["plan_status"])
# False incomplete
```

A known exceedance and a missing measurement are reported
independently. The mandible `dmax` target of 70 Gy is a soft target, but
100 Gy is 42.9% above it — a soft target exceeded by more than 30% is
escalated to a hard failure — while the required `v60` was never
supplied:

```python
partial = check_plan(Modality.CONVENTIONAL, {"mandible": {"dmax": 100.0}})
print(partial["plan_pass"], partial["plan_status"])
print(len(partial["hard_fails"]), len(partial["incomplete"]))
# False fail
# 1 1
```

The plan fails on the known exceedance, and the same organ appears in
`incomplete` as well: the failure and the missing measurement are both
kept visible.

## Reading the report

* `plan_pass` is `True` only when every requested check completed and no
  hard constraint was exceeded. `plan_status` is `pass`, `fail` or
  `incomplete`; when a known hard exceedance coexists with missing
  measurements, the status is `fail` and the organ is listed in both
  places.
* `hard_fails` holds exceeded hard-level constraints, including soft
  targets escalated after being exceeded by more than 30%. A known
  exceedance stays in its violation list even when other required
  measurements of the same organ are missing — the organ then appears in
  both that list and `incomplete`.
* `soft_fails` and `near_limits` are reported but do not by themselves
  block a pass. A plan-level pass therefore does **not** mean every soft
  target was met — read the individual lists.
* `incomplete` collects organs whose required measurement was missing or
  not a finite number, unknown organ names, and modalities with no
  defined limit (`not_evaluated`).
* `reason` is present only for empty input and explains why nothing was
  checked.
* `parotid_pair_quantec` is an informational QUANTEC paired-gland
  assessment (at least one gland mean < 20 Gy, or both < 25 Gy). It is
  reported only for `Modality.CONVENTIONAL` — the QUANTEC physical-dose
  rule was derived at about 1.8-2 Gy/fx — and is `None` for SBRT. It
  does not change `plan_pass`.

## One entry from `all_results`

Every entry in `all_results` carries its provenance, the contour the
source expects, and any violations:

```python
p = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": 47.0}})
entry = p["all_results"][0]
print(entry["oar"], entry["overall"], entry["structure"])
print(entry["violations"])
# spinal_cord hard_fail spinal cord (anatomical cord, full cross-section)
# [{'metric': 'dmax', 'limit': 45.0, 'value': 47.0, 'excess_pct': 4.4, 'level': 'hard_fail'}]
```

`entry["source"]` names the publication and table for a published limit,
or labels it as a departmental planning target; `entry["structure"]`
states which contour the cited source applies to; and
`entry["violations"]` lists each exceeded metric with its limit, value,
percentage above the limit, and severity.

## Worked example: the re-irradiation estimator

```python
from pymedphys._constraints.head_neck_dvh import screen_reirradiation

for r in screen_reirradiation(60, 30, 1.0):
    print(r["regimen"], r["cumulative_eqd2"],
          r["screening_threshold_eqd2"], r["below_screening_threshold"])
# Q3w 3.5 Gy + IO/ADC 57.3 50.0 False
# Conventional 2 Gy/fx 60.0 60.0 False
```

Reading this example:

* The prior 30 Gy course is credited once — as a 30 Gy EQD2 residual
  after the departmental gap repair for a 1-year interval — and the new
  course is counted in full from the dose and fractions it lists.
* The conventional option adds 30 Gy EQD2 (60 Gy in 30 fractions), so
  the cumulative estimate is exactly 60.0 Gy EQD2 against an
  institutional screening threshold of 60.0 Gy.
  `below_screening_threshold` is **False at equality**: the comparison
  is strictly "below" and uses the unrounded value.
* Only two options are returned at a 1-year gap. The Quad-Shot option
  requires at least 3 years and the SBRT option requires at least 2
  years, so both are filtered out; every option that is returned carries
  a `gap_basis` string explaining where its gap filter comes from.
* The estimator uses a fixed alpha/beta of 3 Gy. For any other value,
  calculate the doses with the separate `bed()` / `eqd2()` helpers.

## Sources and assumptions

Each entry in `HEAD_NECK_CONSTRAINTS` carries a `source` string.
Published recommendations are named with their table where available;
departmental planning targets from Shanghai Ninth People's Hospital are
explicitly labelled as institutional rather than published values. The
main sources behind the table are:

* **AAPM TG-101**: Benedict SH, Yenice KM, Followill D, et al.
  *Stereotactic body radiation therapy: the report of AAPM Task Group
  101.* Med Phys. 2010;37(8):4078-4101.
  [PMID:20879569](https://pubmed.ncbi.nlm.nih.gov/20879569/) — Table III
  (pp. 4086-4087), including the point-dose footnote ("Point" defined as
  0.035 cc or less) and the separate 3 cc criterion.
* **UK SABR 2022**: Diez P, Hanna GG, Aitken KL, et al. *UK 2022
  consensus on normal tissue dose-volume constraints for oligometastatic,
  primary lung and hepatocellular carcinoma stereotactic ablative
  radiotherapy.* Clin Oncol (R Coll Radiol). 2022;34(5):288-300.
  [PMID:35272913](https://pubmed.ncbi.nlm.nih.gov/35272913/) — Tables 5
  and 6. **Applicability restrictions (general principles 6-7)**: the
  constraints "are only applicable for patients receiving SABR alone"
  (with an increased-risk warning for concomitant systemic therapy) and
  "are not applicable to the setting of re-irradiation". They must not
  be carried over into re-irradiation or combined-modality planning, and
  this module does not use them to judge re-irradiation safety.
* **QUANTEC 2010** (Int J Radiat Oncol Biol Phys 76 suppl):
  spinal cord ([PMID:20171517](https://pubmed.ncbi.nlm.nih.gov/20171517/)),
  brainstem ([PMID:20171516](https://pubmed.ncbi.nlm.nih.gov/20171516/)),
  salivary glands ([PMID:20171519](https://pubmed.ncbi.nlm.nih.gov/20171519/)),
  hearing loss ([PMID:20171518](https://pubmed.ncbi.nlm.nih.gov/20171518/)).

The re-irradiation estimator (`screen_reirradiation`) is a
prescription-level dose estimate, not a safety determination. Its
documented assumptions include: the prior course is assumed to deliver
its prescription dose to the organs at risk (actual organ doses and
old/new overlap are unknown to the function); gap repair for the prior
course is a departmental heuristic (<6 months 0%, 6 to <12 months 30%,
1 to <2 years 50%, >=2 years 70%); no intra-course recovery is credited
for the new course; and `screening_threshold_eqd2` values are
institutional screening references rather than organ-specific tolerance
limits. Cumulative EQD2 uses alpha/beta = 3 Gy by default; see the
function docstring for the discussion of alternative values (QUANTEC
cord fitted about 0.87 Gy, Nieder 2006 used 2 Gy) and how to override
it. `ser_adjusted_dose` applies a caller-supplied SER that is a
research assumption, not clinical guidance.
