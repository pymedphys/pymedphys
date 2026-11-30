# Copyright (C) 2026 pymedphys contributors
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#     http://www.apache.org/licenses/LICENSE-2.0
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Head & neck constraint data: OAR limits and re-irradiation options.

Departmental choices live here, separate from the checking and
calculation logic in ``head_neck_dvh``. Each organ carries

- ``level``: the local grading. ``hard`` means any exceedance fails the
  plan; ``soft`` means the exceedance is graded by percentage and the
  plan may still pass.
- ``source_role``: the role that the cited source gives to the number
  being checked (mandatory limit, optimal target, recommended value, or
  a departmental selection), so the published role and the local grading
  are read separately.
- ``grading_note`` where the two differ: the departmental policy that
  departs from the source role.

Re-irradiation options carry ``reference_eqd2`` values and gap filters
that are departmental references for a nominal comparison, not validated
clinical thresholds or eligibility rules. Importing the names from
``head_neck_dvh`` continues to work.

UK SABR 2022 (PMID 35272913) Tables 5-6 give an optimal and a mandatory
column per fraction count; where both exist this table uses the mandatory
column and records that in ``source_role``.
"""

HEAD_NECK_CONSTRAINTS: dict = {
    "spinal_cord": {
        "name": "Spinal cord",
        "level": "hard",
        "conventional": {"dmax": 45.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 14.0},
        "sbrt_3fx": {"d0_035cc": 20.3},
        "sbrt_5fx": {"d0_035cc": 25.3},
        "source": (
            "conventional 45 Gy maximum: departmental selection, 5 Gy below the "
            "50 Gy Dmax that the QUANTEC 2010 cord review (Kirkpatrick et al., "
            "PMID 20171517) associates with about 0.2% myelopathy risk at 2 Gy per "
            "fraction; SBRT 14/20.3/25.3 Gy: UK SABR 2022 (PMID 35272913) Table 5, "
            "D0.035 cc, mandatory column (1-5% myelopathy risk, Sahgal et al. HyTEC)"
        ),
        "note": (
            "The 45 Gy conventional maximum is a departmental selection; the "
            "QUANTEC figure is a human dose-response estimate, not an animal-model "
            "extrapolation. The SBRT numbers are consensus tolerance doses for "
            "D0.035 cc."
        ),
        "source_role": {
            "conventional": (
                "departmental selection (QUANTEC 2010 cord review: 50 Gy Dmax "
                "about 0.2% myelopathy)"
            ),
            "sbrt_1fx": "mandatory limit (UK SABR 2022 Table 5; optimal column 12.4 Gy not used)",
            "sbrt_3fx": "mandatory limit (UK SABR 2022 Table 5)",
            "sbrt_5fx": "mandatory limit (UK SABR 2022 Table 5)",
        },
        "required_structure": {
            "conventional": "spinal cord (anatomical cord, full cross-section)",
            "sbrt_1fx": "cord PRV (spinal targets) or bony canal (non-spinal targets)",
            "sbrt_3fx": "cord PRV (spinal targets) or bony canal (non-spinal targets)",
            "sbrt_5fx": "cord PRV (spinal targets) or bony canal (non-spinal targets)",
        },
    },
    "brainstem": {
        "name": "Brainstem",
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 15.0},
        "sbrt_3fx": {"d0_035cc": 23.1},
        "sbrt_5fx": {"d0_035cc": 31.0},
        "source": (
            "conventional 54 Gy: QUANTEC 2010 brainstem (Mayo et al., PMID "
            "20171516), Dmax <54 Gy for <1% risk; SBRT 15/23.1/31 Gy: UK SABR "
            "2022 (PMID 35272913) Table 6, D0.035 cc, 'Brainstem (not medulla)', "
            "mandatory column"
        ),
        "source_role": {
            "conventional": "QUANTEC 2010 recommended Dmax",
            "sbrt_1fx": "mandatory limit (UK SABR 2022 Table 6; optimal column 10 Gy not used)",
            "sbrt_3fx": "mandatory limit (UK SABR 2022 Table 6; optimal column 18 Gy not used)",
            "sbrt_5fx": "mandatory limit (UK SABR 2022 Table 6; optimal column 23 Gy not used)",
        },
        "required_structure": {
            "conventional": "brainstem (whole organ)",
            "sbrt_1fx": "brainstem excluding medulla (UK SABR 2022 Table 6)",
            "sbrt_3fx": "brainstem excluding medulla (UK SABR 2022 Table 6)",
            "sbrt_5fx": "brainstem excluding medulla (UK SABR 2022 Table 6)",
        },
    },
    "optic_pathway": {
        "name": "Optic pathway (nerves and chiasm together)",
        "level": "hard",
        "sbrt_1fx": {"d0_035cc": 10.0},
        "sbrt_3fx": {"d0_035cc": 20.0},
        "sbrt_5fx": {"d0_035cc": 25.0},
        "source": (
            "SBRT 10/20/25 Gy: UK SABR 2022 (PMID 35272913) Table 6, D0.035 cc "
            "for 'Optic pathway', mandatory column (optimal column 8/15/22.5 Gy). "
            "The HyTEC analysis behind it (Milano et al., PMID 29534899) reports "
            "point-dose tolerance for the entire optic apparatus, which may be "
            "delineated as separate components."
        ),
        "note": (
            "D0.035 cc of the combined pathway cannot be reconstructed from "
            "component D0.035 cc values, so the optic_nerve and optic_chiasm "
            "rows carry no SBRT limits: 0.020 cc at 28 Gy in each of two "
            "disjoint components with 20 Gy elsewhere passes a component-wise "
            "check at 25 Gy while the pathway D0.035 cc is 28 Gy."
        ),
        "source_role": {
            "sbrt_1fx": "mandatory limit (UK SABR 2022 Table 6; optimal column 8 Gy not used)",
            "sbrt_3fx": "mandatory limit (UK SABR 2022 Table 6; optimal column 15 Gy not used)",
            "sbrt_5fx": "mandatory limit (UK SABR 2022 Table 6; optimal column 22.5 Gy not used)",
        },
        "required_structure": {
            "sbrt_1fx": "optic pathway (optic nerves and chiasm as one structure; UK SABR 2022 Table 6)",
            "sbrt_3fx": "optic pathway (optic nerves and chiasm as one structure; UK SABR 2022 Table 6)",
            "sbrt_5fx": "optic pathway (optic nerves and chiasm as one structure; UK SABR 2022 Table 6)",
        },
    },
    "optic_chiasm": {
        "name": "Optic chiasm",
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "source": (
            "conventional 54 Gy maximum: departmental selection (QUANTEC 2010 "
            "gives Dmax <55 Gy). SBRT limits are defined on the whole optic "
            "pathway and live in the optic_pathway row; this component row "
            "carries none because component D0.035 cc values do not bound the "
            "pathway value"
        ),
        "source_role": {
            "conventional": "departmental selection (QUANTEC 2010 gives Dmax <55 Gy)",
        },
    },
    "optic_nerve": {
        "name": "Optic nerve",
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "source": (
            "conventional 54 Gy maximum: departmental selection (QUANTEC 2010 "
            "gives Dmax <55 Gy). SBRT limits are defined on the whole optic "
            "pathway and live in the optic_pathway row; this component row "
            "carries none because component D0.035 cc values do not bound the "
            "pathway value"
        ),
        "source_role": {
            "conventional": "departmental selection (QUANTEC 2010 gives Dmax <55 Gy)",
        },
    },
    "lens": {
        "name": "Lens",
        "level": "hard",
        "conventional": {"dmax": 10.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 1.5},
        "source": (
            "conventional 10 Gy: departmental limit (lens tolerance literature; "
            "the QUANTEC 2010 supplement has no lens review). SBRT 1 fx 1.5 Gy: "
            "UK SABR 2022 (PMID 35272913) Table 6, D0.035 cc, optimal column; the "
            "mandatory column is blank"
        ),
        "source_role": {
            "conventional": "departmental limit",
            "sbrt_1fx": "optimal target (UK SABR 2022 Table 6; mandatory column blank)",
        },
        "grading_note": (
            "departmental policy enforces the UK SABR optimal target as a hard "
            "limit: 1.6 Gy in one fraction fails the plan although the source "
            "sets no mandatory value"
        ),
    },
    "parotid_contralateral": {
        "name": "Parotid (contralateral)",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 26.0, "unit": "Gy"},
        "source": "Departmental H&N IMRT planning target (not a QUANTEC value)",
        "source_role": {"conventional": "departmental planning target"},
        "note": (
            "Outcome targeted: long-term xerostomia. QUANTEC 2010 (Deasy et al., "
            "PMID 20171519) instead gives a paired-gland rule - at least one "
            "parotid mean <20 Gy, or both glands <25 Gy - which check_plan() "
            "applies when both parotids are supplied."
        ),
    },
    "parotid_ipsilateral": {
        "name": "Parotid (ipsilateral)",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 30.0, "unit": "Gy"},
        "source": "Departmental H&N IMRT planning target (not a QUANTEC value)",
        "source_role": {"conventional": "departmental planning target"},
        "note": (
            "Outcome targeted: long-term xerostomia. See parotid_contralateral "
            "for the QUANTEC paired-gland rule applied in check_plan()."
        ),
    },
    "cochlea": {
        "name": "Cochlea",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 45.0, "unit": "Gy"},
        "source": (
            "QUANTEC 2010 hearing (Bhandare et al., PMID 20171518): mean dose "
            "<=45 Gy, conventional fractionation"
        ),
        "source_role": {
            "conventional": "QUANTEC 2010 recommended mean dose (conventional fractionation)"
        },
    },
    "mandible": {
        "name": "Mandible",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmax": 70.0, "v60": 30.0, "unit": "Gy"},
        "source": (
            "Departmental H&N protocol (ORN literature; the QUANTEC 2010 "
            "supplement has no mandible review)"
        ),
        "source_role": {"conventional": "departmental planning target"},
    },
    "pharyngeal_constrictors": {
        "name": "Pharyngeal constrictors",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 50.0, "unit": "Gy"},
        "source": "Departmental H&N IMRT target; cf. QUANTEC larynx/pharynx 2010 (Rancati et al.)",
        "source_role": {"conventional": "departmental planning target"},
    },
    "lacrimal_gland": {
        "name": "Lacrimal gland",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 25.0, "unit": "Gy"},
        "source": "Departmental target (Shanghai Ninth People's Hospital)",
        "source_role": {"conventional": "departmental planning target"},
    },
    "brachial_plexus": {
        "name": "Brachial plexus",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmax": 66.0, "unit": "Gy"},
        "sbrt_1fx": {"dmax": 17.5},
        "sbrt_3fx": {"dmax": 24.0},
        "sbrt_5fx": {"dmax": 30.5},
        "source": (
            "conventional 66 Gy maximum: departmental selection (point maximum); "
            "published head and neck protocols such as NRG-HN005 specify "
            "left/right D0.03 cc, which is not interchangeable with a point "
            "maximum. SBRT 17.5/24/30.5 Gy: AAPM TG-101 (Benedict et al. 2010, "
            "PMID 20879569) Table III, suggested maximum point dose (defined as "
            "0.035 cc or less; Table III lists a separate 3 cc criterion that "
            "this checker does not evaluate)"
        ),
        "source_role": {
            "conventional": "departmental selection (point maximum; not a published D0.03 cc criterion)",
            "sbrt_1fx": "suggested maximum point dose (AAPM TG-101 Table III; separate 3 cc criterion not checked)",
            "sbrt_3fx": "suggested maximum point dose (AAPM TG-101 Table III; separate 3 cc criterion not checked)",
            "sbrt_5fx": "suggested maximum point dose (AAPM TG-101 Table III; separate 3 cc criterion not checked)",
        },
        "grading_note": (
            "departmental policy grades exceedance as soft: a one-fraction "
            "point maximum above 17.5 Gy is reported as exceeded while the "
            "plan may still pass"
        ),
    },
    "oral_cavity": {
        "name": "Oral cavity",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 40.0, "unit": "Gy"},
        "source": "Departmental H&N IMRT protocol (not a QUANTEC value)",
        "source_role": {"conventional": "departmental planning target"},
    },
    "larynx": {
        "name": "Larynx",
        "level": "soft",
        "soft_limit_pct": 10.0,
        "conventional": {"dmean": 45.0, "unit": "Gy"},
        "source": (
            "Departmental target 45 Gy; QUANTEC 2010 larynx (Rancati et al.) "
            "recommends Dmean <=44 Gy for an uninvolved larynx"
        ),
        "source_role": {
            "conventional": "departmental planning target (QUANTEC 2010 larynx recommends <=44 Gy)"
        },
    },
}

# Departmental re-irradiation options for the nominal prescription-level
# comparison in ``compare_reirradiation_eqd2``. ``reference_eqd2`` values are
# departmental references, not organ-specific tolerances or validated
# clinical thresholds; ``min_gap_years`` is a display filter for the
# comparison, not an eligibility rule.
REIRRADIATION_REGIMENS: dict = {
    "quad_shot_io": {
        "name": "Quad-Shot + Pembrolizumab",
        "prescription": (
            "14.8 Gy in 4 fractions per cycle (3.7 Gy BID, >=6 h apart, over 2 "
            "consecutive days); up to 3 cycles = 44.4 Gy in 12 fx, placed between "
            "pembrolizumab cycles 2-3, 6-7 and 11-12 (never on ICI infusion day); "
            "later cycles at the treating radiation oncologist's discretion "
            "(NCT04454489 v2023-06-26, sections 4.3.3/4.3.6)"
        ),
        "dose_per_fx": 3.7,
        "fractions_per_cycle": 4,
        "cycles": 3,
        "evidence": (
            "Schedule: NCT04454489 protocol v2023-06-26 sections 4.3.3/4.3.6; "
            "fraction dose and twice-daily delivery also in JAMA Otolaryngol "
            "2026 (PMID 42313403). The >=3-year display filter is a departmental "
            "choice: the trial excludes radiotherapy to the target region within "
            "30 days and prior head & neck radiotherapy precluding safe delivery "
            "per physician judgment (sections 3.2.1-3.2.2), with no three-year "
            "minimum"
        ),
        "min_gap_years": 3.0,
        "gap_basis": "departmental display filter (>=3 years); the trial protocol sets no minimum interval",
        "reference_eqd2": 50.0,
    },
    "q3w_io": {
        "name": "Q3w 3.5 Gy + IO/ADC",
        "prescription": "3.5 Gy x 1 fx Q3w x 6 cycles",
        "dose_per_fx": 3.5,
        "fractions_per_cycle": 1,
        "cycles": 6,
        "evidence": "Departmental regimen, unpublished (Shanghai Ninth People's Hospital)",
        "min_gap_years": 0.5,
        "gap_basis": "departmental practice (unpublished regimen); shown from 6 months",
        "reference_eqd2": 50.0,
    },
    "conventional": {
        "name": "Conventional 2 Gy/fx",
        "prescription": "2 Gy x 15 fx (typical starting course)",
        "dose_per_fx": 2.0,
        "fractions_per_cycle": 15,
        "cycles": 1,
        "evidence": "Standard clinical practice",
        "min_gap_years": 0.0,
        "gap_basis": "no gap filter - shown for every gap; not an eligibility statement",
        "reference_eqd2": 60.0,
    },
    "sbrt_continuous": {
        "name": "SBRT 5.5 Gy x 5 (departmental)",
        "prescription": "5.5 Gy x 5 fx (midpoint of a departmental 5-6 Gy range)",
        "dose_per_fx": 5.5,
        "fractions_per_cycle": 5,
        "cycles": 1,
        "evidence": (
            "Dose: departmental protocol, unpublished. Gap: Tham et al. 2024 "
            "review (PMID 38892731, section 5.1 prefers more than two years "
            "counted from the initial radiotherapy and weighs other selection "
            "factors). Echevarria et al. 2023 phase 1 (PMID 37105404) tested "
            "6-8 Gy x 5 with cisplatin, a different schedule"
        ),
        "min_gap_years": 2.0,
        "gap_basis": (
            "departmental display rule: >=2 years, inclusive. Tham et al. 2024 "
            "section 5.1 (PMID 38892731) prefers more than two years from the "
            "initial radiotherapy, distinguishes that from the time since the "
            "most recent course, and weighs other selection factors; the "
            "inclusive boundary is a local choice for showing this option"
        ),
        "reference_eqd2": 50.0,
    },
}
