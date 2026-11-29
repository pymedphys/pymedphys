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


"""Head & neck constraint data: OAR limits and re-irradiation regimens.

Departmental choices live here, separate from the checking and
calculation logic in ``head_neck_dvh``: published limits carry their
source strings, while institutional targets, gap filters and
screening thresholds are labelled as departmental. Importing the
names from ``head_neck_dvh`` continues to work.
"""

# ── OAR Constraint Database ───────────────────────────────

HEAD_NECK_CONSTRAINTS: dict[str, dict] = {
    # --- Hard constraints (one-strike: any exceedance is a hard fail) ---
    "spinal_cord": {
        "level": "hard",
        "conventional": {"dmax": 45.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 14.0},
        "sbrt_3fx": {"d0_035cc": 20.3},
        "sbrt_5fx": {"d0_035cc": 25.3},
        "source": "conventional 45 Gy: departmental hard limit (risk data: QUANTEC 2010, Kirkpatrick - Dmax 50 Gy at 2 Gy/fx ~0.2% myelopathy); SBRT 14/20.3/25.3 Gy: UK SABR 2022 (PMID:35272913) Table 5, D0.035 cc",
        "note": "Animal model extrapolation for the conventional limit; the SBRT numbers are consensus tolerance doses for D0.035 cc.",
        "required_structure": {
            "conventional": "spinal cord (anatomical cord, full cross-section)",
            "sbrt_1fx": "cord PRV (spinal targets) or bony canal (non-spinal targets)",
            "sbrt_3fx": "cord PRV (spinal targets) or bony canal (non-spinal targets)",
            "sbrt_5fx": "cord PRV (spinal targets) or bony canal (non-spinal targets)",
        },
    },
    "brainstem": {
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 15.0},
        "sbrt_3fx": {"d0_035cc": 23.1},
        "sbrt_5fx": {"d0_035cc": 31.0},
        "source": "conventional 54 Gy: QUANTEC 2010 (Dmax <54 Gy); SBRT 15/23.1/31 Gy: UK SABR 2022 (PMID:35272913) Table 6, D0.035 cc",
        "required_structure": {
            "conventional": "brainstem (whole organ)",
            "sbrt_1fx": "brainstem excluding medulla (UK SABR 2022 Table 6)",
            "sbrt_3fx": "brainstem excluding medulla (UK SABR 2022 Table 6)",
            "sbrt_5fx": "brainstem excluding medulla (UK SABR 2022 Table 6)",
        },
    },
    "optic_chiasm": {
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 10.0},
        "sbrt_3fx": {"d0_035cc": 20.0},
        "sbrt_5fx": {"d0_035cc": 25.0},
        "source": "conventional 54 Gy: departmental limit (QUANTEC 2010 gives Dmax <55 Gy); SBRT 10/20/25 Gy: UK SABR 2022 (PMID:35272913) Table 6, D0.035 cc",
    },
    "optic_nerve": {
        "level": "hard",
        "conventional": {"dmax": 54.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 10.0},
        "sbrt_3fx": {"d0_035cc": 20.0},
        "sbrt_5fx": {"d0_035cc": 25.0},
        "source": "conventional 54 Gy: departmental limit (QUANTEC 2010 gives Dmax <55 Gy); SBRT 10/20/25 Gy: UK SABR 2022 (PMID:35272913) Table 6, D0.035 cc",
    },
    "lens": {
        "level": "hard",
        "conventional": {"dmax": 10.0, "unit": "Gy"},
        "sbrt_1fx": {"d0_035cc": 1.5},
        "source": "conventional 10 Gy: institutional H&N protocol (lens tolerance literature; the QUANTEC 2010 supplement has no lens review). SBRT 1 fx 1.5 Gy: UK SABR 2022 (PMID:35272913) Table 6, D0.035 cc",
    },
    # --- Soft constraints ---
    "parotid_contralateral": {
        "level": "soft",
        "conventional": {"dmean": 26.0, "unit": "Gy"},
        "source": "Institutional H&N IMRT protocol planning target (not a QUANTEC value)",
        "note": "Outcome targeted: long-term xerostomia. QUANTEC 2010 (Deasy et al., PMID 20171519) instead gives a paired-gland rule - at least one parotid mean <20 Gy, or both glands <25 Gy - which check_plan() applies when both parotids are supplied.",
    },
    "parotid_ipsilateral": {
        "level": "soft",
        "conventional": {"dmean": 30.0, "unit": "Gy"},
        "source": "Institutional H&N IMRT protocol planning target (not a QUANTEC value)",
        "note": "Outcome targeted: long-term xerostomia. See parotid_contralateral for the QUANTEC paired-gland rule applied in check_plan().",
    },
    "cochlea": {
        "level": "soft",
        "conventional": {"dmean": 45.0, "unit": "Gy"},
        "source": "QUANTEC 2010 (mean dose <=45 Gy, Dmean for hearing loss)",
    },
    "mandible": {
        "level": "soft",
        "conventional": {"dmax": 70.0, "v60": 30.0, "unit": "Gy"},
        "source": "Institutional H&N protocol (ORN literature; the QUANTEC 2010 supplement has no mandible review)",
    },
    "pharyngeal_constrictors": {
        "level": "soft",
        "conventional": {"dmean": 50.0, "unit": "Gy"},
        "source": "Institutional H&N IMRT target; cf. QUANTEC larynx/pharynx 2010 (Rancati et al.)",
    },
    "lacrimal_gland": {
        "level": "soft",
        "conventional": {"dmean": 25.0, "unit": "Gy"},
        "source": "Shanghai Ninth People's Hospital departmental target",
    },
    "brachial_plexus": {
        "level": "soft",
        "conventional": {"dmax": 66.0, "unit": "Gy"},
        "sbrt_1fx": {"dmax": 17.5},
        "sbrt_3fx": {"dmax": 24.0},
        "sbrt_5fx": {"dmax": 30.5},
        "source": "conventional 66 Gy: RTOG H&N protocols (60-66 Gy); SBRT 17.5/24/30.5 Gy: AAPM TG-101 2010 Table III, maximum point dose (defined as 0.035 cc or less; Table III lists a separate 3 cc criterion)",
    },
    "oral_cavity": {
        "level": "soft",
        "conventional": {"dmean": 40.0, "unit": "Gy"},
        "source": "Institutional H&N IMRT protocol (not a QUANTEC value)",
    },
    "larynx": {
        "level": "soft",
        "conventional": {"dmean": 45.0, "unit": "Gy"},
        "source": "Institutional target 45 Gy; QUANTEC 2010 (Rancati et al.) recommends Dmean <=44 Gy for uninvolved larynx",
    },
}


# ── Re-Irradiation Dose Estimation ─────────────────────────

REIRRADIATION_REGIMENS = {
    "quad_shot_io": {
        "name": "Quad-Shot + Pembrolizumab",
        "prescription": "14.8 Gy in 4 fractions per cycle (3.7 Gy BID, >=6 h apart, over 2 consecutive days); up to 3 cycles = 44.4 Gy in 12 fx, placed between pembrolizumab cycles 2-3, 6-7 and 11-12 (never on ICI infusion day); later cycles at the treating radiation oncologist's discretion (NCT04454489 v2023-06-26, sections 4.3.3/4.3.6)",
        "dose_per_fx": 3.7,
        "fractions_per_cycle": 4,
        "cycles": 3,  # 12 fx, 44.4 Gy total
        "evidence": "Schedule: NCT04454489 protocol v2023-06-26 sections 4.3.3/4.3.6; fraction dose and twice-daily delivery also in JAMA Otolaryngol 2026 (PMID:42313403). The >=3-year gap filter is a departmental selection policy: the trial excludes radiotherapy to the target region within 30 days and prior head & neck radiotherapy precluding safe delivery per physician judgment (sections 3.2.1-3.2.2), with no three-year minimum",
        "min_gap_years": 3.0,
        "gap_basis": "departmental selection policy (conservative local filter)",
        "screening_threshold_eqd2": 50.0,
    },
    "q3w_io": {
        "name": "Q3w 3.5 Gy + IO/ADC",
        "prescription": "3.5 Gy x 1 fx Q3w x 6 cycles",
        "dose_per_fx": 3.5,
        "fractions_per_cycle": 1,
        "cycles": 6,  # 6 fx, 21.0 Gy total
        "evidence": "Institutional regimen, unpublished (Shanghai Ninth People's Hospital)",
        "min_gap_years": 0.5,
        "gap_basis": "departmental practice (unpublished regimen)",
        "screening_threshold_eqd2": 50.0,
    },
    "conventional": {
        "name": "Conventional 2 Gy/fx",
        "prescription": "2 Gy x 15 fx (typical starting course)",
        "dose_per_fx": 2.0,
        "fractions_per_cycle": 15,
        "cycles": 1,  # 15 fx, 30.0 Gy total
        "evidence": "Standard clinical practice",
        "min_gap_years": 0.0,
        "gap_basis": "none - this option is always eligible",
        "screening_threshold_eqd2": 60.0,  # cumulative BED3 = 100 Gy
    },
    "sbrt_continuous": {
        "name": "SBRT 5.5 Gy x 5 (institutional)",
        "prescription": "5.5 Gy x 5 fx (midpoint of a departmental 5-6 Gy range)",
        "dose_per_fx": 5.5,
        "fractions_per_cycle": 5,
        "cycles": 1,  # 5 fx, 27.5 Gy total
        "evidence": (
            "Dose: institutional protocol, unpublished. Gap: Tham et al. 2024 "
            "review (PMID:38892731, section 5.1 prefers >2 yr). Echevarria "
            "et al. 2023 phase 1 (PMID:37105404) tested 6-8 Gy x 5 with "
            "cisplatin, a different schedule"
        ),
        "min_gap_years": 2.0,
        "gap_basis": "published review preference: Tham et al. 2024 section 5.1 prefers more than two years (PMID:38892731)",
        "screening_threshold_eqd2": 50.0,
    },
}
