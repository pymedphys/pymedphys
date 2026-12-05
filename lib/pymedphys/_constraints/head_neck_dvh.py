# Copyright (C) 2026 Guopei Zhu
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Head & Neck DVH constraint library.

Each limit carries its own source in HEAD_NECK_CONSTRAINTS: published
values name the publication and table where available; values without a
published source are labelled as departmental planning targets. Each
organ also records the role its source gives to the checked number
(``source_role``) separately from the local hard/soft grading, and names
any departmental grading that departs from that role.
Clinical source: Shanghai Ninth People's Hospital Head & Neck RT Series
GitHub: https://github.com/antica1
"""

import math
from enum import Enum
from fractions import Fraction
from .head_neck_constraints import HEAD_NECK_CONSTRAINTS, REIRRADIATION_REGIMENS

# ── Constants ─────────────────────────────────────────────

ALPHA_BETA_LATE = 3  # Gy (default for late endpoints in this module; see
# compare_reirradiation_eqd2 for the alpha/beta discussion)


class ViolationLevel(Enum):
    PASS = "pass"  # within limit
    NEAR_LIMIT = "near_limit"  # soft-level limit exceeded by <10%
    SOFT_FAIL = "soft_fail"  # soft-level limit exceeded by 10-30%, negotiable
    HARD_FAIL = "hard_fail"  # soft-level limit exceeded by >30%, or ANY exceedance of a hard-level constraint


class Modality(Enum):
    """Fractionation scheme of the plan being checked.

    ``CONVENTIONAL`` selects the conventional-fractionation rows (1.8-2.0
    Gy per fraction; schedules such as 30-33 or 35 daily fractions are
    examples, not a built-in restriction). The checker receives no fraction
    count, so whether the table's conventional limits apply to a given
    schedule follows the applicable organ-specific protocol.
    ``CONVENTIONAL`` describes fractionation alone and does not by itself
    identify the radiation type. The conventional limits in the constraint
    table are photon limits. A proton or mixed-beam plan is assessed against
    its own protocol, in the dose quantity that protocol specifies: absorbed
    dose in Gy is not Gy(RBE), and at a constant relative biological
    effectiveness of 1.1 a 50 Gy absorbed maximum corresponds to 55 Gy(RBE).
    """

    CONVENTIONAL = "conventional"  # 1.8-2.0 Gy/fx (e.g. 30-35 fx; see docstring)
    SBRT_1FX = "sbrt_1fx"
    SBRT_3FX = "sbrt_3fx"
    SBRT_5FX = "sbrt_5fx"


# ── BED Calculation ───────────────────────────────────────


def bed(dose_per_fx: float, n_fractions: int, alpha_beta: float) -> float:
    """Biological Effective Dose: BED = n * d * (1 + d / (alpha/beta)).

    Parameters
    ----------
    dose_per_fx : float
        Dose per fraction in Gy.
    n_fractions : int
        Number of fractions.
    alpha_beta : float
        Tissue alpha/beta ratio in Gy.

    Returns
    -------
    float
        BED in Gy.

    Raises
    ------
    ValueError
        If the dose per fraction is negative or not finite, the fraction
        count is not a positive whole number, or alpha/beta is not a
        positive finite number.
    """
    _require_dose(dose_per_fx, "dose_per_fx")
    if (
        isinstance(n_fractions, bool)
        or not _is_valid_number(n_fractions)
        or n_fractions <= 0
        or n_fractions != int(n_fractions)
    ):
        raise ValueError(
            f"n_fractions must be a positive whole number, got {n_fractions!r}"
        )
    if not _is_valid_number(alpha_beta) or alpha_beta <= 0:
        raise ValueError(
            f"alpha_beta must be a finite positive number of Gy, got {alpha_beta!r}"
        )
    return int(n_fractions) * dose_per_fx * (1 + dose_per_fx / alpha_beta)


def eqd2(bed_value: float, alpha_beta: float) -> float:
    """Equivalent dose in 2 Gy fractions: EQD2 = BED / (1 + 2 / (alpha/beta)).

    Parameters
    ----------
    bed_value : float
        Biological effective dose in Gy.
    alpha_beta : float
        Tissue alpha/beta ratio in Gy.

    Returns
    -------
    float
        Equivalent dose in Gy.

    Raises
    ------
    ValueError
        If the BED is negative or not finite, or alpha/beta is not a
        positive finite number.
    """
    if not _is_valid_number(bed_value) or bed_value < 0:
        raise ValueError(
            f"bed_value must be a finite non-negative number of Gy, got {bed_value!r}"
        )
    if not _is_valid_number(alpha_beta) or alpha_beta <= 0:
        raise ValueError(
            f"alpha_beta must be a finite positive number of Gy, got {alpha_beta!r}"
        )
    return bed_value / (1 + 2 / alpha_beta)


def ser_adjusted_dose(physical_dose: float, ser: float = 1.0) -> float:
    """Apply a caller-supplied Sensitizer Enhancement Ratio (SER).

    SER here is a research assumption, not clinical guidance. The default of
    1.0 applies no enhancement.

    Parameters
    ----------
    physical_dose : float
        Physical dose in Gy.
    ser : float, optional
        Enhancement ratio supplied by the caller. Published dose-modifying
        factors exist for named agents in specific experimental models
        (e.g. the anti-TIP1 ADC of Lewis CD et al., Clin Cancer Res
        2021;27(11):3224-3233, PMID:34074654, in A549/H1299 NSCLC
        models), but no class-wide SER range is established for
        cisplatin, cetuximab, immunotherapy or ADCs, in particular none
        for head-and-neck normal tissues. Clinical outcome improvements
        do not determine a physical-dose multiplier, so this module
        states no recommended value: callers must supply and cite their
        own assumption.

    Returns
    -------
    float
        SER-adjusted dose in Gy.

    Raises
    ------
    ValueError
        If the physical dose is not a finite non-negative number (zero is
        accepted), or the ratio is not a finite positive number. Both
        inputs are validated before they are multiplied, so a negative
        dose and a negative ratio can no longer cancel into a positive
        result and a ratio of 0 can no longer return 0 Gy.

    Notes
    -----
    No prospective clinical data establish a general SER for ADCs or
    immunotherapy in head-and-neck normal tissues, and tumour-derived SERs
    must not be applied to normal-tissue BED without tissue-specific
    evidence. Callers should state which assumption they are using.
    """
    _require_dose(physical_dose, "physical_dose")
    _require_ser(ser)
    return physical_dose * ser


def cumulative_bed(
    regimens: list[tuple[float, int, float]],
    gap_years: float = 0,
    alpha_beta: float = ALPHA_BETA_LATE,
    gap_repair: bool = True,
) -> float:
    """Cumulative BED of prior courses with a gap-repair correction.

    Parameters
    ----------
    regimens : list of (dose_per_fx, n_fractions, ser) tuples
        The courses to sum. Every regimen passed here is treated as a PRIOR
        course; the gap repair is applied to their combined total. Deliver
        any new course outside this function (see compare_reirradiation_eqd2).
        Each tuple requires an explicit SER (pass 1.0 for none); see
        ser_adjusted_dose for why a non-unit SER is a caller-supplied
        research assumption.
    gap_years : float, optional
        Time elapsed since the prior course(s). Must be finite.
    alpha_beta : float, optional
        Tissue alpha/beta ratio in Gy.
    gap_repair : bool, optional
        Apply the gap-repair fraction to the total.

    Returns
    -------
    float
        Cumulative BED in Gy.

    Raises
    ------
    ValueError
        If ``regimens`` is empty or holds tuples of another length than
        three, a dose per fraction is not a finite non-negative number, a
        SER is not a positive finite number, the fraction count is out of
        domain (see ``bed``), or the gap is negative or not finite. Dose
        and SER are validated before any multiplication.

    Notes
    -----
    Gap-repair estimates for late-responding tissue (departmental heuristic,
    not clinically validated):
    <6 months 0%; 6 to <12 months 30%; 1 to <2 years 50%; >=2 years 70%.
    """
    if not isinstance(regimens, (list, tuple)) or not regimens:
        raise ValueError(
            "regimens must be a non-empty list of (dose_per_fx, n_fractions, ser) tuples"
        )
    for item in regimens:
        if not isinstance(item, (list, tuple)) or len(item) != 3:
            raise ValueError(
                "each regimen must be a (dose_per_fx, n_fractions, ser) tuple; "
                f"the SER is required explicitly (1.0 for none), got {item!r}"
            )
        # Validate before multiplying: dose and SER are checked separately
        # so that (True, 30, 1.0) or (-4, 30, -1.0) never reach bed().
        _require_dose(item[0], "dose_per_fx")
        _require_ser(item[2])
    if not _is_valid_number(gap_years) or gap_years < 0:
        raise ValueError(
            f"gap_years must be a finite non-negative number of years, got {gap_years!r}"
        )
    total_bed = sum(
        bed(ser_adjusted_dose(d, ser), n, alpha_beta) for d, n, ser in regimens
    )

    if gap_repair and gap_years > 0:
        if gap_years < 0.5:
            repair = 0.0
        elif gap_years < 1.0:
            repair = 0.30
        elif gap_years < 2.0:
            repair = 0.50
        else:
            repair = 0.70
        total_bed *= 1 - repair

    return total_bed


# ── Constraint Checking ───────────────────────────────────


def _out_of_domain(metric_key: str, value: float) -> bool:
    """Doses are non-negative; volume percentages lie in [0, 100]."""
    if metric_key.startswith("v"):  # e.g. v60 is a volume percentage
        return value < 0 or value > 100
    return value < 0


def _is_valid_number(value) -> bool:
    """True only for finite, real measurements (not bool/NaN/inf/str)."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
    )


def _require_dose(value, name: str) -> None:
    """Finite, real, non-negative Gy (bool/NaN/inf/str/negative rejected)."""
    if not _is_valid_number(value) or value < 0:
        raise ValueError(
            f"{name} must be a finite non-negative number of Gy, got {value!r}"
        )


def _require_ser(value, name: str = "ser") -> None:
    """Finite, real, positive ratio (bool/NaN/inf/zero/negative rejected)."""
    if not _is_valid_number(value) or value <= 0:
        raise ValueError(f"{name} must be a finite positive number, got {value!r}")


def _exact_excess_pct(measured: float, limit: float) -> Fraction:
    """Exact excess in percent as a rational number; grading compares this.

    Both values are first rounded to nine decimal places - far below any
    measurement precision - so that floating-point noise at a boundary
    (26 * 1.3 evaluates to 33.800000000000004) is treated as the 33.8 the
    caller meant. The ratio is then formed with exact rational arithmetic,
    so the caller's active ``decimal`` context (precision, rounding mode
    or traps) cannot change a comparison. This is a numerical guard
    applied to every comparison, not a clinical tolerance.
    """
    m = Fraction(repr(round(float(measured), 9)))
    lim = Fraction(repr(round(float(limit), 9)))
    return (m - lim) / lim * 100


def _grading_policy(constraint: dict, modality: Modality) -> str:
    """Local grading for the modality actually checked.

    A departmental departure from the source role is named only for the
    modality it describes; every other modality gets the organ's own grade.
    """
    note = constraint.get("grading_notes", {}).get(modality.value)
    if note:
        return note
    if constraint["level"] == "hard":
        return "hard-level (departmental policy): any exceedance fails the plan"
    return (
        "soft-level (departmental policy): graded by excess over the limit; "
        "more than 30% escalates to a hard failure"
    )


def check_constraint(
    oar_name: str, modality: Modality, metrics: dict[str, float]
) -> dict:
    """Check a single OAR against the limits for the requested modality.

    Parameters
    ----------
    oar_name : str
        Key from HEAD_NECK_CONSTRAINTS.
    modality : Modality
        Fractionation scheme whose limits are to be applied. Conventional
        limits are never borrowed for SBRT, and they are photon limits: a
        proton or mixed-beam plan is assessed against its own protocol, in
        the dose quantity that protocol specifies (absorbed dose in Gy is
        not Gy(RBE)).
    metrics : dict of str to float
        Measured values, e.g. {"dmax": 47.2}. Every metric defined for this
        OAR under this modality must be present and finite, otherwise the
        check is incomplete.

    Returns
    -------
    dict
        For an evaluated check: ``oar``, ``level``, ``violations``,
        ``overall``, ``source``, ``source_role`` (the role the cited source
        gives to the checked number) and ``grading_policy`` (the local
        hard/soft grading; a departmental departure from the source role
        is named only for the modality it describes, other modalities get
        the organ's own grade). ``structure`` is added when the cited
        source prescribes which anatomical structure must be measured
        (e.g. cord PRV vs bony canal) and ``missing`` when a required
        metric was absent or invalid. A ``not_evaluated`` result carries
        ``oar``, ``level``, an empty ``violations`` list, ``overall``,
        ``reason``, ``source`` and ``source_role`` - and no
        ``grading_policy``, because nothing was graded. An unknown OAR
        returns ``oar``, ``error`` and ``overall`` only.
        ``overall`` is one of:

        - ``hard_fail``: ANY exceedance of a hard-level constraint, or
          more than 30% over a soft-level limit.
        - ``soft_fail``: 10% or more, up to and including 30%, over a
          soft-level limit.
        - ``near_limit``: any positive excess below 10% over a soft-level
          limit.
        - ``incomplete``: a required metric was missing or not a finite
          number (e.g. NaN). An incomplete check is never a pass.
        - ``not_evaluated``: no limit is defined for this modality.
        - ``error``: unknown OAR name.
        - ``pass``: all supplied values within limits.

        Every violation carries ``excess_pct`` (the excess over the limit
        in percent, rounded to two decimals for display) and ``level``.
        The level is decided on the exact ratio of excess to limit, not
        on the displayed number, and every positive excess is classified
        (there is no display tolerance). The supplied values are rounded
        to nine decimal places before the exceedance test and the ratio
        are formed, so floating-point noise at a boundary
        (33.800000000000004 against 26 Gy) is treated as 33.8, and the
        ratio is formed with exact rational arithmetic, so the caller's
        active ``decimal`` context (``prec``, rounding mode or traps)
        cannot change a decision - numerical guards applied to every
        comparison, not a clinical tolerance.
    """
    if oar_name not in HEAD_NECK_CONSTRAINTS:
        return {"oar": oar_name, "error": "unknown OAR", "overall": "error"}

    constraint = HEAD_NECK_CONSTRAINTS[oar_name]

    if modality.value not in constraint:
        return {
            "oar": oar_name,
            "level": constraint["level"],
            "violations": [],
            "overall": "not_evaluated",
            "reason": (
                f"no '{modality.value}' limit defined for {oar_name}; "
                "conventional limits are not applied to SBRT"
            ),
            "source": constraint["source"],
            "source_role": constraint.get("source_role", {}).get(modality.value),
        }

    limits = constraint[modality.value]
    is_hard_oar = constraint["level"] == "hard"

    violations = []
    missing = []

    for metric_key, limit_value in limits.items():
        if metric_key == "unit":
            continue
        if metric_key not in metrics:
            missing.append(metric_key)
            continue
        measured = metrics[metric_key]
        if not _is_valid_number(measured):
            missing.append(f"{metric_key} (invalid value: {measured!r})")
            continue
        if _out_of_domain(metric_key, measured):
            missing.append(f"{metric_key} (out of range: {measured!r})")
            continue
        # Both the exceedance test and the category use the exact rational
        # ratio of excess to limit (independent of the caller's decimal
        # context); the reported excess_pct is that ratio rounded for
        # display only.
        exact = _exact_excess_pct(measured, limit_value)
        if exact > 0:
            excess_pct = round(float(exact), 2)
            if is_hard_oar:
                # Any exceedance of a hard constraint is a hard fail; the
                # percentage over the limit is still reported as info.
                level = ViolationLevel.HARD_FAIL
            elif exact > 30:
                level = ViolationLevel.HARD_FAIL
            elif exact >= 10:
                level = ViolationLevel.SOFT_FAIL
            else:
                # exact > 0 here: any positive excess below 10%
                level = ViolationLevel.NEAR_LIMIT
            violations.append(
                {
                    "metric": metric_key,
                    "limit": limit_value,
                    "value": measured,
                    "excess_pct": excess_pct,
                    "level": level.value,
                    "source_criterion": "exceeded",
                }
            )

    if missing:
        # A check that was not performed cannot be reported as a pass.
        overall = "incomplete"
    elif not violations:
        overall = ViolationLevel.PASS.value
    else:
        levels = [ViolationLevel(v["level"]) for v in violations]
        if ViolationLevel.HARD_FAIL in levels:
            overall = ViolationLevel.HARD_FAIL.value
        elif ViolationLevel.SOFT_FAIL in levels:
            overall = ViolationLevel.SOFT_FAIL.value
        else:
            overall = ViolationLevel.NEAR_LIMIT.value

    result = {
        "oar": oar_name,
        "level": constraint["level"],
        "violations": violations,
        "overall": overall,
        "source": constraint["source"],
        "source_role": constraint.get("source_role", {}).get(modality.value),
        "grading_policy": _grading_policy(constraint, modality),
    }
    structure = constraint.get("required_structure", {}).get(modality.value)
    if structure is not None:
        result["structure"] = structure
    if missing:
        result["missing"] = missing
    return result


def _check_parotid_pair_quantec(metrics: dict[str, dict[str, float]]) -> dict | None:
    """QUANTEC paired-gland parotid rule (Deasy et al., IJROBP 2010;76(3 Suppl):S58-63, PMID 20171519).

    Meaningful only for conventional fractionation (QUANTEC derived the
    physical-dose rule at ~1.8-2 Gy/fx); check_plan calls this for
    Modality.CONVENTIONAL only and returns None for SBRT modalities.

    At least one parotid gland spared to mean <20 Gy, OR both glands spared
    to mean <25 Gy, usually avoids severe long-term xerostomia. Applied
    jointly to both glands; the per-gland departmental targets in
    HEAD_NECK_CONSTRAINTS are separate planning targets. The result names
    the endpoint neutrally and reports whether the rule is met; it makes
    no outcome statement when the rule is not.

    Returns None unless both glands carry a finite, in-domain dmean
    (negative means are invalid; a mean of zero is valid).
    """
    try:
        contra = metrics["parotid_contralateral"]["dmean"]
        ipsi = metrics["parotid_ipsilateral"]["dmean"]
    except (KeyError, TypeError):
        return None
    if not (_is_valid_number(contra) and _is_valid_number(ipsi)):
        return None
    if _out_of_domain("dmean", contra) or _out_of_domain("dmean", ipsi):
        return None
    pair_pass = (
        _exact_excess_pct(min(contra, ipsi), 20.0) < 0
        or _exact_excess_pct(max(contra, ipsi), 25.0) < 0
    )
    return {
        "rule": "QUANTEC: at least one parotid gland mean < 20 Gy, or both glands mean < 25 Gy",
        "endpoint": (
            "QUANTEC 2010 salivary glands: severe long-term xerostomia "
            "(population-level; the favourable observation holds only when "
            "the rule is met)"
        ),
        "contralateral_dmean": contra,
        "ipsilateral_dmean": ipsi,
        "pass": pair_pass,
        "source": "QUANTEC 2010 (Deasy et al., IJROBP 76(3 Suppl):S58-63, PMID 20171519)",
    }


def check_plan(modality: Modality, metrics: dict[str, dict[str, float]]) -> dict:
    """Check caller-supplied dose-volume measurements against head & neck constraints.

    Parameters
    ----------
    modality : Modality
        Fractionation scheme of the plan being checked.
    metrics : dict of str to dict of str to float
        Measured values per OAR, e.g.
        {"spinal_cord": {"dmax": 43.0}, "brainstem": {"dmax": 52.0}}. Only
        the organs supplied by the caller are checked, and a pass covers
        only those supplied measurements. Measurements must be the
        physical dose or volume defined by each source's limit (for
        example physical D0.035 cc in Gy or V60 in percent), never BED- or
        fractionation-adjusted values; the function takes no correction
        or adjustment argument. Use ``bed`` / ``eqd2`` for biological
        calculations separately.

        The conventional limits in the table are photon limits. A proton
        or mixed-beam plan is assessed against its own protocol, in the
        dose quantity that protocol specifies: absorbed dose in Gy is not
        Gy(RBE), and at a constant relative biological effectiveness of
        1.1 a 50 Gy absorbed maximum corresponds to 55 Gy(RBE).

    Returns
    -------
    dict
        ``plan_pass`` is True only when every requested check completed and
        no hard constraint was exceeded. ``plan_status`` is ``pass``,
        ``fail`` or ``incomplete``. ``hard_fails``, ``soft_fails``,
        ``near_limits``, ``incomplete`` and ``all_results`` hold the
        per-OAR results; ``incomplete`` collects missing/invalid metrics,
        unknown OARs and modalities with no defined limit. Known
        violations are reported independently of completeness: an organ
        with a known exceedance whose other required measurements are
        missing appears in both the matching violation list and
        ``incomplete``. ``reason`` is present only for empty input.
        Per-OAR result shapes (the same objects appear in
        ``all_results``):

        - evaluated (``pass``, ``near_limit``, ``soft_fail``,
          ``hard_fail``): ``oar``, ``level``, ``violations``, ``overall``,
          ``source``, ``source_role`` (the role the cited source gives to
          the checked number - mandatory limit, optimal target,
          departmental selection; never None here) and ``grading_policy``
          (the local hard/soft grading); ``structure`` when the source
          prescribes a contour; no ``missing`` key.
        - ``incomplete``: the same keys as an evaluated result plus
          ``missing`` (the absent or invalid metrics); ``violations`` may
          still hold known exceedances.
        - ``not_evaluated``: ``oar``, ``level``, an empty ``violations``
          list, ``overall``, ``reason``, ``source`` (the organ's provenance
          text) and ``source_role`` (set to None); no ``grading_policy``,
          ``structure`` or ``missing``.
        - ``error`` (unknown OAR): ``oar``, ``error`` and ``overall``
          only.

        ``source_role`` is None exactly for ``not_evaluated`` results and
        is absent for ``error`` results; a report builder should use
        ``.get()`` for ``grading_policy``, ``structure``, ``missing`` and
        ``reason``. Every violation carries ``source_criterion`` equal to
        ``exceeded``, so a soft-graded exceedance is visible as an
        exceedance of the source number even when the plan still passes.
        ``parotid_pair_quantec`` reports the QUANTEC paired-gland rule when
        both parotids are supplied under CONVENTIONAL fractionation
        (informational; it does not change ``plan_pass``). It is None for
        SBRT modalities - the QUANTEC physical-dose rule is derived from
        conventional ~1.8-2 Gy/fx - and when either gland is missing or
        out of domain (a negative mean is invalid; zero is valid).

    Example
    -------
    >>> metrics = {"spinal_cord": {"dmax": 47.0}, "brainstem": {"dmax": 53.0},
    ...            "parotid_contralateral": {"dmean": 24.0}}
    >>> result = check_plan(Modality.CONVENTIONAL, metrics)
    >>> # the spinal cord hard constraint (45 Gy) is exceeded
    >>> result["plan_pass"]
    False
    >>> # a result covers only the measurements supplied; empty
    >>> # input can never be certified as passing
    >>> check_plan(Modality.CONVENTIONAL, {})["plan_status"]
    'incomplete'
    """
    if not metrics:
        # Nothing was checked, so nothing can be certified as passing.
        return {
            "plan_pass": False,
            "plan_status": "incomplete",
            "hard_fails": [],
            "soft_fails": [],
            "near_limits": [],
            "incomplete": [],
            "all_results": [],
            "parotid_pair_quantec": None,
            "modality": modality.value,
            "reason": (
                "empty input: no measurements supplied; a pass covers "
                "only the measurements provided"
            ),
        }

    results = []
    hard_fails, soft_fails, near_limits, incomplete = [], [], [], []

    for oar_name, oar_metrics in metrics.items():
        r = check_constraint(oar_name, modality, oar_metrics)
        results.append(r)

        # Known violations stay visible even when other required
        # measurements of the same organ are missing: the exceedance and
        # the incompleteness are reported independently, so an organ with
        # a known hard failure appears in both lists.
        levels = {v["level"] for v in r.get("violations", [])}
        if "hard_fail" in levels:
            hard_fails.append(r)
        elif "soft_fail" in levels:
            soft_fails.append(r)
        elif "near_limit" in levels:
            near_limits.append(r)
        if r["overall"] in ("incomplete", "not_evaluated", "error"):
            # missing/invalid metrics, unknown OARs, unsupported modality
            incomplete.append(r)

    if hard_fails:
        plan_status = "fail"
    elif incomplete:
        plan_status = "incomplete"
    else:
        plan_status = "pass"

    return {
        "plan_pass": plan_status == "pass",
        "plan_status": plan_status,
        "hard_fails": hard_fails,
        "soft_fails": soft_fails,
        "near_limits": near_limits,
        "incomplete": incomplete,
        "all_results": results,
        "parotid_pair_quantec": (
            _check_parotid_pair_quantec(metrics)
            if modality == Modality.CONVENTIONAL
            else None
        ),
        "modality": modality.value,
    }


def compare_reirradiation_eqd2(
    prior_dose: float, prior_fractions: int, gap_years: float
) -> list[dict]:
    """Nominal prescription-level comparison of re-irradiation options.

    Returns, for each departmental option whose display gap filter admits
    ``gap_years``, the cumulative EQD2 (alpha/beta = 3 Gy) of the prior
    course (gap-repair adjusted) plus the option at the dose and fraction
    count it lists, compared with a departmental reference value. This is a
    calculation under the assumptions listed below, not a clinical
    eligibility or screening decision: it does not assess organ dose,
    old/new field overlap or tissue recovery, and ``below_reference_eqd2``
    is not a safety statement.

    Parameters
    ----------
    prior_dose : float
        Total prescription dose of the prior course in Gy.
    prior_fractions : int
        Number of fractions of the prior course.
    gap_years : float
        Years since the prior course.

    Returns
    -------
    list of dict
        One entry per displayed option, sorted by ``cumulative_eqd2``:
        ``regimen``, ``prescription``, ``new_course_total_dose_gy``,
        ``new_course_eqd2``, ``prior_residual_eqd2``, ``cumulative_eqd2``,
        ``reference_eqd2``, ``reference_basis``, ``gap_basis``,
        ``below_reference_eqd2`` and ``evidence``.

    Raises
    ------
    ValueError
        If the prior dose or time gap is not finite, the prior dose is not
        positive, the gap is negative, or the fraction count is not a
        positive whole number.

    Notes
    -----
    Assumptions, and the direction in which each can err:

    - The prior course is assumed to have delivered its prescription dose
      to the organ at risk. Whether that over- or underestimates the prior
      term depends on the prior dose distribution in the region the new
      fields cover: for a nominal 60 Gy prescription, a region that
      received 66 Gy contributes more than the estimate assumes, a region
      that received 20 Gy contributes less. Actual organ doses and old/new
      field overlap are not known to this function and must be judged
      separately per organ.
    - Prior-course gap repair (late tissue) uses cumulative_bed():
      <6 mo 0%, 6 to <12 mo 30%, 1 to <2 yr 50%, >=2 yr 70% - a
      departmental heuristic without clinical validation. It moves the
      result materially: a 60 Gy / 30 fx prior course leaves 30 Gy EQD2 at
      one year and 18 Gy EQD2 at two years, which changes the built-in
      conventional example from 60.0 to 48.0 Gy EQD2 cumulative. The
      international consensus on re-irradiation for recurrent head and
      neck squamous cell carcinoma (Biau et al., Lancet Oncol 2026,
      PMID 42372755) states, in its Recovery modelling section (p e356),
      that "Unless robust evidence supports such recovery, a conservative
      approach should be used and cumulative doses should be considered
      additive for high-risk organs at risk". Its recommendations are not
      reproduced or implemented here. Treat this comparison as a
      first-order number only.
    - No recovery is credited within or after the new course. Relative to
      a calculation that credits positive recovery, with the other
      assumptions fixed, this gives a larger cumulative estimate; whether
      recovery occurs, and how much, is not assessed here.
    - The LQ calculation assumes complete sublethal damage repair between
      fractions. For twice-daily options (Quad-Shot: 3.7 Gy BID, >=6 h
      apart) incomplete repair raises the biological effect, so the
      Quad-Shot estimate can be LOW: with an assumed 3-hour repair
      half-time, each same-day pair adds about 2.3 Gy BED
      (2 d^2 / (alpha/beta) x 2^(-6 h / 3 h)), roughly 8.2 Gy EQD2 over the
      six pairs of the three-cycle course (Dale 1986, PMID 3756389;
      illustrative sensitivity, not computed here).
    - ``reference_eqd2`` values are departmental references, not
      organ-specific tolerance limits - e.g. spinal cord and brainstem
      re-irradiation tolerances differ and must be checked separately.
      They are illustrative: the listed three-cycle Quad-Shot course
      alone contributes about 59.5 Gy EQD2, so its flag is False against
      the 50 Gy departmental reference at every gap.
    - alpha/beta = 3 Gy is fixed here. The choice is debatable: the QUANTEC
      spinal cord review (Kirkpatrick et al. 2010, PMID 20171517) reports an
      alpha/beta of about 0.87 Gy fitted to Schultheiss's human
      cervical-cord data (PMID 18243570), and Nieder et al. 2006 used 2 Gy
      for cervical/thoracic cord; it materially moves cumulative EQD2.
      Callers computing their own totals can use
      cumulative_bed(alpha_beta=...).
    - ``min_gap_years`` only filters which options are displayed. Those
      filters are departmental display rules, documented per option in
      ``gap_basis``, not eligibility criteria.
    """
    if not _is_valid_number(prior_dose) or prior_dose <= 0:
        raise ValueError(
            f"prior_dose must be a finite positive number of Gy, got {prior_dose!r}"
        )
    if not _is_valid_number(gap_years) or gap_years < 0:
        raise ValueError(
            f"gap_years must be a finite non-negative number of years, got {gap_years!r}"
        )
    if (
        isinstance(prior_fractions, bool)
        or not _is_valid_number(prior_fractions)
        or prior_fractions <= 0
        or prior_fractions != int(prior_fractions)
    ):
        raise ValueError(
            f"prior_fractions must be a positive whole number, got {prior_fractions!r}"
        )
    prior_fractions = int(prior_fractions)

    residual_bed = cumulative_bed(
        [(prior_dose / prior_fractions, prior_fractions, 1.0)],
        gap_years,
        ALPHA_BETA_LATE,
        True,
    )
    residual_eqd2 = eqd2(residual_bed, ALPHA_BETA_LATE)

    results = []
    for regimen in REIRRADIATION_REGIMENS.values():
        if gap_years < regimen["min_gap_years"]:
            continue

        n_fx = regimen["fractions_per_cycle"] * regimen["cycles"]
        new_bed = bed(regimen["dose_per_fx"], n_fx, ALPHA_BETA_LATE)
        new_eqd2 = eqd2(new_bed, ALPHA_BETA_LATE)
        cumulative_eqd2 = eqd2(residual_bed + new_bed, ALPHA_BETA_LATE)
        reference = regimen["reference_eqd2"]

        results.append(
            {
                "regimen": regimen["name"],
                "prescription": regimen["prescription"],
                "new_course_total_dose_gy": round(regimen["dose_per_fx"] * n_fx, 1),
                "new_course_eqd2": round(new_eqd2, 1),
                "prior_residual_eqd2": round(residual_eqd2, 1),
                "cumulative_eqd2": round(cumulative_eqd2, 1),
                "reference_eqd2": reference,
                "reference_basis": (
                    "departmental reference (not a validated clinical "
                    "threshold or organ tolerance)"
                ),
                "gap_basis": regimen["gap_basis"],
                "below_reference_eqd2": cumulative_eqd2 < reference,
                "evidence": regimen["evidence"],
            }
        )

    return sorted(results, key=lambda x: x["cumulative_eqd2"])
