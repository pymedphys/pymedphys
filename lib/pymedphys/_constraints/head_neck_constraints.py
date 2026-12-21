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
- ``grading_notes`` where the two differ: the departmental policy that
  departs from the source role, keyed by the modality it describes. Other
  modalities of the same organ use the organ's own ``level``.

Re-irradiation options carry ``reference_eqd2`` values and gap filters
that are departmental references for a nominal comparison, not validated
clinical thresholds or eligibility rules. Importing the names from
``head_neck_dvh`` continues to work.

UK SABR 2022 (PMID 35272913) Tables 5-6 give an optimal and a mandatory
column per fraction count; where both exist this table uses the mandatory
column and records that in ``source_role``.
"""

# UK SABR 2022 spinal constraints (Table 5): the SBRT cord limit applies to
# the cord PRV for spinal targets at the level of the cord, and to the bony
# canal without a PRV for non-spinal targets.
_CORD_SVRT_STRUCTURE = (
    "spinal targets at the cord level: spinal cord contoured on the "
    "co-registered MRI with a PRV whose margin the centre defines "
    "(typically 1-3 mm), limit applied to the cord PRV; non-spinal "
    "targets: bony canal along the whole spine as the cord/cauda equina "
    "surrogate, neural foraminae excluded, no PRV (UK SABR 2022 spinal "
    "constraints, Table 5)"
)

_OPTIC_STRUCTURE = (
    "the complete optic apparatus as defined by the applicable protocol - "
    "optic nerves from the posterior globes, chiasm and, where that "
    "definition includes them, the proximal optic tracts - contoured and "
    "measured as one structure (UK SABR 2022 Table 6 names the 'optic "
    "pathway'; Milano et al. 2021 section 3)"
)

_PLEXUS_SBRT_GRADING = (
    "departmental policy grades the TG-101 suggested maximum as soft: a "
    "point maximum above the listed value is reported as exceeded while "
    "the plan may still pass"
)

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
            "PMID 20171517, section 8) associates with about 0.2% myelopathy risk "
            "at 2 Gy per fraction, an estimate from the Schultheiss 2008 human "
            "cervical-cord model (PMID 18243570); SBRT 14/20.3/25.3 Gy: UK SABR "
            "2022 (PMID 35272913) Table 5, D0.035 cc, mandatory column. That "
            "table's endpoint column reads 'Radiation myelopathy (1-5% risk for "
            "1-5#)' and cites Sahgal et al. HyTEC (PMID 31606528) for it; HyTEC "
            "modelled the risk from de novo spinal SBRT point maximum doses"
        ),
        "note": (
            "The 45 Gy conventional maximum is a departmental selection; the "
            "QUANTEC figure is a human dose-response estimate, not an animal-model "
            "extrapolation. The review cautions that estimates far out in the tail "
            "of the dose-response function depend on the statistical distribution "
            "used to model it. The SBRT numbers are consensus tolerance doses for "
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
            "sbrt_1fx": _CORD_SVRT_STRUCTURE,
            "sbrt_3fx": _CORD_SVRT_STRUCTURE,
            "sbrt_5fx": _CORD_SVRT_STRUCTURE,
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
            "conventional 54 Gy, photons: QUANTEC 2010 brainstem (Mayo et al., "
            "PMID 20171516) - the abstract reads 'the entire brainstem may be "
            "treated to 54 Gy using conventional fractionation using photons with "
            "limited risk of severe or permanent neurological effects', section 8 "
            "restates the 54 Gy recommendation without naming the radiation type, "
            "and Table 1 lists photon and particle constraints separately; the "
            "check compares a supplied "
            "maximum dose with 54 Gy and passes at equality. Mayo et al. also "
            "note that smaller volumes of the brainstem (1-10 mL) may be "
            "irradiated to maximum doses of 59 Gy for dose fractions <=2 Gy; "
            "this scalar checker takes no volume input for that alternative. "
            "The sub-1% figure in "
            "section 6 belongs to an illustrative change of LKB model "
            "parameters, not to a recommendation. SBRT 15/23.1/31 Gy: UK SABR "
            "2022 (PMID 35272913) Table 6, D0.035 cc, 'Brainstem (not medulla)', "
            "mandatory column"
        ),
        "source_role": {
            "conventional": (
                "QUANTEC 2010 recommendation, section 8, photon dose "
                "(whole-brainstem 54 Gy, conventional fractionation, limited risk "
                "of severe or permanent neurological effects)"
            ),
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
        "name": "Optic pathway (whole optic apparatus)",
        "level": "hard",
        "sbrt_1fx": {"d0_035cc": 10.0},
        "sbrt_3fx": {"d0_035cc": 20.0},
        "sbrt_5fx": {"d0_035cc": 25.0},
        "source": (
            "SBRT 10/20/25 Gy: UK SABR 2022 (PMID 35272913) Table 6, D0.035 cc "
            "for 'Optic pathway', mandatory column (optimal column 8/15/22.5 Gy). "
            "The HyTEC analysis behind it (Milano et al., PMID 29534899) reports "
            "point-dose tolerance for the optic apparatus; its section 3 notes "
            "variation in how the apparatus is contoured and the ESTRO-ACROP "
            "suggestion that the anterior and posterior limbs extend 5 mm to "
            "include the start of the optic nerves anteriorly and the optic "
            "tracts posteriorly."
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
            "sbrt_1fx": _OPTIC_STRUCTURE,
            "sbrt_3fx": _OPTIC_STRUCTURE,
            "sbrt_5fx": _OPTIC_STRUCTURE,
        },
    },
    "optic_chiasm": {
        "name": "Optic chiasm",
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "source": (
            "conventional 54 Gy maximum: departmental selection (QUANTEC 2010 "
            "optic nerve/chiasm review, PMID 20171514, section 8: RION incidence "
            "unusual for Dmax <55 Gy, particularly for fraction sizes <2 Gy). "
            "SBRT limits are defined on the whole optic "
            "pathway and live in the optic_pathway row; this component row "
            "carries none because component D0.035 cc values do not bound the "
            "pathway value"
        ),
        "source_role": {
            "conventional": (
                "departmental selection (QUANTEC 2010 optic nerve/chiasm review, "
                "PMID 20171514, section 8: RION incidence unusual for Dmax <55 Gy, "
                "particularly for fraction sizes <2 Gy)"
            ),
        },
    },
    "optic_nerve": {
        "name": "Optic nerve",
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "source": (
            "conventional 54 Gy maximum: departmental selection (QUANTEC 2010 "
            "optic nerve/chiasm review, PMID 20171514, section 8: RION incidence "
            "unusual for Dmax <55 Gy, particularly for fraction sizes <2 Gy). "
            "SBRT limits are defined on the whole optic "
            "pathway and live in the optic_pathway row; this component row "
            "carries none because component D0.035 cc values do not bound the "
            "pathway value"
        ),
        "source_role": {
            "conventional": (
                "departmental selection (QUANTEC 2010 optic nerve/chiasm review, "
                "PMID 20171514, section 8: RION incidence unusual for Dmax <55 Gy, "
                "particularly for fraction sizes <2 Gy)"
            ),
        },
    },
    "lens": {
        "name": "Lens",
        "level": "hard",
        "conventional": {"dmax": 10.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 1.5},
        "source": (
            "conventional 10 Gy: departmental limit (the QUANTEC 2010 supplement "
            "has no lens review). SBRT 1 fx 1.5 Gy: "
            "UK SABR 2022 (PMID 35272913) Table 6, D0.035 cc, optimal column; the "
            "mandatory column is blank"
        ),
        "source_role": {
            "conventional": "departmental limit",
            "sbrt_1fx": "optimal target (UK SABR 2022 Table 6; mandatory column blank)",
        },
        "grading_notes": {
            "sbrt_1fx": (
                "departmental policy enforces the UK SABR optimal target as a "
                "hard limit: 1.6 Gy in one fraction fails the plan although the "
                "source sets no mandatory value"
            ),
        },
    },
    "parotid_contralateral": {
        "name": "Parotid (contralateral)",
        "level": "soft",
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
        "conventional": {"dmax": 70.0, "v60": 30.0},
        "source": (
            "Departmental H&N protocol (the QUANTEC 2010 supplement has no "
            "mandible review); dmax is a dose in Gy and v60 is a percentage of "
            "the structure volume, so the two limits are not in the same unit"
        ),
        "source_role": {"conventional": "departmental planning target"},
    },
    "pharyngeal_constrictors": {
        "name": "Pharyngeal constrictors",
        "level": "soft",
        "conventional": {"dmean": 50.0, "unit": "Gy"},
        "source": (
            "Departmental H&N IMRT target; QUANTEC 2010 larynx/pharynx (Rancati "
            "et al., PMID 20171520) section B.8 recommends minimizing the volume "
            "of pharyngeal constrictors and larynx receiving >=60 Gy and reducing "
            "the volume receiving >=50 Gy; it gives no numeric mean-dose limit"
        ),
        "source_role": {"conventional": "departmental planning target"},
    },
    "lacrimal_gland": {
        "name": "Lacrimal gland",
        "level": "soft",
        "conventional": {"dmean": 25.0, "unit": "Gy"},
        "source": "Departmental target (Shanghai Ninth People's Hospital)",
        "source_role": {"conventional": "departmental planning target"},
    },
    "brachial_plexus": {
        "name": "Brachial plexus",
        "level": "soft",
        "conventional": {"dmax": 66.0, "unit": "Gy"},
        "sbrt_1fx": {"dmax": 17.5},
        "sbrt_3fx": {"dmax": 24.0},
        "sbrt_5fx": {"dmax": 30.5},
        "source": (
            "conventional 66 Gy maximum: departmental selection (point maximum); "
            "NRG-HN005 (NCT03952585, protocol version 21 August 2023) Table "
            "5.2.7C specifies BrachialPlexus_R/L D0.03cc <=66 Gy and defines "
            "maximum dose as D0.03cc, which is not interchangeable with a point "
            "maximum. SBRT 17.5/24/30.5 Gy: AAPM TG-101 (Benedict et al. 2010, "
            "PMID 20879569) Table III, suggested maximum point dose (defined as "
            "0.035 cc or less; Table III lists a separate 3 cc criterion that "
            "this checker does not evaluate)"
        ),
        "source_role": {
            "conventional": (
                "departmental selection (point maximum; not a published "
                "D0.03 cc criterion)"
            ),
            "sbrt_1fx": (
                "suggested maximum point dose (AAPM TG-101 Table III; "
                "separate 3 cc criterion not checked)"
            ),
            "sbrt_3fx": (
                "suggested maximum point dose (AAPM TG-101 Table III; "
                "separate 3 cc criterion not checked)"
            ),
            "sbrt_5fx": (
                "suggested maximum point dose (AAPM TG-101 Table III; "
                "separate 3 cc criterion not checked)"
            ),
        },
        "grading_notes": {
            "sbrt_1fx": _PLEXUS_SBRT_GRADING,
            "sbrt_3fx": _PLEXUS_SBRT_GRADING,
            "sbrt_5fx": _PLEXUS_SBRT_GRADING,
        },
    },
    "oral_cavity": {
        "name": "Oral cavity",
        "level": "soft",
        "conventional": {"dmean": 40.0, "unit": "Gy"},
        "source": "Departmental H&N IMRT protocol (not a QUANTEC value)",
        "source_role": {"conventional": "departmental planning target"},
    },
    "larynx": {
        "name": "Larynx",
        "level": "soft",
        "conventional": {"dmean": 45.0, "unit": "Gy"},
        "source": (
            "Departmental target 45 Gy; QUANTEC 2010 larynx/pharynx (Rancati "
            "et al., PMID 20171520) sections A.7-A.8 recommend mean laryngeal "
            "dose <=44 Gy and larynx V50Gy <=27% to minimize the risks of "
            "laryngeal edema; only the mean dose is modelled here"
        ),
        "source_role": {
            "conventional": (
                "departmental planning target (QUANTEC 2010 larynx/pharynx "
                "recommends mean laryngeal dose <=44 Gy)"
            ),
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
            "3.7 Gy per fraction, twice daily (>=6 h apart) over 2 consecutive "
            "days = 14.8 Gy in 4 fractions per cycle; up to 3 cycles = 44.4 Gy "
            "in 12 fractions (NCT04454489 protocol, sections 4.3.3 and 4.3.6)"
        ),
        "dose_per_fx": 3.7,
        "fractions_per_cycle": 4,
        "cycles": 3,
        "evidence": (
            "Schedule: NCT04454489 protocol (version 26 June 2023), sections "
            "4.3.3 and 4.3.6; fraction dose and twice-daily delivery also in "
            "Hughes RT et al., JAMA Otolaryngol Head Neck Surg "
            "2026;152(8):768-775 (PMID 42313403). The >=3-year display filter "
            "is a departmental rule; its three years are longer than the "
            "trial's exclusion of radiation therapy to the planned target "
            "region within 30 days of registration (section 3.2.1). The "
            "clinician assessment of prior head and neck radiotherapy "
            "(section 3.2.2) and the trial's other eligibility criteria are "
            "separate matters and are not modelled here"
        ),
        "min_gap_years": 3.0,
        "gap_basis": (
            "departmental display filter (>=3 years), longer than the trial's "
            "30-day exclusion of target-region irradiation (NCT04454489 "
            "section 3.2.1)"
        ),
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
        "prescription": "2 Gy x 15 fx (local illustrative prescription)",
        "dose_per_fx": 2.0,
        "fractions_per_cycle": 15,
        "cycles": 1,
        "evidence": (
            "Local illustrative prescription (Shanghai Ninth People's Hospital) "
            "for the worked comparison; not a published recommendation or a "
            "standard of care"
        ),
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
            "review (PMID 38892731, section 5.1: a gap of 'more than two years "
            "from their initial radiotherapy, but definitely more than six "
            "months from their previous treatment', with other selection "
            "factors weighed). Echevarria et al. 2023 phase 1 (PMID 37105404) "
            "tested 6-8 Gy x 5 every other day with cisplatin 15 mg/m2 before "
            "every fraction, a different schedule"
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
