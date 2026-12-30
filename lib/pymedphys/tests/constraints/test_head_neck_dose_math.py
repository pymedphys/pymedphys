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
#
# Tests for the dose arithmetic of pymedphys._constraints.head_neck_dvh
# (BED / EQD2 / SER helpers, the nominal re-irradiation comparison) and
# for the provenance strings of the regimen data.
# Shanghai Ninth People's Hospital Head & Neck RT Series
#
# Coverage: arithmetic against independently derived values; helper input
# domains (validated before any multiplication); the comparison's option
# sets, strict reference flags and display filters; documented assumptions
# and trial attribution of the Quad-Shot regimen.

import pytest

from pymedphys._constraints.head_neck_dvh import (
    HEAD_NECK_CONSTRAINTS,
    REIRRADIATION_REGIMENS,
    Modality,
    bed,
    check_constraint,
    check_plan,
    compare_reirradiation_eqd2,
    cumulative_bed,
    eqd2,
    ser_adjusted_dose,
)


TIGHT = dict(rel=1e-12)  # tolerance suited to double-precision arithmetic


class TestBED:
    """BED / EQD2 arithmetic against values derived by hand:
    BED = n d (1 + d / (alpha/beta));  EQD2 = BED (alpha/beta) / (alpha/beta + 2)."""

    def test_bed_conventional(self):
        # 30 x 2 Gy, alpha/beta 3: 60 x (1 + 2/3) = 100
        assert bed(2.0, 30, 3) == pytest.approx(100.0, **TIGHT)

    def test_bed_sbrt(self):
        # 6 x 3.5 Gy, alpha/beta 10: 21 x 1.35 = 28.35
        assert bed(3.5, 6, 10) == pytest.approx(28.35, **TIGHT)

    def test_eqd2_conversion(self):
        # BED3 100 -> 100 x 3 / 5 = 60
        assert eqd2(100.0, 3) == pytest.approx(60.0, **TIGHT)

    def test_eqd2_tumor(self):
        # BED10 28.35 -> 28.35 x 10 / 12 = 23.625
        assert eqd2(bed(3.5, 6, 10), 10) == pytest.approx(23.625, **TIGHT)

    def test_ser_default(self):
        assert ser_adjusted_dose(3.5) == pytest.approx(3.5, **TIGHT)

    def test_ser_enhancement(self):
        assert ser_adjusted_dose(3.5, 1.2) == pytest.approx(4.2, **TIGHT)
        assert ser_adjusted_dose(3.5, 1.5) == pytest.approx(5.25, **TIGHT)

    def test_cumulative_bed_no_gap(self):
        assert cumulative_bed([(2.0, 30, 1.0)], 0, 3, True) == pytest.approx(
            100.0, **TIGHT
        )

    def test_cumulative_bed_2yr_gap(self):
        # >=2 yr boundary -> 70% repair credited: 100 x 0.3 = 30
        assert cumulative_bed([(2.0, 30, 1.0)], 2.0, 3, True) == pytest.approx(
            30.0, **TIGHT
        )


class TestReirradiationComparison:
    """Nominal prescription-level comparison: listed doses, display filters,
    assumptions. Expected EQD2 values are derived by hand from
    BED = D x (alpha/beta + d) / (alpha/beta) and EQD2 = BED x 3/5 at
    alpha/beta = 3 Gy, without calling bed()/eqd2()."""

    def test_2yr_gap_60gy(self):
        options = compare_reirradiation_eqd2(60, 30, 2.0)
        names = [r["regimen"] for r in options]
        assert "Conventional 2 Gy/fx" in names
        assert len(options) >= 2

    def test_recent_rt_limited(self):
        options = compare_reirradiation_eqd2(60, 30, 0.3)  # only 3 months
        names = [r["regimen"] for r in options]
        assert "Conventional 2 Gy/fx" in names  # no gap filter
        assert "Quad-Shot" not in " ".join(names)  # display filter >=3 yr

    def test_sbrt_display_filter_is_inclusive_and_labelled_local(self):
        """The 2-year filter is a local inclusive display rule;
        Tham et al. prefer more than two years from the initial course."""
        key = "SBRT 5.5 Gy x 5 (departmental)"
        at = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 2.0)}
        assert key in at
        assert "inclusive" in at[key]["gap_basis"]
        assert (
            "more than two years from the initial radiotherapy" in at[key]["gap_basis"]
        )
        assert "departmental display rule" in at[key]["gap_basis"]
        below = [r["regimen"] for r in compare_reirradiation_eqd2(60, 30, 1.99)]
        assert key not in below

    def test_conventional_option_uses_listed_dose(self):
        """60 Gy/30 fx prior at 1 yr: BED 100 -> EQD2 60, 50% kept -> residual
        30; listed 30 Gy/15 fx adds EQD2 30; cumulative 60.0 is NOT below
        the 60 Gy departmental reference."""
        results = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 1.0)}
        conv = results["Conventional 2 Gy/fx"]
        assert conv["new_course_total_dose_gy"] == 30.0
        assert (
            conv["new_course_eqd2"]
            == conv["prior_residual_eqd2"]
            == pytest.approx(30.0, abs=0.05)
        )
        assert conv["cumulative_eqd2"] == pytest.approx(60.0, abs=0.05)
        assert conv["reference_eqd2"] == 60.0
        assert conv["below_reference_eqd2"] is False
        assert "departmental" in conv["reference_basis"]

    def test_q3w_option_uses_listed_six_cycles(self):
        """P1: Q3w lists 6 cycles (6 fx x 3.5 Gy = 21 Gy), not 3.
        21 Gy at 3.5 Gy/fx: BED = 21 x 6.5/3 = 45.5 Gy -> EQD2 = 27.3 Gy."""
        results = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 1.0)}
        q3w = results["Q3w 3.5 Gy + IO/ADC"]
        assert q3w["new_course_total_dose_gy"] == 21.0
        assert q3w["new_course_eqd2"] == pytest.approx(27.3, abs=0.05)

    def test_sbrt_course_bed_not_scaled_per_cycle(self):
        """P1: SBRT entry is one 5-fx course; its BED must not be multiplied.
        27.5 Gy at 5.5 Gy/fx: BED = 27.5 x 8.5/3 = 77.917 Gy -> EQD2 46.75 Gy.
        At 2 years the prior course keeps 30%: 100 x 0.3 x 3/5 = 18.0 Gy."""
        results = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 2.0)}
        sbrt = results["SBRT 5.5 Gy x 5 (departmental)"]
        assert sbrt["new_course_total_dose_gy"] == 27.5
        assert sbrt["new_course_eqd2"] == pytest.approx(46.75, abs=0.06)
        assert sbrt["prior_residual_eqd2"] == pytest.approx(18.0, abs=0.05)

    def test_quad_shot_full_three_cycle_course(self):
        """44.4 Gy at 3.7 Gy/fx: BED = 44.4 x 6.7/3 = 99.16 Gy -> EQD2 59.496 Gy."""
        results = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 3.0)}
        quad = results["Quad-Shot + Pembrolizumab"]
        assert quad["new_course_total_dose_gy"] == 44.4
        assert quad["new_course_eqd2"] == pytest.approx(59.496, abs=0.051)

    def test_no_safety_or_selection_label_in_output(self):
        """A nominal comparison carries no 'safe' key and no
        screening or eligibility wording."""
        for r in compare_reirradiation_eqd2(60, 30, 3.0):
            assert "safe" not in r
            assert "below_reference_eqd2" in r
            assert "reference_eqd2" in r
            dumped = str(r).lower()
            assert "screening" not in dumped
            assert "eligible" not in dumped
            assert "conservative" not in dumped

    def test_assumptions_stated_without_conservative_claim(self):
        """The docstring states the complete-repair assumption,
        the direction of its error and the unvalidated gap heuristic."""
        doc = " ".join(compare_reirradiation_eqd2.__doc__.split())
        # the quoted consensus sentence uses the word about the consensus's
        # own approach; this module must not describe its estimate that way
        quoted = (
            "Unless robust evidence supports such recovery, a conservative "
            "approach should be used and cumulative doses should be "
            "considered additive for high-risk organs at risk"
        )
        # its presence is pinned by the recovery-sentence test
        assert "conservative" not in doc.replace(quoted, "").lower()
        assert "complete sublethal damage repair" in doc
        assert "can be LOW" in doc
        assert "without clinical validation" in doc
        assert "not eligibility criteria" in doc
        assert "not a clinical" in doc and "screening decision" in doc
        assert "PMID 42372755" in doc  # Biau et al., Lancet Oncol 2026
        assert "PMID 3756389" in doc  # Dale 1986, incomplete repair
        # the direction of the prior-course error depends on the
        # prior dose distribution; recovery omission is only 'larger than'
        assert "above or below" in doc or "over- or underestimates" in doc
        assert "66 Gy" in doc and "20 Gy" in doc
        assert "with the other assumptions fixed" in doc


class TestHelperInputDomain:
    """Helpers reject out-of-domain inputs with ValueError instead of
    returning a number."""

    @pytest.mark.parametrize(
        "args",
        [
            (-4, 1, 3),
            (float("nan"), 1, 3),
            (float("inf"), 1, 3),
            (2, 0, 3),
            (2, 2.5, 3),
            (2, 1, 0),
            (2, 1, -3),
            (True, 1, 3),
        ],
    )
    def test_bed_rejects_out_of_domain(self, args):
        with pytest.raises(ValueError):
            bed(*args)

    def test_eqd2_rejects_out_of_domain(self):
        with pytest.raises(ValueError):
            eqd2(-1.0, 3)
        with pytest.raises(ValueError):
            eqd2(float("inf"), 3)
        with pytest.raises(ValueError):
            eqd2(100.0, 0)

    @pytest.mark.parametrize("gap", [float("inf"), float("nan"), -0.5])
    def test_cumulative_bed_rejects_bad_gap(self, gap):
        with pytest.raises(ValueError):
            cumulative_bed([(2.0, 30, 1.0)], gap, 3, True)

    @pytest.mark.parametrize(
        ("dose", "ser", "match"),
        [
            (4.0, 0.0, "ser must be a finite positive"),
            (4.0, -0.5, "ser must be a finite positive"),
            (4.0, float("inf"), "ser must be a finite positive"),
            (-4.0, -1.0, "physical_dose must be a finite non-negative"),
            (True, 1.0, "physical_dose must be a finite non-negative"),
            (float("nan"), 1.0, "physical_dose must be a finite non-negative"),
        ],
    )
    def test_ser_adjusted_dose_validates_before_multiplying(self, dose, ser, match):
        """The helper used to multiply first ((4.0, 0.0) gave 0 Gy)."""
        with pytest.raises(ValueError, match=match):
            ser_adjusted_dose(dose, ser)

    @pytest.mark.parametrize(
        ("regimens", "match"),
        [
            ([(True, 30, 1.0)], "dose_per_fx must be a finite non-negative"),
            ([(-4.0, 30, -1.0)], "dose_per_fx must be a finite non-negative"),
            ([(2.0, 30, 0.0)], "ser must be a finite positive"),
            ([(2.0, 30, -1.0)], "ser must be a finite positive"),
            ([(2.0, 30, True)], "ser must be a finite positive"),
            ([(2.0, 30, float("inf"))], "ser must be a finite positive"),
            ([(2.0, 30)], "each regimen must be a"),
            ([], "non-empty list"),
        ],
    )
    def test_cumulative_bed_validates_its_domain_before_multiplying(
        self, regimens, match
    ):
        """Dose and SER are checked per regimen before any multiplication; the
        SER must be given explicitly and be positive."""
        with pytest.raises(ValueError, match=match):
            cumulative_bed(regimens, 1.0)

    def test_zero_physical_dose_is_a_valid_boundary(self):
        assert ser_adjusted_dose(0.0, 1.5) == 0.0
        assert cumulative_bed([(0.0, 30, 1.0)], 1.0) == 0.0
        assert ser_adjusted_dose(4.0, 1.25) == 5.0
        assert "zero is" in ser_adjusted_dose.__doc__

    def test_cumulative_bed_applies_one_gap_to_the_combined_prior_bed(self):
        # 100 + 50 Gy BED = 150; >=2 years keeps 30% of the combined total
        combined = cumulative_bed([(2.0, 30, 1.0), (2.0, 15, 1.0)], 2.0, 3, True)
        assert combined == pytest.approx(45.0)


class TestDataProvenance:
    """Schedule and gap provenance, SER wording, brainstem contour."""

    def test_quad_shot_schedule_from_trial_protocol(self):
        """Prescription carries the NCT04454489 4.3.3/4.3.6 dose facts only
        (3.7 Gy BID >=6 h, 14.8 Gy per cycle, up to 44.4 Gy); no IO windows."""
        quad = REIRRADIATION_REGIMENS["quad_shot_io"]
        p = quad["prescription"]
        assert "3.7 Gy per fraction" in p
        assert "twice daily" in p and ">=6 h apart" in p
        assert "14.8 Gy in 4 fractions per cycle" in p
        assert "44.4 Gy in 12 fractions" in p
        assert "Q4w" not in p  # the weekly interval was unsupported
        assert "NCT04454489" in p
        assert "4.3.3" in p and "4.3.6" in p
        assert "pembrolizumab cycle" not in p  # no IO-window text

    def test_quad_shot_display_rule_is_distinct_from_trial_eligibility(self):
        """protocol = 30-day exclusion (3.2.1) + clinician
        assessment (3.2.2); the 3-year display filter is departmental and
        stricter; no 'set no minimum interval' claim remains."""
        quad = REIRRADIATION_REGIMENS["quad_shot_io"]
        ev = quad["evidence"]
        assert "30 days" in ev
        assert "3.2.1" in ev and "3.2.2" in ev
        assert "clinician assessment" in ev and "separate matters" in ev
        assert "departmental rule; its three years are longer than" in ev
        assert "26 June 2023" in ev
        dumped = str(quad).lower()
        assert "no minimum" not in dumped
        assert "stricter" not in dumped
        assert "departmental display filter" in quad["gap_basis"]
        assert "longer than" in quad["gap_basis"]
        assert "30-day" in quad["gap_basis"]
        # the three-year filter is inclusive and echoed on every option
        name = "Quad-Shot + Pembrolizumab"
        assert name not in [
            r["regimen"] for r in compare_reirradiation_eqd2(60, 30, 2.99)
        ]
        at = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 3.0)}
        assert name in at and all("gap_basis" in r for r in at.values())

    def test_conventional_option_is_a_local_illustrative_prescription(self):
        """'Standard clinical practice' was unsupported; the
        30 Gy in 15 fractions example is labelled as local and illustrative."""
        conv = REIRRADIATION_REGIMENS["conventional"]
        assert "local illustrative prescription" in conv["prescription"]
        assert "illustrative" in conv["evidence"]
        assert "Shanghai Ninth People" in conv["evidence"]
        assert "Standard clinical practice" not in conv["evidence"]

    def test_brainstem_conventional_source_states_section_8_scope(self):
        """section 8 supports 54 Gy to the entire brainstem with
        limited risk; the <1% figure is a section-6 LKB illustration."""
        bs = HEAD_NECK_CONSTRAINTS["brainstem"]
        assert "<1% risk" not in bs["source"]
        assert "entire brainstem may be treated to 54 Gy" in bs["source"]
        assert "1-10 mL" in bs["source"] and "59 Gy" in bs["source"]
        assert "section 8" in bs["source"]
        assert "severe or permanent neurological effects" in bs["source"]
        assert "passes at equality" in bs["source"]
        assert "illustrative" in bs["source"]
        assert "section 8" in bs["source_role"]["conventional"]
        # equality really passes
        at = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 54.0})
        over = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 54.1})
        assert at["overall"] == "pass" and over["overall"] == "hard_fail"

    def test_ser_docstring_states_no_numeric_range(self):
        """No published numeric SER range is claimed."""
        doc = ser_adjusted_dose.__doc__
        assert "1.1-1.3" not in doc
        assert "1.2-1.5" not in doc
        assert "no recommended value" in doc

    def test_brainstem_required_structure_mapping(self):
        """UK SABR brainstem row applies to the contour excluding medulla."""
        bs = HEAD_NECK_CONSTRAINTS["brainstem"]
        mapping = bs["required_structure"]
        assert "whole organ" in mapping["conventional"]
        for key in ("sbrt_1fx", "sbrt_3fx", "sbrt_5fx"):
            assert "excluding medulla" in mapping[key]
        r = check_constraint("brainstem", Modality.SBRT_5FX, {"d0_035cc": 24.0})
        assert "excluding medulla" in r["structure"]
        r2 = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 52.0})
        assert "whole organ" in r2["structure"]

    def test_out_of_domain_measurements_are_incomplete(self):
        """Negative doses and out-of-range volume percentages never pass."""
        r = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": -1.0}})
        assert r["plan_pass"] is False
        assert r["plan_status"] == "incomplete"

        r2 = check_plan(
            Modality.CONVENTIONAL, {"mandible": {"dmax": -1.0, "v60": 10.0}}
        )
        assert r2["plan_pass"] is False
        assert r2["plan_status"] == "incomplete"

        r3 = check_plan(
            Modality.CONVENTIONAL, {"mandible": {"dmax": 60.0, "v60": 105.0}}
        )
        assert r3["plan_pass"] is False
        assert r3["plan_status"] == "incomplete"

        # in-domain boundary values are accepted
        r4 = check_plan(Modality.CONVENTIONAL, {"mandible": {"dmax": 60.0, "v60": 0.0}})
        assert r4["plan_pass"] is True

    def test_cord_source_separates_the_risk_model_from_the_trial(self):
        """The 0.2% figure is a section-8 estimate at 50 Gy from the
        Schultheiss human cord model. The UK SABR 1/3/5-fraction endpoint
        column cites HyTEC, which modelled the risk from point maximum doses;
        the two-fraction SC.24 trial is omitted from these 1/3/5-fraction
        rows."""
        cord = HEAD_NECK_CONSTRAINTS["spinal_cord"]
        src = cord["source"]
        assert "section 8" in src
        assert "50 Gy Dmax" in src
        assert "PMID 18243570" in src
        assert "departmental selection" in src
        flat = " ".join(src.split())
        assert "Radiation myelopathy (1-5% risk for 1-5#)" in flat
        assert "Sahgal et al. HyTEC (PMID 31606528)" in flat
        assert "modelled the risk from de novo spinal SBRT point maximum" in flat
        assert "SC.24" not in flat
        assert "PMID 33427654" not in flat
        assert "tail of the dose-response function" in cord["note"]

    def test_larynx_and_constrictor_sources_cite_rancati_sections(self):
        """Rancati gives a mean laryngeal dose and a V50Gy volume rule for
        laryngeal edema, and a volume-minimisation rule for the
        constrictors; neither is an 'uninvolved larynx' recommendation."""
        lar = HEAD_NECK_CONSTRAINTS["larynx"]["source"]
        assert "PMID 20171520" in lar
        assert "sections A.7-A.8" in lar
        assert "laryngeal edema" in lar
        assert "V50Gy <=27%" in lar
        assert "uninvolved" not in lar
        con = HEAD_NECK_CONSTRAINTS["pharyngeal_constrictors"]["source"]
        assert "PMID 20171520" in con
        assert "section B.8" in con
        assert "no numeric mean-dose limit" in con

    def test_optic_component_sources_cite_the_quantec_optic_review(self):
        """The 54 Gy component maxima are departmental; the review's
        section 8 statement is about RION incidence below 55 Gy."""
        for key in ("optic_chiasm", "optic_nerve"):
            row = HEAD_NECK_CONSTRAINTS[key]
            assert "PMID 20171514" in row["source"]
            assert "section 8" in row["source"]
            assert "Dmax <55 Gy" in row["source"]
            assert "fraction sizes <2 Gy" in row["source"]
            assert "PMID 20171514" in row["source_role"]["conventional"]
            assert "sbrt_1fx" not in row

    def test_brachial_plexus_source_names_the_hn005_table(self):
        """The published comparator is a named protocol table with a
        D0.03cc metric, not an unnamed 'published protocols' appeal."""
        src = HEAD_NECK_CONSTRAINTS["brachial_plexus"]["source"]
        assert "NCT03952585" in src
        assert "Table 5.2.7C" in src
        assert "BrachialPlexus_R/L D0.03cc <=66 Gy" in src
        assert "published head and neck protocols such as" not in src

    def test_departmental_rows_do_not_appeal_to_unnamed_literature(self):
        """Lens and mandible have no QUANTEC review; the rows say so
        instead of citing unnamed 'literature'."""
        for key in ("lens", "mandible"):
            src = HEAD_NECK_CONSTRAINTS[key]["source"]
            assert "literature" not in src
            assert "QUANTEC 2010 supplement has no" in src

    def test_optic_pathway_and_sbrt_gap_sources_are_specific(self):
        """The ESTRO-ACROP limb extension and the Tham gap wording carry
        their numbers; the Echevarria schedule is named."""
        path = HEAD_NECK_CONSTRAINTS["optic_pathway"]["source"]
        assert "extend 5 mm" in path
        ev = REIRRADIATION_REGIMENS["sbrt_continuous"]["evidence"]
        assert "more than six months from their previous treatment" in ev
        assert "every other day" in ev
        assert "15 mg/m2" in ev

    def test_citations_added_by_the_provenance_pass(self):
        """Study identity, schedule and applicability of the citations added
        from PubMed esummary, rather than from memory. Page ranges and exact
        punctuation are deliberately not asserted: those change with a copy
        edit, the identity does not."""
        ev = REIRRADIATION_REGIMENS["sbrt_continuous"]["evidence"]
        flat = " ".join(ev.split())
        assert "Echevarria et al. 2023 phase 1 (PMID 37105404)" in flat
        assert "6-8 Gy x 5 every other day" in flat
        assert "a different schedule" in flat
        qe = " ".join(REIRRADIATION_REGIMENS["quad_shot_io"]["evidence"].split())
        assert "Hughes RT et al." in qe and "PMID 42313403" in qe
        assert "twice-daily delivery" in qe
        doc = " ".join(ser_adjusted_dose.__doc__.split())
        assert "Lewis CD et al." in doc and "PMID:34074654" in doc
        assert "A549/H1299" in doc

    def test_reirradiation_docstring_quotes_the_consensus_recovery_sentence(self):
        """The consensus full text (Recovery modelling, p e356) says cumulative
        doses are additive for high-risk organs unless recovery is supported;
        the docstring quotes that sentence, with its location, and does not go
        beyond it."""
        flat = " ".join(compare_reirradiation_eqd2.__doc__.split())
        assert "PMID 42372755" in flat
        assert "Recovery modelling section (p e356)" in flat
        assert "Unless robust evidence supports such recovery" in flat
        assert (
            "cumulative doses should be considered additive for high-risk "
            "organs at risk"
        ) in flat
        assert "not reproduced or implemented here" in flat
        assert "recommends cumulative assessment" not in flat
