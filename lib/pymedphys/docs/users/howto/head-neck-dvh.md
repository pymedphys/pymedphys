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
* **Photon dose basis for the conventional limits.** `Modality.CONVENTIONAL`
  describes fractionation alone and does not identify the radiation type.
  The conventional limits in the table are photon limits; for the brainstem
  the QUANTEC abstract reads "the entire brainstem may be treated to 54 Gy
  using conventional fractionation using photons with limited risk of severe
  or permanent neurological effects", and Table 1 of that review lists photon
  and particle constraints separately. A proton or mixed-beam plan is
  assessed against its own protocol, in the dose quantity that protocol
  specifies: absorbed dose in Gy is not Gy(RBE), and at a constant relative
  biological effectiveness of 1.1 a 50 Gy absorbed maximum corresponds to
  55 Gy(RBE). Of the conventional rows only the brainstem's `source` names
  the photon scope; the other conventional limits are photon limits too, but
  their `source` strings do not repeat it. Keep the dose basis with any
  record you export, because the other rows do not carry it.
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
  D0.035 cc) is defined on the **optic pathway** as one structure. Supply
  a single D0.035 cc measurement for the **complete optic apparatus as
  the applicable protocol defines it** — optic nerves from the posterior
  globes, the chiasm and, where that definition includes them, the
  proximal optic tracts — under the `optic_pathway` key. The scalar
  checker cannot establish the contour's extent; the contour is the
  caller's responsibility (the HyTEC analysis behind the row, Milano et
  al. 2021 section 3, notes variation in how the apparatus is contoured).
  The `optic_nerve` and `optic_chiasm` rows carry only the conventional
  target and return `not_evaluated` for SBRT: the D0.035 cc of the
  combined pathway cannot be reconstructed from component values. With
  0.020 cc at 28 Gy in each of two disjoint components and 20 Gy
  elsewhere, each component's D0.035 cc reads 20 Gy, while the pathway's
  D0.035 cc is 28 Gy and exceeds the 25 Gy five-fraction limit.
* For spinal cord under SBRT, the cited UK consensus (2022 spinal
  constraints, Table 5) applies the limit to the **cord PRV** for spinal
  targets at the level of the cord — the cord contoured on the
  co-registered MRI, with a PRV whose margin the centre defines
  (typically 1-3 mm) — and to the **bony canal** along the whole spine
  for non-spinal targets, with the **neural foraminae excluded and no
  PRV**. Under conventional fractionation the limit applies to the
  anatomical cord. Each check reports which structure it expects in the
  result's `structure` field; supply the measurement for that structure,
  because the qualifiers change the sampled 0.035 cc. The canal check uses
  the spinal cord row of this table; UK SABR Table 5 also lists separate
  below-cord (cauda equina) criteria, which the table does not carry.
* For brainstem under SBRT, the cited UK SABR 2022 row applies to the
  **brainstem excluding the medulla**; under conventional fractionation it
  applies to the whole brainstem. This is likewise reported in the
  result's `structure` field.
* Doses must be non-negative and volume percentages between 0 and 100.
  Supply plain Python `int` or `float` values (convert NumPy scalars from
  array exports with `float(value)` before calling). A measurement outside
  those ranges, or of an unsupported type, is reported as `incomplete`
  rather than checked against the limit.
* Fractionation is selected with `Modality`: `CONVENTIONAL` (1.8-2.0
  Gy/fx; schedules such as 30-33 or 35 daily fractions are examples, not
  a built-in restriction — the checker receives no fraction count, so
  whether the conventional limits apply to a given schedule follows the
  applicable organ-specific protocol), `SBRT_1FX`, `SBRT_3FX` or
  `SBRT_5FX`. A modality without a defined limit returns `not_evaluated`
  rather than borrowing another modality's limit.

### Paired organs

Several organs exist on both sides but have a single key in the table:
`cochlea`, `lens`, `lacrimal_gland`, `brachial_plexus`, and (under
conventional fractionation) `optic_nerve`. For these the limit applies
to **each side's own measurement** — a criterion derived per ear or per
nerve is not a criterion on the average of the two. Check each side with
its own `check_constraint` call and keep the side in your own record.
Only reduce the two sides to one value when the same upper limit applies
to both sides, **both expected sides are present**, and **both per-side
checks completed** (not `incomplete`, `not_evaluated`, or `error`); if
either side is missing, `NaN`, or out of domain, keep the individual
per-side results instead of taking `max()`, because `max(20.0, float("nan"))`
or `max(20.0, -1.0)` hides the invalid side. Never pool the sides: two
equal-volume cochleae at 62 Gy and 20 Gy pool to 41 Gy, which passes the
45 Gy QUANTEC mean, while the 62 Gy ear alone is 37.8% over it and is a
hard failure.

```python
from pymedphys._constraints.head_neck_dvh import Modality, check_constraint

ears = {"left": 62.0, "right": 20.0}
per_side = {
    side: check_constraint("cochlea", Modality.CONVENTIONAL, {"dmean": mean})
    for side, mean in ears.items()
}
print(per_side["left"]["overall"], per_side["right"]["overall"])
# hard_fail pass

for case in (
    {"left": 20.0, "right": float("nan")},
    {"left": float("nan"), "right": 20.0},
    {"left": 20.0, "right": -1.0},
):
    checked = {
        side: check_constraint("cochlea", Modality.CONVENTIONAL, {"dmean": mean})
        for side, mean in case.items()
    }
    print(checked["left"]["overall"], checked["right"]["overall"])
# pass incomplete
# incomplete pass
# pass incomplete
```

The SBRT `optic_pathway` row is the opposite case: the UK SABR limit is
defined on the **combined** optic apparatus, so one measurement for the
complete structure is the correct input there (see above).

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
  policy is named **for the modality it describes**: the one-fraction
  lens result says the UK SABR optimal target is enforced as a hard
  limit, and the SBRT brachial plexus results say the TG-101 suggested
  maximum point dose is graded soft, so a one-fraction point maximum of
  20 Gy is reported as exceeded while the plan still passes. A
  conventional lens check reports the departmental 10 Gy hard grade
  instead, with no reference to the UK SABR policy.

Every violation carries `source_criterion: "exceeded"` alongside its
local `level`, so a soft-graded exceedance is visible as an exceedance
of the source number even when `plan_pass` is `True`.

Per-OAR result shapes (the same objects appear in `all_results`):

* An **evaluated** result (`pass`, `near_limit`, `soft_fail`, `hard_fail`)
  carries `oar`, `level`, `violations`, `overall`, `source`, `source_role`
  (never `None` here) and `grading_policy`, plus `structure` when the
  source prescribes a contour; it has no `missing` key.
* An **incomplete** result carries the same keys plus `missing`, the list
  of absent or invalid metrics; `violations` may still hold known
  exceedances.
* A **`not_evaluated`** result carries `oar`, `level`, an empty
  `violations` list, `overall`, `reason`, `source` (the organ's provenance
  text) and `source_role` (set to `None`) — no `grading_policy`,
  `structure` or `missing` (the five-fraction lens result is an example).
* An **error** result (unknown organ) carries only `oar`, `error` and
  `overall`.

`source_role` is `None` exactly for `not_evaluated` results and is absent
for `error` results; a report builder should use `.get()` for
`grading_policy`, `structure`, `missing` and `reason`. `check_plan` takes
only the modality and the measurements; it has no correction or adjustment
argument.

## One entry from `all_results`

An evaluated entry in `all_results` carries its provenance, the source
role, the local grading, the contour the source expects (when it
prescribes one) and any violations; the other shapes are listed above.
Numeric limits appear in `violations`.

```python
from pymedphys._constraints.head_neck_dvh import Modality, check_plan

p = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": 47.0}})
entry = p["all_results"][0]
print(entry["oar"], entry["overall"], entry["structure"])
print(entry["source_role"])
print(entry["violations"])
# spinal_cord hard_fail spinal cord (anatomical cord, full cross-section)
# departmental selection (QUANTEC 2010 cord review: 50 Gy Dmax about 0.2% myelopathy)
# [{'metric': 'dmax', 'limit': 45.0, 'value': 47.0, 'excess_pct': 4.44, 'level': 'hard_fail', 'source_criterion': 'exceeded'}]
```

`entry["source"]` names the publication and table for a published limit,
or labels it as a departmental planning target; `entry["structure"]`
states which contour the cited source applies to; and
`entry["violations"]` lists each exceeded metric with its limit, value,
percentage above the limit, severity and the source-criterion outcome.
The category (`near_limit`, `soft_fail`, `hard_fail`) is decided on the
**exact** ratio of excess to limit; `excess_pct` is that ratio rounded to
two decimals for display only. Exactly 10% over a soft limit is
`soft_fail`, exactly 30% over is `soft_fail`, anything above 30% is a
hard failure, and every positive excess below 10% is `near_limit`. No
display tolerance is applied: 33.81 Gy against the 26 Gy contralateral
parotid target is 30.038% over and fails the plan, 33.80 Gy does not,
and 26.01 Gy is `near_limit`. The supplied values are rounded to nine
decimal places before the exceedance test and the ratio are formed, so
floating-point noise at a boundary (33.800000000000004 is treated as
33.8) can flip neither the exceedance test nor the category, and the
ratio is formed with exact rational arithmetic, so the caller's `decimal`
context (precision, rounding mode or traps) cannot change a decision;
these are numerical guards, not clinical tolerances.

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
* The conventional option lists 30 Gy in 15 fractions of 2 Gy (a local
  illustrative prescription, not a standard), which adds 30 Gy EQD2, so
  the cumulative estimate is exactly 60.0 Gy EQD2 against a departmental
  reference of 60.0 Gy. `below_reference_eqd2` is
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
* The reference values are illustrative. The listed three-cycle Quad-Shot
  course alone contributes about 59.5 Gy EQD2, so its flag is False
  against the 50 Gy departmental reference at every gap.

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
* The UK SABR spinal cord row's endpoint column ("Radiation myelopathy
  (1-5% risk for 1-5#)") cites HyTEC, which modelled that risk from de novo
  spinal SBRT point maximum doses: Sahgal A, Chang JH, Ma L, et al. *Spinal
  cord dose tolerance to stereotactic body radiation therapy.* Int J Radiat
  Oncol Biol Phys. 2021;110(1):124-136.
  [PMID:31606528](https://pubmed.ncbi.nlm.nih.gov/31606528/).
* **NRG-HN005** (NCT03952585, protocol version 21 August 2023), Table
  5.2.7C: BrachialPlexus_R/L D0.03cc <=66 Gy, with maximum dose defined as
  D0.03cc. The checker's conventional brachial plexus value is a
  departmental point maximum, which is not interchangeable with that
  criterion.
* **HyTEC, optic pathways**: Milano MT, Grimm J, Soltys SG, Yorke E,
  et al. *Single- and Multi-Fraction Stereotactic Radiosurgery Dose
  Tolerances of the Optic Pathways.* Int J Radiat Oncol Biol Phys.
  2021;110(1):87-99.
  [PMID:29534899](https://pubmed.ncbi.nlm.nih.gov/29534899/) — the
  point-dose analysis of the optic apparatus behind the UK SABR optic
  pathway row; section 3 discusses contouring variation and the
  ESTRO-ACROP suggestion that the anterior and posterior limbs extend
  5 mm to include the start of the optic nerves anteriorly and the optic
  tracts posteriorly.
* **QUANTEC 2010** (Int J Radiat Oncol Biol Phys 76 suppl):
  spinal cord ([PMID:20171517](https://pubmed.ncbi.nlm.nih.gov/20171517/)),
  brainstem ([PMID:20171516](https://pubmed.ncbi.nlm.nih.gov/20171516/) —
  section 8: "the entire brainstem may be treated to 54 Gy using
  conventional fractionation with limited risk of severe or permanent
  neurological effects", while smaller volumes of 1-10 mL may receive
  maximum doses up to 59 Gy at <=2 Gy per fraction, an alternative for
  which this scalar checker takes no volume input; the check passes at
  equality, and the "<1%" figure in section 6 is an illustrative
  model-parameter change, not a risk estimate),
  salivary glands ([PMID:20171519](https://pubmed.ncbi.nlm.nih.gov/20171519/)),
  hearing loss ([PMID:20171518](https://pubmed.ncbi.nlm.nih.gov/20171518/)),
  optic nerves and chiasm
  ([PMID:20171514](https://pubmed.ncbi.nlm.nih.gov/20171514/) — section 8:
  "The incidence of RION was unusual for a Dmax <55 Gy, particularly for
  fraction sizes <2 Gy"; the conventional 54 Gy component maxima are
  departmental selections informed by that review), and larynx and pharynx
  ([PMID:20171520](https://pubmed.ncbi.nlm.nih.gov/20171520/) — sections
  A.7-A.8 recommend mean laryngeal dose <=44 Gy and larynx V50Gy <=27% to
  minimize the risks of laryngeal edema, and section B.8 recommends
  minimizing the volume of pharyngeal constrictors and larynx receiving
  >=60 Gy and reducing the volume receiving >=50 Gy; only the mean laryngeal
  dose is modelled here, and the 45 Gy and 50 Gy targets are departmental).
  The cord review's 0.2% myelopathy estimate at 50 Gy comes from the
  Schultheiss 2008 human cervical-cord model (Schultheiss TE.
  *The radiation dose-response of the human spinal
  cord.* Int J Radiat Oncol Biol Phys. 2008;71(5):1455-1459.
  [PMID:18243570](https://pubmed.ncbi.nlm.nih.gov/18243570/)), and the review
  cautions that estimates far out in the tail of the dose-response function
  depend on the statistical distribution used to model it.

### The re-irradiation comparison

`compare_reirradiation_eqd2` is a nominal prescription-level calculation
under the assumptions below, not a clinical eligibility or screening
decision and not a safety determination. The direction in which each
assumption can err is stated so the reader can judge the number:

* The prior course is assumed to have delivered its **prescription**
  dose to the organ at risk. Whether that over- or underestimates the
  prior term depends on the prior dose distribution in the region the
  new fields cover: for a nominal 60 Gy prescription, a region that
  received 66 Gy contributes more than the estimate assumes, a region
  that received 20 Gy contributes less. Actual organ doses and old/new
  overlap are unknown to the function and must be judged per organ.
* **Gap repair** for the prior course is a departmental heuristic
  (<6 months 0%, 6 to <12 months 30%, 1 to <2 years 50%, >=2 years 70%)
  without clinical validation, and it moves the result materially: the
  example's prior course leaves 30 Gy EQD2 at one year and 18 Gy EQD2 at
  two years, which changes the conventional cumulative estimate from
  60.0 to 48.0 Gy EQD2. The international consensus on re-irradiation
  for recurrent head and neck squamous cell carcinoma (Biau J, Beddok A,
  Sharma M, et al. Lancet Oncol. 2026;27(7):e350-e361.
  [PMID:42372755](https://pubmed.ncbi.nlm.nih.gov/42372755/)) states in its
  Recovery modelling section (p e356) that "Unless robust evidence supports
  such recovery, a conservative approach should be used and cumulative doses
  should be considered additive for high-risk organs at risk". This function
  does not reproduce or implement its recommendations; treat this comparison
  as a first-order number only.
* No recovery is credited within or after the new course. Relative to a
  calculation that credits positive recovery, with the other assumptions
  fixed, this gives a larger cumulative estimate; whether recovery
  occurs, and how much, is not assessed here.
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
  although Tham JLM, Ng SP, Khor R, et al. (*J Clin Med*.
  2024;13(11):3020. [PMID:38892731](https://pubmed.ncbi.nlm.nih.gov/38892731/),
  section 5.1) prefer "a gap of more than two years from their initial
  radiotherapy, but definitely more than six months from their previous
  treatment" and weigh other selection factors. The SBRT option's own
  dose facts are a departmental protocol, unpublished; Echevarria MI,
  Yang GQ, Chen DT, et al. (*Int J Radiat Oncol Biol Phys*.
  2023;117(2):341-347.
  [PMID:37105404](https://pubmed.ncbi.nlm.nih.gov/37105404/)) tested a
  different schedule, 6-8 Gy x 5 every other day with cisplatin
  15 mg/m2 before every fraction. The Quad-Shot option
  is displayed from 3 years; that filter is a departmental rule whose
  three years are longer than the trial's exclusion of radiation therapy
  to the planned target region within 30 days of registration
  (NCT04454489, protocol version 26 June 2023, section 3.2.1). The
  clinician assessment of prior head and neck radiotherapy (section
  3.2.2) and the trial's other eligibility criteria are separate matters
  and are not modelled. The dose facts returned for the option (3.7 Gy
  twice daily at least 6 h apart, 14.8 Gy per cycle, up to 44.4 Gy in three
  cycles; sections 4.3.3 and 4.3.6, and Hughes RT, Smith S, Lycan TW Jr,
  et al. *JAMA Otolaryngol Head Neck Surg*. 2026;152(8):768-775.
  [PMID:42313403](https://pubmed.ncbi.nlm.nih.gov/42313403/)) are what
  enters the calculation; immunotherapy timing does not.
* Cumulative EQD2 uses alpha/beta = 3 Gy; see the function docstring for
  the discussion of alternative values (the QUANTEC cord review reports
  about 0.87 Gy fitted to Schultheiss's human cervical-cord data,
  [PMID:18243570](https://pubmed.ncbi.nlm.nih.gov/18243570/); Nieder 2006
  used 2 Gy) and how to calculate with them.
* Each prior course passed to `cumulative_bed` is a
  `(dose_per_fx, n_fractions, ser)` tuple with an explicit SER, and the
  gap repair is applied once to their combined BED. `ser_adjusted_dose`
  applies a caller-supplied SER that is a research assumption, not
  clinical guidance. The helpers validate their inputs before any
  arithmetic and raise `ValueError` for a negative or non-finite dose,
  a non-whole fraction count, a non-positive SER and a negative or
  non-finite gap; `ser_adjusted_dose` checks the dose and the ratio
  before multiplying them, so a negative dose and a negative ratio can
  no longer cancel and a zero ratio can no longer return 0 Gy. Zero
  physical dose is accepted.
