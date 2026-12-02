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
# Tests for pymedphys._constraints.head_neck_dvh
# Shanghai Ninth People's Hospital Head & Neck RT Series
#
# Tests cover the behaviours requested in the PR review:
# - P1: hard-limit exceedance blocks pass; missing/invalid metrics never pass;
#       re-irradiation totals computed from the listed dose and fractions.
# - P2: SBRT modalities do not borrow conventional limits; parotid sources
#       separated from QUANTEC and paired-gland rule applied; SER documented
#       as a caller-supplied research assumption (no clinical advice).
# - Round 6: optic-pathway SBRT limits on the whole pathway; published
#       source role reported separately from local grading; nominal
#       re-irradiation comparison under stated assumptions; helper input
#       domains; pair result carries a neutral endpoint.
# - Round 7: exact-ratio grading; dose/SER validated before multiplying;
#       grading notes scoped per modality; SBRT contour qualifiers; QUANTEC
#       brainstem section-8 scope; comparison error directions; Quad-Shot
#       display rule vs trial eligibility; author credit in the data module.

import pytest

from pymedphys._constraints import head_neck_constraints
from pymedphys._constraints.head_neck_dvh import (
    REIRRADIATION_REGIMENS,
    HEAD_NECK_CONSTRAINTS,
    Modality,
    bed,
    check_constraint,
    check_plan,
    cumulative_bed,
    eqd2,
    compare_reirradiation_eqd2,
    ser_adjusted_dose,
)


class TestBED:
    """BED calculation verification against known reference values."""

    def test_bed_conventional(self):
        # 60 Gy / 30 fx @2 Gy, α/β=3 → BED₃ = 100
        assert abs(bed(2.0, 30, 3) - 100.0) < 0.1

    def test_bed_sbrt(self):
        # 3.5 Gy × 6, α/β=10 (tumor) → BED₁₀ = 28.35
        b = bed(3.5, 6, 10)
        assert 28.0 < b < 29.0

    def test_eqd2_conversion(self):
        # BED₃=100 → EQD2 = 60 Gy
        eq = eqd2(100.0, 3)
        assert 59.5 < eq < 60.5

    def test_eqd2_tumor(self):
        # 3.5 Gy × 6 for tumor → EQD2 ~23.6 Gy
        b = bed(3.5, 6, 10)
        eq = eqd2(b, 10)
        assert 23.0 < eq < 24.5

    def test_ser_default(self):
        assert ser_adjusted_dose(3.5) == 3.5

    def test_ser_enhancement(self):
        assert 4.0 < ser_adjusted_dose(3.5, 1.2) < 4.5
        assert 5.0 < ser_adjusted_dose(3.5, 1.5) < 5.5

    def test_cumulative_bed_no_gap(self):
        regimens = [(2.0, 30, 1.0)]
        cb = cumulative_bed(regimens, 0, 3, True)
        assert 95 < cb < 105

    def test_cumulative_bed_2yr_gap(self):
        regimens = [(2.0, 30, 1.0)]
        cb = cumulative_bed(regimens, 2.0, 3, True)
        assert 25 < cb < 35  # >=2 yr boundary -> 70% repair (100 x 0.3)


class TestConstraints:
    """Verify constraint database integrity."""

    def test_all_hard_constraints_present(self):
        hard = [
            "spinal_cord",
            "brainstem",
            "optic_pathway",
            "optic_chiasm",
            "optic_nerve",
            "lens",
        ]
        for name in hard:
            assert name in HEAD_NECK_CONSTRAINTS
            assert HEAD_NECK_CONSTRAINTS[name]["level"] == "hard"

    def test_spinal_cord_conventional(self):
        c = HEAD_NECK_CONSTRAINTS["spinal_cord"]
        assert c["conventional"]["dmax"] == 45.0

    def test_brainstem_sbrt_5fx(self):
        c = HEAD_NECK_CONSTRAINTS["brainstem"]
        assert c["sbrt_5fx"]["d0_035cc"] == 31.0  # UK SABR 2022 Table 6

    def test_spinal_cord_sbrt_uk_sabr_values(self):
        """SBRT cord limits match UK SABR 2022 (PMID:35272913) Table 5."""
        c = HEAD_NECK_CONSTRAINTS["spinal_cord"]
        assert c["sbrt_1fx"]["d0_035cc"] == 14.0
        assert c["sbrt_3fx"]["d0_035cc"] == 20.3
        assert c["sbrt_5fx"]["d0_035cc"] == 25.3
        assert "UK SABR 2022" in c["source"]

    def test_parotid_mean(self):
        c = HEAD_NECK_CONSTRAINTS["parotid_contralateral"]
        assert c["conventional"]["dmean"] == 26.0

    def test_all_have_source(self):
        for name, c in HEAD_NECK_CONSTRAINTS.items():
            assert "source" in c, f"{name} missing source"

    def test_brachial_plexus_sbrt_limits_present(self):
        """TG-101 Table III maximum point dose (defined as 0.035 cc or less)."""
        bp = HEAD_NECK_CONSTRAINTS["brachial_plexus"]
        assert bp["sbrt_1fx"]["dmax"] == 17.5
        assert bp["sbrt_3fx"]["dmax"] == 24.0
        assert bp["sbrt_5fx"]["dmax"] == 30.5
        assert "TG-101" in bp["source"]

    def test_parotid_source_not_claimed_as_quantec(self):
        """Per-gland 26/30 Gy are institutional targets, not QUANTEC numbers."""
        for name in ("parotid_contralateral", "parotid_ipsilateral"):
            c = HEAD_NECK_CONSTRAINTS[name]
            assert "not a QUANTEC value" in c["source"]
        note = HEAD_NECK_CONSTRAINTS["parotid_contralateral"]["note"]
        assert "20 Gy" in note and "25 Gy" in note

    def test_soft_constraint_levels(self):
        """Non-hard OARs must be marked as 'soft' to prevent severity misclassification."""
        soft_structures = [
            "parotid_contralateral",
            "parotid_ipsilateral",
            "mandible",
            "cochlea",
            "pharyngeal_constrictors",
            "lacrimal_gland",
            "brachial_plexus",
            "oral_cavity",
            "larynx",
        ]
        for name in soft_structures:
            assert name in HEAD_NECK_CONSTRAINTS, f"{name} missing"
            assert HEAD_NECK_CONSTRAINTS[name]["level"] == "soft", (
                f"{name} level={HEAD_NECK_CONSTRAINTS[name]['level']}, expected 'soft'"
            )


class TestSBRTModalityLimits:
    """SBRT checks must use SBRT limits, never borrowed conventional ones (P2)."""

    def test_unsupported_lens_modality_is_not_evaluated_and_incomplete(self):
        """Lens has no 5-fx SBRT entry: the nested result is not_evaluated
        (with a reason and no grading policy) and the plan is incomplete,
        never a pass against the 10 Gy conventional value."""
        assert "sbrt_5fx" not in HEAD_NECK_CONSTRAINTS["lens"]
        plan = check_plan(Modality.SBRT_5FX, {"lens": {"dmax": 5.0}})
        assert plan["plan_pass"] is False
        assert plan["plan_status"] == "incomplete"
        r = plan["incomplete"][0]
        assert r["overall"] == "not_evaluated"
        assert "no 'sbrt_5fx' limit" in r["reason"]
        assert "grading_policy" not in r
        assert r["violations"] == []
        assert "source" in r and "source_role" in r

    def test_lens_source_role_and_local_grading_reported_separately(self):
        """UK SABR lists the 1-fx lens value as optimal (mandatory column
        blank); the department enforces it as hard and says so (round-6 P2).
        The note is scoped to that modality: the conventional 10 Gy check
        reports the departmental hard grade, not the UK SABR policy
        (round-7 P2)."""
        assert HEAD_NECK_CONSTRAINTS["lens"]["sbrt_1fx"]["d0_035cc"] == 1.5
        ok = check_constraint("lens", Modality.SBRT_1FX, {"d0_035cc": 1.2})
        assert ok["overall"] == "pass"
        r = check_constraint("lens", Modality.SBRT_1FX, {"d0_035cc": 1.6})
        assert r["overall"] == "hard_fail"
        assert r["source_role"].startswith("optimal target")
        assert "mandatory column blank" in r["source_role"]
        assert "departmental policy" in r["grading_policy"]
        v = r["violations"][0]
        assert v["source_criterion"] == "exceeded"
        assert v["level"] == "hard_fail"
        # the plan-level result the caller sees carries both facts
        plan = check_plan(Modality.SBRT_1FX, {"lens": {"d0_035cc": 1.6}})
        assert plan["plan_pass"] is False
        assert plan["plan_status"] == "fail"
        assert plan["hard_fails"][0]["source_role"].startswith("optimal target")
        assert "departmental policy" in plan["hard_fails"][0]["grading_policy"]

        # the conventional check reports its own grade and the 10 Gy limit
        conv = check_constraint("lens", Modality.CONVENTIONAL, {"dmax": 10.1})
        assert conv["overall"] == "hard_fail"
        assert conv["violations"][0]["limit"] == 10.0
        assert conv["source_role"] == "departmental limit"
        assert conv["grading_policy"].startswith("hard-level")
        assert "UK SABR" not in conv["grading_policy"]
        assert "optimal" not in conv["grading_policy"]

    def test_brachial_plexus_sbrt_1fx_checked_against_tg101(self):
        """20 Gy in 1 fx exceeds TG-101's 17.5 Gy suggested maximum point
        dose; the exceedance is reported while the soft grading lets the
        plan pass, and both facts are visible to the caller (round-6 P2)."""
        r = check_constraint("brachial_plexus", Modality.SBRT_1FX, {"dmax": 20.0})
        assert r["overall"] == "soft_fail"
        assert r["violations"][0]["limit"] == 17.5
        assert r["violations"][0]["source_criterion"] == "exceeded"
        assert r["source_role"].startswith("suggested maximum point dose")
        assert "3 cc criterion not checked" in r["source_role"]
        assert "grades the TG-101 suggested maximum as soft" in r["grading_policy"]

        plan = check_plan(Modality.SBRT_1FX, {"brachial_plexus": {"dmax": 20.0}})
        assert plan["plan_pass"] is True
        assert plan["plan_status"] == "pass"
        assert len(plan["soft_fails"]) == 1
        assert plan["soft_fails"][0]["violations"][0]["source_criterion"] == "exceeded"

        r_ok = check_constraint("brachial_plexus", Modality.SBRT_1FX, {"dmax": 16.0})
        assert r_ok["overall"] == "pass"

        # the special note is scoped to the SBRT modalities it describes
        conv = check_constraint(
            "brachial_plexus", Modality.CONVENTIONAL, {"dmax": 67.0}
        )
        assert conv["overall"] == "near_limit"
        assert conv["grading_policy"].startswith("soft-level")
        assert "17.5" not in conv["grading_policy"]
        assert "TG-101" not in conv["grading_policy"]
        fx3 = check_constraint("brachial_plexus", Modality.SBRT_3FX, {"dmax": 25.0})
        assert fx3["grading_policy"].startswith("departmental policy grades the TG-101")

    def test_brachial_plexus_conventional_66gy_is_labelled_departmental(self):
        bp = HEAD_NECK_CONSTRAINTS["brachial_plexus"]
        assert bp["conventional"]["dmax"] == 66.0
        assert bp["source_role"]["conventional"].startswith("departmental selection")
        assert "D0.03 cc" in bp["source"]  # NRG-HN005 criterion is not interchangeable

    def test_every_checked_modality_has_a_source_role(self):
        for name, c in HEAD_NECK_CONSTRAINTS.items():
            for modality in Modality:
                if modality.value in c:
                    assert c["source_role"][modality.value], f"{name}.{modality.value}"


class TestOpticPathway:
    """Round-6 P2: UK SABR optic SBRT limits are defined on the whole pathway."""

    def test_sbrt_optic_limits_live_on_the_pathway_row(self):
        pathway = HEAD_NECK_CONSTRAINTS["optic_pathway"]
        assert pathway["level"] == "hard"
        assert pathway["sbrt_1fx"]["d0_035cc"] == 10.0
        assert pathway["sbrt_3fx"]["d0_035cc"] == 20.0
        assert pathway["sbrt_5fx"]["d0_035cc"] == 25.0
        assert "mandatory column" in pathway["source"]
        assert pathway["source_role"]["sbrt_5fx"].startswith("mandatory limit")
        for component in ("optic_nerve", "optic_chiasm"):
            for key in ("sbrt_1fx", "sbrt_3fx", "sbrt_5fx"):
                assert key not in HEAD_NECK_CONSTRAINTS[component]
            r = check_constraint(component, Modality.SBRT_5FX, {"d0_035cc": 20.0})
            assert r["overall"] == "not_evaluated"
        # the conventional component targets remain
        assert HEAD_NECK_CONSTRAINTS["optic_nerve"]["conventional"]["dmax"] == 54.0
        assert HEAD_NECK_CONSTRAINTS["optic_chiasm"]["conventional"]["dmax"] == 54.0

    def test_split_hotspot_cannot_pass_component_wise(self):
        """0.020 cc at 28 Gy in each of two disjoint components: both
        component D0.035 cc values read 20 Gy, but the pathway D0.035 cc
        is 28 Gy. Component input is not evaluated; the pathway value
        fails."""
        r = check_plan(
            Modality.SBRT_5FX,
            {"optic_nerve": {"d0_035cc": 20.0}, "optic_chiasm": {"d0_035cc": 20.0}},
        )
        assert r["plan_pass"] is False
        assert r["plan_status"] == "incomplete"
        assert all(x["overall"] == "not_evaluated" for x in r["incomplete"])

        r_path = check_plan(Modality.SBRT_5FX, {"optic_pathway": {"d0_035cc": 28.0}})
        assert r_path["plan_pass"] is False
        assert r_path["plan_status"] == "fail"
        v = r_path["hard_fails"][0]["violations"][0]
        assert v["limit"] == 25.0 and v["value"] == 28.0
        structure = r_path["hard_fails"][0]["structure"]
        assert "complete optic apparatus" in structure
        assert "one structure" in structure
        r_ok = check_plan(Modality.SBRT_5FX, {"optic_pathway": {"d0_035cc": 25.0}})
        assert r_ok["plan_pass"] is True

    def test_optic_structure_asks_for_the_protocol_defined_apparatus(self):
        """Round-7 P2: UK SABR Table 6 names the optic pathway and HyTEC
        section 3 discusses contouring variation including proximal tracts;
        the structure text asks for the complete protocol-defined
        apparatus, not only 'nerves and chiasm'."""
        structure = HEAD_NECK_CONSTRAINTS["optic_pathway"]["required_structure"][
            "sbrt_5fx"
        ]
        assert "applicable protocol" in structure
        assert "proximal optic tracts" in structure
        assert "optic nerves from the posterior globes" in structure
        assert "optic apparatus" in HEAD_NECK_CONSTRAINTS["optic_pathway"]["name"]


class TestCheckPlan:
    """Plan evaluation tests."""

    def test_pass_plan(self):
        metrics = {
            "spinal_cord": {"dmax": 43.0},
            "brainstem": {"dmax": 52.0},
            "parotid_contralateral": {"dmean": 24.0},
        }
        r = check_plan(Modality.CONVENTIONAL, metrics)
        assert r["plan_pass"] is True
        assert r["plan_status"] == "pass"
        assert len(r["hard_fails"]) == 0

    def test_hard_fail_spinal_cord(self):
        metrics = {"spinal_cord": {"dmax": 60.0}}  # >30% over
        r = check_plan(Modality.CONVENTIONAL, metrics)
        assert r["plan_pass"] is False
        assert len(r["hard_fails"]) == 1

    def test_hard_limit_exceedance_blocks_pass(self):
        """P1: 47 Gy spinal cord (hard limit 45) must not pass; 58 Gy neither."""
        for dose in (47.0, 58.0):
            r = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": dose}})
            assert r["plan_pass"] is False, f"dmax {dose} passed"
            assert r["plan_status"] == "fail"
            assert r["hard_fails"][0]["violations"][0]["level"] == "hard_fail"

    def test_missing_required_metric_cannot_pass(self):
        """P1: dmax missing (only dmean supplied) → incomplete, never pass."""
        r = check_constraint("spinal_cord", Modality.CONVENTIONAL, {"dmean": 100.0})
        assert r["overall"] == "incomplete"
        assert "dmax" in r["missing"]

        p = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmean": 100.0}})
        assert p["plan_pass"] is False
        assert p["plan_status"] == "incomplete"

    def test_nan_metric_cannot_pass(self):
        r = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": float("nan")}})
        assert r["plan_pass"] is False
        assert r["plan_status"] == "incomplete"

    def test_unknown_oar_cannot_pass(self):
        r = check_plan(Modality.CONVENTIONAL, {"not_an_oar": {"dmax": 999.0}})
        assert r["plan_pass"] is False
        assert r["plan_status"] == "incomplete"
        assert r["incomplete"][0]["overall"] == "error"

    def test_check_plan_takes_no_correction_argument(self):
        """Round-7: the unused ``corrections`` parameter was dropped from the
        new API; the docstring asks for source-defined physical values."""
        with pytest.raises(TypeError):
            # pylint: disable=unexpected-keyword-arg
            check_plan(
                Modality.CONVENTIONAL,
                {"spinal_cord": {"dmax": 40.0}},
                corrections={"partial_volume": True},
            )
        doc = " ".join(check_plan.__doc__.split())
        assert "corrections" not in doc
        assert "physical dose or volume" in doc
        assert "no correction or adjustment argument" in doc

    def test_parotid_pair_quantec_rule(self):
        """QUANTEC paired rule: one gland <20 Gy, or both <25 Gy."""
        # 25.5 / 29: meets institutional 26/30 targets but NOT the QUANTEC rule
        r = check_plan(
            Modality.CONVENTIONAL,
            {
                "parotid_contralateral": {"dmean": 25.5},
                "parotid_ipsilateral": {"dmean": 29.0},
            },
        )
        pair = r["parotid_pair_quantec"]
        assert pair is not None and pair["pass"] is False
        # the endpoint is named neutrally; no outcome claim when the rule
        # is not met (round-6 P2)
        assert "outcome" not in pair
        assert "xerostomia" in pair["endpoint"]
        assert "usually avoided" not in pair["endpoint"]
        assert "holds only when the rule is met" in pair["endpoint"]
        # per-gland departmental targets still pass; the two systems are separate
        assert r["plan_pass"] is True

        # one gland <20 → QUANTEC rule met
        r2 = check_plan(
            Modality.CONVENTIONAL,
            {
                "parotid_contralateral": {"dmean": 19.0},
                "parotid_ipsilateral": {"dmean": 30.0},
            },
        )
        assert r2["parotid_pair_quantec"]["pass"] is True

        # both <25 → QUANTEC rule met
        r3 = check_plan(
            Modality.CONVENTIONAL,
            {
                "parotid_contralateral": {"dmean": 24.0},
                "parotid_ipsilateral": {"dmean": 23.0},
            },
        )
        assert r3["parotid_pair_quantec"]["pass"] is True

    def test_parotid_pair_none_when_single_gland(self):
        r = check_plan(
            Modality.CONVENTIONAL,
            {
                "parotid_contralateral": {"dmean": 24.0},
            },
        )
        assert r["parotid_pair_quantec"] is None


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

    def test_sbrt_not_displayed_under_two_years(self):
        options = compare_reirradiation_eqd2(60, 30, 1.0)
        assert "SBRT" not in " ".join(r["regimen"] for r in options)

    def test_sbrt_display_filter_is_inclusive_and_labelled_local(self):
        """Round-6 P2: the 2-year filter is a local inclusive display rule;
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
        """P1: 60 Gy/30 fx prior at 1 yr -> residual 30 EQD2 + listed 30 Gy
        course (15 fx x 2 Gy = 30 EQD2) = 60 EQD2, which is NOT below the
        60 Gy departmental reference.

        prior 60 Gy at 2 Gy/fx: BED = 60 x 5/3 = 100 Gy -> EQD2 = 60 Gy;
        1-year gap keeps 50% -> residual 30.0 Gy; new 30 Gy at 2 Gy/fx ->
        EQD2 30.0 Gy; cumulative 60.0 Gy."""
        results = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 1.0)}
        conv = results["Conventional 2 Gy/fx"]
        assert conv["new_course_total_dose_gy"] == 30.0
        assert conv["new_course_eqd2"] == pytest.approx(30.0, abs=0.05)
        assert conv["prior_residual_eqd2"] == pytest.approx(30.0, abs=0.05)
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
        """P1 / round-6: a nominal comparison carries no 'safe' key and no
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
        """Round-6 P2: the docstring states the complete-repair assumption,
        the direction of its error and the unvalidated gap heuristic."""
        doc = " ".join(compare_reirradiation_eqd2.__doc__.split())
        assert "conservative" not in doc.lower()
        assert "complete sublethal damage repair" in doc
        assert "can be LOW" in doc
        assert "without clinical validation" in doc
        assert "not eligibility criteria" in doc
        assert "not a clinical" in doc and "screening decision" in doc
        assert "PMID 42372755" in doc  # Biau et al., Lancet Oncol 2026
        assert "PMID 3756389" in doc  # Dale 1986, incomplete repair
        # round-7 P2: the direction of the prior-course error depends on the
        # prior dose distribution; recovery omission is only 'larger than'
        assert "above or below" in doc or "over- or underestimates" in doc
        assert "66 Gy" in doc and "20 Gy" in doc
        assert "with the other assumptions fixed" in doc


class TestViolationLevels:
    """Violation severity grading."""

    def test_pass(self):
        r = check_constraint("spinal_cord", Modality.CONVENTIONAL, {"dmax": 40.0})
        assert r["overall"] == "pass"

    def test_hard_oar_any_exceedance_is_hard_fail(self):
        """P1: hard-level OAR exceeded by any margin is a hard fail."""
        r = check_constraint("spinal_cord", Modality.CONVENTIONAL, {"dmax": 47.0})
        assert r["overall"] == "hard_fail"
        assert r["violations"][0]["excess_pct"] == pytest.approx(4.44, abs=0.006)

        r2 = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 56.0})
        assert r2["overall"] == "hard_fail"

    def test_soft_oar_near_limit(self):
        r = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 27.0}
        )
        assert r["overall"] == "near_limit"

    def test_soft_fail(self):
        r = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 30.0}
        )
        assert r["overall"] == "soft_fail"

    def test_soft_boundaries_use_the_exact_ratio(self):
        """Round-7 P2: the category is decided on the exact ratio of excess
        to limit, never on the displayed (rounded) percentage, and every
        positive excess is classified. Contralateral parotid, 26 Gy limit.

        - 28.6 Gy is exactly 10% over: soft_fail.
        - 28.596 Gy is 9.985% over: near_limit although it displays 9.98/10.0.
        - 33.80 Gy is exactly 30% over: soft_fail (escalation is > 30%).
        - 33.81 Gy is 30.038% over: hard_fail (the review probe that used
          to pass the plan because 30.038 rounded to 30.0).
        - 26.01 Gy is 0.038% over: near_limit, listed in the plan's
          near_limits (it used to carry level 'pass' with an exceedance).
        """
        r = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 28.6}
        )
        assert r["overall"] == "soft_fail"
        assert r["violations"][0]["excess_pct"] == 10.0
        r_up = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 28.596}
        )
        assert r_up["violations"][0]["excess_pct"] == pytest.approx(9.98, abs=0.006)
        assert r_up["overall"] == "near_limit"
        r_at = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 33.80}
        )
        assert r_at["violations"][0]["excess_pct"] == 30.0
        assert r_at["overall"] == "soft_fail"
        r_over = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 33.81}
        )
        assert r_over["violations"][0]["excess_pct"] == pytest.approx(30.04, abs=0.006)
        assert r_over["overall"] == "hard_fail"
        plan_over = check_plan(
            Modality.CONVENTIONAL, {"parotid_contralateral": {"dmean": 33.81}}
        )
        assert plan_over["plan_pass"] is False
        assert plan_over["plan_status"] == "fail"
        assert len(plan_over["hard_fails"]) == 1

        small = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 26.01}
        )
        assert small["violations"][0]["level"] == "near_limit"
        assert small["violations"][0]["source_criterion"] == "exceeded"
        assert small["overall"] == "near_limit"
        plan_small = check_plan(
            Modality.CONVENTIONAL, {"parotid_contralateral": {"dmean": 26.01}}
        )
        assert plan_small["plan_pass"] is True
        assert plan_small["plan_status"] == "pass"
        assert len(plan_small["near_limits"]) == 1

    def test_soft_over_30_percent_is_hard_fail(self):
        r = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 34.0}
        )
        assert r["overall"] == "hard_fail"

    def test_no_unused_soft_limit_pct_field(self):
        """Round-7 simplification: shared severity thresholds; field dropped."""
        for name, c in HEAD_NECK_CONSTRAINTS.items():
            assert "soft_limit_pct" not in c, name


class TestSourceApplicability:
    """Source conditions must travel with the limit (round-2 review P2s)."""

    def test_spinal_cord_required_structure_mapping(self):
        """Each cord modality declares which structure must be measured."""
        cord = HEAD_NECK_CONSTRAINTS["spinal_cord"]
        mapping = cord["required_structure"]
        for modality in Modality:
            assert modality.value in mapping
        assert "anatomical cord" in mapping["conventional"]
        # UK SABR 2022 spinal constraints / Table 5: cord PRV for spinal
        # targets at the cord level (MRI-based cord, centre-defined
        # margin); bony canal for non-spinal targets, neural foraminae
        # excluded, no PRV (round-7 P2)
        for key in ("sbrt_1fx", "sbrt_3fx", "sbrt_5fx"):
            assert "cord PRV" in mapping[key]
            assert "bony canal" in mapping[key]
            assert "MRI" in mapping[key]
            assert "neural foraminae" in mapping[key]
            assert "no PRV" in mapping[key]
            assert "1-3 mm" in mapping[key]
        # the required structure is reported in the check result
        r = check_constraint("spinal_cord", Modality.SBRT_5FX, {"d0_035cc": 24.0})
        assert "cord PRV" in r["structure"]
        r2 = check_constraint("spinal_cord", Modality.CONVENTIONAL, {"dmax": 43.0})
        assert "anatomical cord" in r2["structure"]

    def test_uk_metric_key_is_d0_035cc(self):
        """The UK-cited rows request D0.035 cc, not D0.03 cc (P2)."""
        for name, constraint in HEAD_NECK_CONSTRAINTS.items():
            for key, value in constraint.items():
                if isinstance(value, dict):
                    assert "d0_03cc" not in value, f"{name}.{key} uses d0_03cc"
        # a source-compliant D0.035 cc measurement is evaluated
        r = check_constraint("spinal_cord", Modality.SBRT_5FX, {"d0_035cc": 25.2})
        assert r["overall"] == "pass"  # 25.2 <= 25.3
        r2 = check_constraint("spinal_cord", Modality.SBRT_5FX, {"d0_035cc": 25.4})
        assert r2["overall"] == "hard_fail"  # 25.4 > 25.3
        assert r2["violations"][0]["limit"] == 25.3

    def test_parotid_pair_none_for_sbrt(self):
        """QUANTEC physical-dose rule applies to conventional fx only (P2)."""
        for modality in (Modality.SBRT_1FX, Modality.SBRT_3FX, Modality.SBRT_5FX):
            r = check_plan(
                modality,
                {
                    "parotid_contralateral": {"dmean": 19.0},
                    "parotid_ipsilateral": {"dmean": 19.0},
                },
            )
            assert r["parotid_pair_quantec"] is None, modality

    def test_compare_reirradiation_rejects_bad_inputs(self):
        """Non-finite / negative / non-integral inputs raise ValueError."""
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(-60, 30, 1)  # negative prior dose
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(0, 30, 1)  # non-positive prior dose
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(60, 0, 1)  # non-positive fraction count
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(60, 30.5, 1)  # non-integral fraction count
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(60, 30, -1)  # negative time gap
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(float("nan"), 30, 1)  # non-finite dose
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(60, 30, float("inf"))  # infinite gap
        # valid input still works
        assert len(compare_reirradiation_eqd2(60, 30, 1)) >= 1


class TestHelperInputDomain:
    """Round-6 P2: helpers reject out-of-domain inputs instead of
    returning a number (bed(-4, 1, 3) used to give +1.33 Gy)."""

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

    def test_cumulative_bed_requires_an_explicit_positive_ser(self):
        with pytest.raises(ValueError):
            cumulative_bed([(2.0, 30)], 1.0)  # SER missing
        with pytest.raises(ValueError):
            cumulative_bed([(2.0, 30, 0.0)], 1.0)
        with pytest.raises(ValueError):
            cumulative_bed([(2.0, 30, -1.0)], 1.0)
        with pytest.raises(ValueError):
            cumulative_bed([], 1.0)
        # an explicit unit SER is accepted
        assert cumulative_bed([(2.0, 30, 1.0)], 0, 3, True) == pytest.approx(100.0)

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
        """Round-7 P2: the standalone helper used to multiply first, so
        (4.0, 0.0) gave 0 Gy and (-4.0, -1.0) gave +4 Gy."""
        with pytest.raises(ValueError, match=match):
            ser_adjusted_dose(dose, ser)

    @pytest.mark.parametrize(
        ("regimen", "match"),
        [
            ((True, 30, 1.0), "dose_per_fx must be a finite non-negative"),
            ((-4.0, 30, -1.0), "dose_per_fx must be a finite non-negative"),
            ((2.0, 30, 0.0), "ser must be a finite positive"),
            ((2.0, 30, True), "ser must be a finite positive"),
        ],
    )
    def test_cumulative_bed_validates_dose_and_ser_before_multiplying(
        self, regimen, match
    ):
        """The cumulative path shares the guard: a bool dose that used to
        become 1.0 after multiplication is rejected."""
        with pytest.raises(ValueError, match=match):
            cumulative_bed([regimen], 1.0)

    def test_zero_physical_dose_is_a_valid_boundary(self):
        assert ser_adjusted_dose(0.0, 1.5) == 0.0
        assert cumulative_bed([(0.0, 30, 1.0)], 1.0) == 0.0
        assert ser_adjusted_dose(4.0, 1.25) == 5.0
        assert "zero is" in ser_adjusted_dose.__doc__

    def test_cumulative_bed_applies_one_gap_to_the_combined_prior_bed(self):
        # 100 + 50 Gy BED = 150; >=2 years keeps 30% of the combined total
        combined = cumulative_bed([(2.0, 30, 1.0), (2.0, 15, 1.0)], 2.0, 3, True)
        assert combined == pytest.approx(45.0)


class TestSourceAttributionRound3:
    """Round-3 review: schedule/gap provenance, SER ranges, brainstem contour."""

    def test_quad_shot_schedule_from_trial_protocol(self):
        """The returned prescription carries the dose facts NCT04454489
        sections 4.3.3/4.3.6 give (3.7 Gy BID >=6 h apart, 14.8 Gy per
        cycle, up to 44.4 Gy); the immunotherapy windows are not part of
        the dose calculation and are left out (round-7 P2)."""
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
        """Round-7 P2: the protocol excluded target-region irradiation
        within 30 days of registration (3.2.1) and required clinician
        assessment of prior head and neck radiotherapy (3.2.2); the
        three-year display filter is departmental and stricter. No claim
        that the trial 'set no minimum interval' remains."""
        quad = REIRRADIATION_REGIMENS["quad_shot_io"]
        ev = quad["evidence"]
        assert "30 days" in ev
        assert "3.2.1" in ev and "3.2.2" in ev
        assert "treating radiation oncologist" in ev
        assert "departmental rule, stricter than" in ev
        assert "26 June 2023" in ev
        dumped = str(quad).lower()
        assert "no minimum" not in dumped
        assert "no three-year" not in dumped
        assert "departmental display filter" in quad["gap_basis"]
        assert "stricter than" in quad["gap_basis"]
        assert "30-day" in quad["gap_basis"]

    def test_conventional_option_is_a_local_illustrative_prescription(self):
        """Round-7 P2: 'Standard clinical practice' was unsupported; the
        30 Gy in 15 fractions example is labelled as local and illustrative."""
        conv = REIRRADIATION_REGIMENS["conventional"]
        assert "local illustrative prescription" in conv["prescription"]
        assert "illustrative" in conv["evidence"]
        assert "Shanghai Ninth People" in conv["evidence"]
        assert "Standard clinical practice" not in conv["evidence"]

    def test_brainstem_conventional_source_states_section_8_scope(self):
        """Round-7 P2: Mayo et al. section 8 supports 54 Gy to the entire
        brainstem with limited risk of severe/permanent effects; the <1%
        figure belongs to an illustrative LKB parameter change in section
        6 and is no longer presented as a risk estimate."""
        bs = HEAD_NECK_CONSTRAINTS["brainstem"]
        assert "<1% risk" not in bs["source"]
        assert "entire brainstem may be treated to 54 Gy" in bs["source"]
        assert "section 8" in bs["source"]
        assert "severe or permanent neurological effects" in bs["source"]
        assert "passes at equality" in bs["source"]
        assert "illustrative" in bs["source"]
        assert "section 8" in bs["source_role"]["conventional"]
        # equality really passes
        at = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 54.0})
        over = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 54.1})
        assert at["overall"] == "pass" and over["overall"] == "hard_fail"

    def test_quad_shot_gap_boundary_and_gap_basis_echoed(self):
        """The three-year filter is a departmental policy and is echoed out."""
        below = [r["regimen"] for r in compare_reirradiation_eqd2(60, 30, 2.9)]
        assert "Quad-Shot + Pembrolizumab" not in below
        at = {r["regimen"]: r for r in compare_reirradiation_eqd2(60, 30, 3.0)}
        assert "Quad-Shot + Pembrolizumab" in at
        for r in at.values():
            assert "gap_basis" in r
        assert "departmental" in at["Quad-Shot + Pembrolizumab"]["gap_basis"]

    def test_ser_docstring_states_no_numeric_range(self):
        """Unsupported published SER ranges were removed (round-3 P2)."""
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


class TestRound5Review:
    """Round-5 review: empty input, dual reporting, physical-dose basis."""

    def test_empty_input_is_incomplete_not_pass(self):
        """An empty measurement dict must never report a pass (P2-1)."""
        r = check_plan(Modality.CONVENTIONAL, {})
        assert r["plan_pass"] is False
        assert r["plan_status"] == "incomplete"
        assert not r["all_results"]
        assert not r["hard_fails"]
        assert isinstance(r["all_results"], list)
        assert "empty input" in r["reason"]
        assert "only the measurements provided" in r["reason"]
        # non-empty subsets remain supported and can still pass
        s = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmax": 40.0}})
        assert s["plan_pass"] is True
        assert s["plan_status"] == "pass"

    def test_known_failure_reported_alongside_missing_data(self):
        """Known exceedance and missing metric are reported independently."""
        # dmax 100 Gy is 42.9% above the 70 Gy soft target (>30% escalates
        # to hard), while the required v60 was never supplied (P2-2).
        r = check_plan(Modality.CONVENTIONAL, {"mandible": {"dmax": 100.0}})
        assert r["plan_pass"] is False
        assert r["plan_status"] == "fail"
        assert len(r["hard_fails"]) == 1  # the known exceedance
        assert len(r["incomplete"]) == 1  # and the missing v60
        assert r["hard_fails"][0] is r["incomplete"][0]
        v = r["all_results"][0]["violations"][0]
        assert v["metric"] == "dmax"
        assert v["level"] == "hard_fail"
        assert v["excess_pct"] == pytest.approx(42.86, abs=0.006)
        # a purely missing case stays incomplete, not fail
        p = check_plan(Modality.CONVENTIONAL, {"spinal_cord": {"dmean": 10.0}})
        assert p["plan_status"] == "incomplete"
        assert not p["hard_fails"]


class TestPairDomainAndDataModule:
    """Pair-rule input domain and the split constraint-data module."""

    def test_pair_skips_negative_gland_means(self):
        """Round-4 P3: a negative mean must not yield a favourable pair."""
        for gland, other in (
            ("parotid_contralateral", "parotid_ipsilateral"),
            ("parotid_ipsilateral", "parotid_contralateral"),
        ):
            r = check_plan(
                Modality.CONVENTIONAL, {gland: {"dmean": -1.0}, other: {"dmean": 30.0}}
            )
            assert r["parotid_pair_quantec"] is None
        # zero is a valid mean and stays in the assessment
        r = check_plan(
            Modality.CONVENTIONAL,
            {
                "parotid_contralateral": {"dmean": 0.0},
                "parotid_ipsilateral": {"dmean": 24.0},
            },
        )
        pair = r["parotid_pair_quantec"]
        assert pair is not None
        assert pair["pass"] is True
        assert pair["contralateral_dmean"] == 0.0

    def test_constraint_data_importable_from_both_modules(self):
        """The split data module and head_neck_dvh expose the same objects."""
        assert head_neck_constraints.HEAD_NECK_CONSTRAINTS is HEAD_NECK_CONSTRAINTS
        assert head_neck_constraints.REIRRADIATION_REGIMENS is REIRRADIATION_REGIMENS
        assert len(head_neck_constraints.HEAD_NECK_CONSTRAINTS) >= 14
        assert len(head_neck_constraints.REIRRADIATION_REGIMENS) == 4

    def test_data_module_carries_the_author_credit(self):
        """Round-7 P3: the new substantive data file credits its author like
        the calculator and test headers do, with the Apache 2.0 notice."""
        path = head_neck_constraints.__file__
        with open(path, encoding="utf-8") as fh:
            head = fh.read(1200)
        assert "# Copyright (C) 2026 Guopei Zhu" in head
        assert "Apache License, Version 2.0" in head
        assert "pymedphys contributors" not in head
