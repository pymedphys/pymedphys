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
# Tests for the checker of pymedphys._constraints.head_neck_dvh
# (limit selection, plan outcomes, grading, result shapes) and the
# constraint table's provenance strings.
# Shanghai Ninth People's Hospital Head & Neck RT Series
#
# Coverage: per-modality limit selection and source roles; plan outcomes
# (hard failures block a pass, missing or invalid metrics never pass,
# SBRT never borrows conventional limits); exact-ratio grading that is
# independent of display rounding, floating-point noise and the caller's
# decimal context; paired organs checked per side; documented result
# shapes; SBRT contour qualifiers.

from decimal import Context, Inexact, Overflow, Rounded, getcontext, localcontext

import pytest

from pymedphys._constraints import head_neck_constraints
from pymedphys._constraints.head_neck_dvh import (
    HEAD_NECK_CONSTRAINTS,
    REIRRADIATION_REGIMENS,
    Modality,
    check_constraint,
    check_plan,
    compare_reirradiation_eqd2,
)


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
        blank); the department enforces it as hard and names that policy for
        that modality only - the conventional 10 Gy check gets the plain grade."""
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
        plan pass, and both facts are visible to the caller."""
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
        # the NRG-HN005 criterion is a named table and is not interchangeable
        assert "D0.03cc" in bp["source"]
        assert "Table 5.2.7C" in bp["source"]
        assert "NCT03952585" in bp["source"]

    def test_every_checked_modality_has_a_source_role(self):
        for name, c in HEAD_NECK_CONSTRAINTS.items():
            for modality in Modality:
                if modality.value in c:
                    assert c["source_role"][modality.value], f"{name}.{modality.value}"


class TestOpticPathway:
    """UK SABR optic SBRT limits are defined on the whole pathway."""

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
        """0.020 cc at 28 Gy in each of two disjoint components: component
        D0.035 cc values read 20 Gy, the pathway's is 28 Gy and fails."""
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
        """The structure asks for the complete protocol-defined
        optic apparatus (HyTEC section 3: proximal tracts included)."""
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
        """The unused ``corrections`` parameter was dropped from the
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

    def test_paired_organ_is_checked_per_side(self):
        """Cochleae at 62 and 20 Gy pool to a passing 41 Gy; per side the
        62 Gy ear is a hard failure, and per-side checks preserve an
        incomplete or out-of-domain measurement in either position."""
        ears = {"left": 62.0, "right": 20.0}
        per_side = {
            side: check_constraint("cochlea", Modality.CONVENTIONAL, {"dmean": mean})
            for side, mean in ears.items()
        }
        assert (
            per_side["left"]["overall"] == "hard_fail"
            and per_side["right"]["overall"] == "pass"
        )
        assert per_side["left"]["violations"][0]["excess_pct"] == pytest.approx(
            37.78, abs=0.006
        )
        # NaN or negative values on either side stay incomplete when checked
        # per side (unlike taking max() before checking)
        for left, right, exp_left, exp_right in (
            (20.0, float("nan"), "pass", "incomplete"),
            (float("nan"), 20.0, "incomplete", "pass"),
            (20.0, -1.0, "pass", "incomplete"),
            (-1.0, 20.0, "incomplete", "pass"),
        ):
            checked = {
                side: check_constraint(
                    "cochlea", Modality.CONVENTIONAL, {"dmean": mean}
                )
                for side, mean in (("left", left), ("right", right))
            }
            assert checked["left"]["overall"] == exp_left
            assert checked["right"]["overall"] == exp_right
        pooled = check_plan(Modality.CONVENTIONAL, {"cochlea": {"dmean": 41.0}})
        assert pooled["plan_pass"] is True  # why pooling is wrong: documented

    def test_result_shapes_match_the_documented_contract(self):
        """Documented result shapes: not_evaluated / error / incomplete / evaluated."""
        ne = check_constraint("lens", Modality.SBRT_5FX, {"dmax": 5.0})
        assert (
            ne["overall"] == "not_evaluated"
            and ne["source_role"] is None
            and "reason" in ne
        )
        assert "grading_policy" not in ne and "missing" not in ne
        err = check_constraint("not_an_organ", Modality.CONVENTIONAL, {"dmax": 1.0})
        assert set(err) == {"oar", "error", "overall"}
        inc = check_constraint("spinal_cord", Modality.CONVENTIONAL, {"dmean": 1.0})
        assert (
            inc["overall"] == "incomplete"
            and inc["missing"] == ["dmax"]
            and inc["source_role"]
        )
        ev = check_constraint("spinal_cord", Modality.CONVENTIONAL, {"dmax": 44.0})
        assert ev["overall"] == "pass" and "missing" not in ev and ev["source_role"]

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
        # is not met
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

        # Exact 20 Gy and 25 Gy cut-offs stay False whether supplied literally
        # or via floating-point sums that evaluate just below the threshold
        # (e.g. 0.3 * 18 + 0.7 * 28 == 24.999999999999996), in either gland
        # order, while the returned means preserve the supplied values.
        computed_25 = 0.3 * 18.0 + 0.7 * 28.0
        computed_20 = 0.04 * 14.0 + 0.96 * 20.25
        for contra, ipsi, expected in (
            (24.0, 25.0, False),
            (25.0, 24.0, False),
            (24.0, computed_25, False),
            (computed_25, 24.0, False),
            (20.0, 30.0, False),
            (30.0, 20.0, False),
            (computed_20, 30.0, False),
            (30.0, computed_20, False),
            (19.99, 30.0, True),
            (30.0, 19.99, True),
            (24.99, 24.0, True),
            (24.0, 24.99, True),
        ):
            res = check_plan(
                Modality.CONVENTIONAL,
                {
                    "parotid_contralateral": {"dmean": contra},
                    "parotid_ipsilateral": {"dmean": ipsi},
                },
            )
            pq = res["parotid_pair_quantec"]
            assert pq["pass"] is expected
            assert pq["contralateral_dmean"] == contra
            assert pq["ipsilateral_dmean"] == ipsi

    def test_parotid_pair_none_when_single_gland(self):
        r = check_plan(
            Modality.CONVENTIONAL,
            {
                "parotid_contralateral": {"dmean": 24.0},
            },
        )
        assert r["parotid_pair_quantec"] is None


class TestViolationLevels:
    """Violation severity grading on the exact excess ratio."""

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
        """Exact-ratio grading (contralateral parotid, 26 Gy): 28.6 (exactly
        10%) and 33.80 (exactly 30%) are soft_fail; 28.596 and 26.01 are
        near_limit and listed in the plan's near_limits; 33.81 (30.038%)
        is hard_fail. Display precision, floating-point noise and the
        caller's decimal context never change the category."""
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
        assert plan_over["plan_pass"] is False and plan_over["plan_status"] == "fail"

        small = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 26.01}
        )
        assert (
            small["overall"] == "near_limit"
            and small["violations"][0]["level"] == "near_limit"
        )
        assert small["violations"][0]["source_criterion"] == "exceeded"
        plan_small = check_plan(
            Modality.CONVENTIONAL, {"parotid_contralateral": {"dmean": 26.01}}
        )
        assert plan_small["plan_pass"] is True and plan_small["plan_status"] == "pass"
        assert len(plan_small["near_limits"]) == 1
        # floating-point noise at a boundary: 26 * 1.3 is 33.800000000000004
        for noisy in (26 * 1.3, 26 * 1.1):
            noise = check_constraint(
                "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": noisy}
            )
            assert noise["overall"] == "soft_fail"
        # below the nine-decimal guard the value is not an exceedance at all
        sub = check_constraint(
            "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": 26.0000000001}
        )
        assert sub["overall"] == "pass" and sub["violations"] == []

        # The caller's active decimal context cannot change a decision:
        # 33.801 Gy (30.0038% over) is a hard failure even at prec=4, and
        # the routine 47 Gy cord maximum is reported, not raised, under
        # the Inexact/Rounded traps.
        def grade(dmean):
            return check_constraint(
                "parotid_contralateral", Modality.CONVENTIONAL, {"dmean": dmean}
            )["overall"]

        inherited = getcontext().prec
        for ctx in (
            Context(prec=4),
            Context(prec=2),
            Context(prec=3),
            Context(traps=[Inexact, Rounded, Overflow]),
        ):
            # localcontext restores the caller's context on exit, so the test
            # leaves the precision it inherited
            with localcontext(ctx):
                assert grade(33.81) == "hard_fail" and grade(33.80) == "soft_fail"
                assert grade(33.801) == "hard_fail" and grade(26.01) == "near_limit"
                cord = check_constraint(
                    "spinal_cord", Modality.CONVENTIONAL, {"dmax": 47.0}
                )
                assert (
                    cord["overall"] == "hard_fail"
                    and cord["violations"][0]["excess_pct"] == 4.44
                )
            assert getcontext().prec == inherited

    def test_conventional_limits_carry_their_photon_scope(self):
        """CONVENTIONAL names fractionation only (fraction counts are examples,
        not a built-in restriction); the limits are photon limits, and the
        scope travels in the result's source."""
        doc = " ".join(Modality.__doc__.split())
        assert "not a built-in restriction" in doc
        assert "receives no fraction count" in doc
        assert "organ-specific protocol" in doc
        assert "does not by itself identify the radiation type" in doc
        assert "photon limits" in doc
        assert "Gy(RBE)" in doc
        assert "55 Gy(RBE)" in doc
        plan_doc = " ".join(check_plan.__doc__.split())
        assert "The conventional limits in the table are photon limits" in plan_doc
        assert "50 Gy absorbed maximum corresponds to 55 Gy(RBE)" in plan_doc
        brainstem = HEAD_NECK_CONSTRAINTS["brainstem"]
        assert "photons" in brainstem["source"]
        assert "using photons" in brainstem["source"]
        assert "Table 1 lists photon and particle constraints" in brainstem["source"]
        assert "photon dose" in brainstem["source_role"]["conventional"]
        # the scope reaches the caller of the checker, not just the table
        result = check_constraint("brainstem", Modality.CONVENTIONAL, {"dmax": 52.0})
        assert "photons" in result["source"]

    def test_no_unused_soft_limit_pct_field(self):
        """Severity thresholds are shared; no per-organ percentage field."""
        assert not any("soft_limit_pct" in c for c in HEAD_NECK_CONSTRAINTS.values())


class TestSourceApplicability:
    """Source conditions must travel with the limit."""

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
        # excluded, no PRV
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

    @pytest.mark.parametrize(
        "args",
        [
            (-60, 30, 1),  # negative prior dose
            (0, 30, 1),  # non-positive prior dose
            (60, 0, 1),  # non-positive fraction count
            (60, 30.5, 1),  # non-integral fraction count
            (60, 30, -1),  # negative time gap
            (float("nan"), 30, 1),  # non-finite dose
            (60, 30, float("inf")),  # infinite gap
        ],
    )
    def test_compare_reirradiation_rejects_bad_inputs(self, args):
        with pytest.raises(ValueError):
            compare_reirradiation_eqd2(*args)


class TestPlanSemantics:
    """Empty input, dual reporting of failure and missing data, physical-dose basis."""

    def test_empty_input_is_incomplete_not_pass(self):
        """An empty measurement dict must never report a pass."""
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


class TestPairDomainAndData:
    """Pair-rule input domain and the split constraint-data module."""

    def test_pair_skips_negative_gland_means(self):
        """A negative gland mean must not yield a favourable pair."""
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
