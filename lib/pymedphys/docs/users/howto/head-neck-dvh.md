# Head & Neck DVH Constraint Checking

`pymedphys._constraints.head_neck_dvh` checks caller-supplied head and
neck radiotherapy dose–volume (DVH summary) measurements against a table
of organ-at-risk constraints. The caller supplies the measurements; only
the organs the caller supplies are checked. It also provides BED/EQD2
helpers and a nominal prescription-level re-irradiation comparison.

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
  dose expressed as 66.7 Gy BED at an alpha/beta of 3 Gy would be a hard
  failure against that limit). Use the `bed()` and `eqd2()` helpers for
  biological calculations separately.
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
* For the **optic pathway under SBRT**, the UK SABR 2022 limit (Table 6,
  D0.035 cc) is defined on the **whole optic pathway** — optic nerves
  and chiasm together. Supply the combined structure's D0.035 cc under
  the `optic_pathway` key. The `optic_nerve` and `optic_chiasm` rows
  carry only the conventional target and return `not_evaluated` for
  SBRT: the D0.035 cc of the combined pathway cannot be reconstructed
  from component values. With 0.020 cc at 28 Gy in each of two disjoint
  components and 20 Gy elsewhere, each component's D0.035 cc reads
  20 Gy, while the pathway's D0.035 cc is 28 Gy and exceeds the 25 Gy
  five-fraction limit.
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

### Scope of the SBRT values

Before choosing the SBRT checks, note what the cited consensus covers.
UK SABR 2022 recommends its constraints for **oligometastases in any
body site, primary lung tumours and hepatocellular carcinoma** (general
principle 9) and directs readers to site-specific protocols for other
primary tumours. Its constraints are "only applicable for patients
receiving SABR alone" (principle 6) and "are not applicable to the
setting of re-irradiation" (principle 7). Applying the table's SBRT rows
to a head and neck primary is therefore a departmental adaptation; the
clinical indication, the suitability of the contour and the overlap with
prior treatment remain the caller's assessment. The checker only
compares the numbers it is given.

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
  rule was derived at about 1.8-2 Gy/fx — and is `None` for SBRT and
  when either gland is missing or out of range. It does not change
  `plan_pass`. Its `endpoint` string names the population-level endpoint
  the rule was derived for and `pass` reports whether the rule is met;
  no outcome statement is made when the rule is not met.

## Published role and local grading

Two things are reported for every checked organ, and they are not the
same:

* `source_role` is the role the cited source gives to the number that
  was checked — a mandatory limit, an optimal target, a suggested
  maximum, a recommended value, or a departmental selection. UK SABR
  2022 Tables 5 and 6 carry an optimal and a mandatory column per
  fraction count; the table uses the mandatory column for the spinal
  cord, brainstem and optic pathway rows and says so. The one-fraction
  lens value sits in the optimal column with the mandatory column blank.
* `grading_policy` is the local grading: whether an exceedance fails the
  plan (`hard`) or is graded by percentage and may still pass
  (`soft`). Where the department departs from the source role, the
  policy is named: the UK SABR optimal lens target is enforced as a hard
  limit, and the TG-101 suggested maximum point dose for the brachial
  plexus is graded soft, so a one-fraction point maximum of 20 Gy is
  reported as exceeded while the plan still passes.

Every violation carries `source_criterion: "exceeded"` alongside its
local `level`, so a soft-graded exceedance is visible as an exceedance
of the source number even when `plan_pass` is `True`.

## One entry from `all_results`

Every entry in `all_results` carries its provenance, the source role,
the local grading, the contour the source expects (when it prescribes
one), and any violations. Numeric limits appear in `violations`; an
unknown organ name returns only `oar`, `error` and `overall`.

```python
from pymedphys._constraints.head_neck_dvh import Modality, check_plan

p = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": 47.0}})
entry = p["all_results"][0]
print(entry["oar"], entry["overall"], entry["structure"])
print(entry["source_role"])
print(entry["violations"])
# spinal_cord hard_fail spinal cord (anatomical cord, full cross-section)
# departmental selection (QUANTEC 2010 cord review: 50 Gy Dmax about 0.2% myelopathy)
# [{'metric': 'dmax', 'limit': 45.0, 'value': 47.0, 'excess_pct': 4.4, 'level': 'hard_fail', 'source_criterion': 'exceeded'}]
```

`entry["source"]` names the publication and table for a published limit,
or labels it as a departmental planning target; `entry["structure"]`
states which contour the cited source applies to; and
`entry["violations"]` lists each exceeded metric with its limit, value,
percentage above the limit, severity and the source-criterion outcome.
The category (`near_limit`, `soft_fail`, `hard_fail`) follows the
reported, rounded `excess_pct`, so the two never disagree.

## Worked example: the re-irradiation comparison

```python
from pymedphys._constraints.head_neck_dvh import compare_reirradiation_eqd2

for r in compare_reirradiation_eqd2(60, 30, 1.0):
    print(r["regimen"], r["cumulative_eqd2"],
          r["reference_eqd2"], r["below_reference_eqd2"])
# Q3w 3.5 Gy + IO/ADC 57.3 50.0 False
# Conventional 2 Gy/fx 60.0 60.0 False
```

The arguments describe the **prior course**: 60 Gy in 30 fractions, one
year ago. Reading the example:

* The prior 60 Gy course is credited once, as a 30 Gy EQD2 residual
  after the departmental gap repair for a 1-year interval (50% of
  60 Gy EQD2), and each new course is counted in full from the dose and
  fractions it lists.
* The conventional option lists 30 Gy in 15 fractions of 2 Gy, which adds
  30 Gy EQD2, so the cumulative estimate is exactly 60.0 Gy EQD2 against
  a departmental reference of 60.0 Gy. `below_reference_eqd2` is
  **False at equality**: the comparison is strictly "below" and uses the
  unrounded value.
* Only two options are returned at a 1-year gap. The Quad-Shot option is
  displayed from 3 years and the SBRT option from 2 years, so both are
  filtered out. These filters are departmental display rules — every
  returned option carries a `gap_basis` string saying where its filter
  comes from — not eligibility criteria. `reference_basis` labels the
  reference value the same way.
* The comparison uses a fixed alpha/beta of 3 Gy. For any other value,
  calculate the doses with the separate `bed()` / `eqd2()` helpers.

## Sources and assumptions

Each entry in `HEAD_NECK_CONSTRAINTS` carries a `source` string.
Published recommendations are named with their table where available;
departmental planning targets from Shanghai Ninth People's Hospital are
explicitly labelled as departmental rather than published values. The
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
  and 6 (optimal and mandatory columns) and general principles 6, 7 and
  9, quoted above under "Scope of the SBRT values".
* **HyTEC, optic pathways**: Milano MT, Grimm J, Soltys SG, Yorke E,
  et al. *Single- and Multi-Fraction Stereotactic Radiosurgery Dose
  Tolerances of the Optic Pathways.* Int J Radiat Oncol Biol Phys.
  2021;110(1):87-99.
  [PMID:29534899](https://pubmed.ncbi.nlm.nih.gov/29534899/) — the
  point-dose analysis of the whole optic apparatus behind the UK SABR
  optic pathway row.
* **QUANTEC 2010** (Int J Radiat Oncol Biol Phys 76 suppl):
  spinal cord ([PMID:20171517](https://pubmed.ncbi.nlm.nih.gov/20171517/)),
  brainstem ([PMID:20171516](https://pubmed.ncbi.nlm.nih.gov/20171516/)),
  salivary glands ([PMID:20171519](https://pubmed.ncbi.nlm.nih.gov/20171519/)),
  hearing loss ([PMID:20171518](https://pubmed.ncbi.nlm.nih.gov/20171518/)).

### The re-irradiation comparison

`compare_reirradiation_eqd2` is a nominal prescription-level calculation
under the assumptions below, not a clinical eligibility or screening
decision and not a safety determination. The direction in which each
assumption can err is stated so the reader can judge the number:

* The prior course is assumed to deliver its **prescription** dose to the
  organs at risk. This usually overestimates the prior-course term; where
  new fields overlap only part of a prior field it can instead
  underestimate the overlap dose. Actual organ doses and old/new overlap
  are unknown to the function and must be judged per organ.
* **Gap repair** for the prior course is a departmental heuristic
  (<6 months 0%, 6 to <12 months 30%, 1 to <2 years 50%, >=2 years 70%)
  without clinical validation, and it moves the result materially: the
  example's prior course leaves 30 Gy EQD2 at one year and 18 Gy EQD2 at
  two years, which changes the conventional cumulative estimate from
  60.0 to 48.0 Gy EQD2. The international consensus on re-irradiation
  for recurrent head and neck squamous cell carcinoma (Biau J, Beddok A,
  Sharma M, et al. Lancet Oncol. 2026;27(7):e350-e361.
  [PMID:42372755](https://pubmed.ncbi.nlm.nih.gov/42372755/)) recommends
  cumulative assessment from organ doses and additive treatment of
  high-risk organ doses where recovery evidence is lacking; treat this
  comparison as a first-order number only.
* No recovery is credited within or after the new course, which
  overestimates the long-term cumulative EQD2.
* The linear-quadratic calculation assumes **complete sublethal damage
  repair between fractions**. For twice-daily options (Quad-Shot: 3.7 Gy
  twice daily at least 6 h apart) incomplete repair raises the
  biological effect, so that option's estimate can be low: with an
  assumed 3-hour repair half-time, each same-day pair adds about 2.3 Gy
  BED, roughly 8.2 Gy EQD2 over the six pairs of the three-cycle course
  (Dale RG. *The application of the linear-quadratic model to
  fractionated radiotherapy when there is incomplete normal tissue
  recovery between fractions, and possible implications for treatments
  involving multiple fractions per day.* Br J Radiol. 1986;59(705):919-927.
  [PMID:3756389](https://pubmed.ncbi.nlm.nih.gov/3756389/); illustrative
  sensitivity, not computed by the module).
* `reference_eqd2` values are departmental references, not
  organ-specific tolerance limits; spinal cord and brainstem
  re-irradiation tolerances differ and must be checked separately.
* The gap filters that decide which options are displayed are
  departmental rules. The SBRT option is shown from 2 years inclusive,
  although Tham JLM, Ng SP, Khor R, et al. *J Clin Med*. 2024;13(11):3020.
  2024;13(11):3020.
  [PMID:38892731](https://pubmed.ncbi.nlm.nih.gov/38892731/), section
  5.1) prefer more than two years counted from the initial radiotherapy
  and weigh other selection factors; the Quad-Shot display filter of 3
  years has no basis in the trial protocol (NCT04454489), which sets no
  minimum interval.
* Cumulative EQD2 uses alpha/beta = 3 Gy; see the function docstring for
  the discussion of alternative values (QUANTEC cord fitted about
  0.87 Gy, Nieder 2006 used 2 Gy) and how to calculate with them.
* Each prior course passed to `cumulative_bed` is a
  `(dose_per_fx, n_fractions, ser)` tuple with an explicit SER, and the
  gap repair is applied once to their combined BED. `ser_adjusted_dose`
  applies a caller-supplied SER that is a research assumption, not
  clinical guidance. The helpers reject negative or non-finite doses,
  non-whole fraction counts, a non-positive SER and a negative or
  non-finite gap with `ValueError`.
