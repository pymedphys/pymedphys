# ruff: noqa: E741

"""
Created on Fri Mar 13 14:16:40 2020

@author: D Buckle

*******************************************************************************
Collection of classes to perform calculations of plan complexity metrics using
an input of mlcDataEval as produced by 'PlanOperations.py'

Metrics
    Base class for all the other metric classes to be derived from. The same
    operations will probably be needed for all metrics and this will save on
    repeating code.

ModulationComplexity
    Has methods to calculate the Leaf Sequence Variability and Aperture Area
    Variability. This experimental calculation assumes
    the VMAT definition i.e. the average of two control points to take into
    account the moving jaws/leaves in between CP. This should still work for
    step/shoot IMRT as these have two CP/segment where the jaw/MLC positions
    are identical and the MU on the 1st one is 0.


BeamComplexity - Has methods which calculate:
    - aperture area (AA)
    - aperture perimeter (AP)
    - aperture irregularity (AI)
    - beam area (BA)
    - beam irregularity (BI)
    - beam modulation (BM)
*******************************************************************************
"""

from math import pi

from pymedphys._imports import numpy as np

from . import data as MLCdata
from .operations import getBeamType, getMLCdata


class jawPositionError(ValueError):
    pass


class Metrics:
    def __init__(self, **kwargs):
        # initialiser function to define the default values of 0 for all parameters
        # and to pre-calculate the relevant parameters for the calculation
        self.ds = kwargs.get("ds")
        result = getMLCdata(self.ds)
        self.mlcData = result[0]
        self.jawData = result[1]
        self.segWeightData = result[2]
        self.maxSep = result[3]
        self.maxSepSum = result[4]
        self.maxPositions = result[5]
        self.maxJawPos = result[6]
        self.leafThicknesses = MLCdata.TrueBeamThick
        self.leafIndices = MLCdata.TrueBeam

        #        self.demographics = getDemographics()

        if self.mlcData is not None:
            self.beamNames = list(self.mlcData.keys())


#            self.controlPoints = len(self.mlcData.get(self.beamNames[0]))
#            self.leafIndices = self.mlcData.get(self.beamNames[0])[0]


def _calcLSV(left, right, y1, y2, indices):
    visible = (indices <= float(y1)) & (indices >= float(y2))

    def variability(bank):
        positions = bank[visible]
        if len(positions) < 2 or np.ptp(positions) == 0:
            return 1.0
        return 1 - np.mean(np.abs(np.diff(positions))) / np.ptp(positions)

    return variability(left) * variability(right)


class ModulationComplexity(Metrics):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.calcLSV = _calcLSV
        print("Beginning Modulation Complexity Score calculation....")

    def __str__(self):
        return "str function to be coded later"

    def calcAAV(self, left, right, beamName, y1, y2, indices):
        leafSepSum = 0
        assert len(left) == len(right)
        for l in range(0, 60):  # looping round all the leaves
            if indices[l] > float(y1) or indices[l] < float(y2):
                continue
            leafSep = abs(right[l] - left[l])
            if leafSep > 0.5:
                leafSepSum = leafSepSum + leafSep
        maximum = self.maxSepSum[beamName]
        if maximum <= 0:
            raise ValueError("Modulation requires a non-empty beam aperture.")
        return leafSepSum / maximum

    def calcMCSs(self, b):
        mcsBeam = 0
        controlPoints = len(self.mlcData.get(b))
        for c in range(0, controlPoints - 1):
            indices = self.mlcData.get(b)[c][:, 0]
            A = self.mlcData.get(b)[c][:, 1]
            B = self.mlcData.get(b)[c][:, 2]
            y1 = self.jawData.get(b)[c][3, 1]
            y2 = self.jawData.get(b)[c][2, 1]
            lsvSeg = self.calcLSV(A, B, y1, y2, indices)
            aavSeg = self.calcAAV(A, B, b, y1, y2, indices)

            w = self.segWeightData.get(b)[c]

            mcsSeg = lsvSeg * aavSeg * w
            mcsBeam = mcsBeam + mcsSeg
        return mcsBeam

    #            print(f"MCS for beam {b}: ",round(mcsBeam,3))

    def calcMCSv(self, b):
        controlPoints = len(self.mlcData.get(b))
        mcsBeam = 0
        for c in range(0, controlPoints - 1):
            indices = self.mlcData.get(b)[c][:, 0]
            A = self.mlcData.get(b)[c][:, 1]
            B = self.mlcData.get(b)[c][:, 2]
            y1 = self.jawData.get(b)[c][3, 1]
            y2 = self.jawData.get(b)[c][2, 1]
            lsvSeg = self.calcLSV(A, B, y1, y2, indices)
            aavSeg = self.calcAAV(A, B, b, y1, y2, indices)

            indices = self.mlcData.get(b)[c + 1][:, 0]
            A = self.mlcData.get(b)[c + 1][:, 1]
            B = self.mlcData.get(b)[c + 1][:, 2]
            y1 = self.jawData.get(b)[c + 1][3, 1]
            y2 = self.jawData.get(b)[c + 1][2, 1]
            lsvSeg_ = self.calcLSV(A, B, y1, y2, indices)
            aavSeg_ = self.calcAAV(A, B, b, y1, y2, indices)

            l = (lsvSeg + lsvSeg_) / 2
            a = (aavSeg + aavSeg_) / 2
            w = self.segWeightData.get(b)[c]

            mcsSeg = l * a * w
            mcsBeam = mcsBeam + mcsSeg
        return mcsBeam

    def calcMCS(self):
        #        self.lsvPlan = {}
        #        self.aavPlan = {}
        beamNumber = 0
        mcsBeam = {}
        beamTypes = {}
        for b in self.beamNames:
            beamType = getBeamType(self.ds, beamNumber)
            beamNumber = beamNumber + 1
            #            print("Printing the beam type: ",beamType)
            if beamType == "STATIC":
                mcs = self.calcMCSs(b)
            elif beamType == "DYNAMIC":
                mcs = self.calcMCSv(b)
            else:
                raise ValueError("Modulation requires STATIC or DYNAMIC BeamType.")
            mcsBeam[b] = mcs
            beamTypes[b] = beamType
        print("Done.")
        return (mcsBeam, beamTypes)


#            print(f"MCS for beam {b}: ",round(mcsBeam,3))


def _open_strips(indices, left, right, y1, y2):
    # Keep the metric's 1 mm minimum gap. A leaf row is selected by its
    # centre, so cuts through part of a leaf are a discretisation.
    return (indices <= float(y1)) & (indices >= float(y2)) & (right - left >= 1)


def _calcApertureArea(indices, A, B, y1, y2):
    rows = _open_strips(indices, A, B, y1, y2)
    heights = np.asarray(MLCdata.TrueBeamThick)
    return np.sum((B - A)[rows] * heights[rows]) / 100  # mm² to cm²


def _calcAperturePerim(indices, A, B, y1, y2):
    # Each rectangular strip contributes four sides. Subtract the
    # shared edge twice wherever two adjacent openings overlap.
    rows = _open_strips(indices, A, B, y1, y2)
    heights = np.asarray(MLCdata.TrueBeamThick)
    half = np.sum((B - A + heights)[rows])
    overlap = np.minimum(B[:-1], B[1:]) - np.maximum(A[:-1], A[1:])
    shared = np.maximum(0, overlap[rows[:-1] & rows[1:]])
    return 2 * (half - np.sum(shared)) / 10  # mm to cm


class BeamComplexity(Metrics):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.calcApertureArea = _calcApertureArea
        self.calcAperturePerim = _calcAperturePerim

        print("Beginning Beam Complexity calculation....")

    #        if self.jawData == None:
    #            print("Jaw positions not supplied. You must supply jaw position data.")
    #            raise jawPositionError(self.jawData)

    def __str__(self):
        return "str function to be coded later"

    def calcApertureIrregularity(self, indices, A, B, y1, y2):
        AASeg = self.calcApertureArea(indices, A, B, y1, y2)
        if AASeg <= 0:
            raise ValueError("Irregularity requires a non-empty segment aperture.")
        APSeg = self.calcAperturePerim(indices, A, B, y1, y2)
        AISeg = (APSeg * APSeg) / (4 * pi * AASeg)
        return AASeg, APSeg, AISeg

    def calcBeamComplexity(self):
        beamArea = {}
        beamIrregularity = {}
        beamModulation = {}
        for b in self.beamNames:
            AABeam = 0
            AIBeam = 0
            beamMod = 0
            aMax = self.maxPositions.get(b)[:, 0]
            bMax = self.maxPositions.get(b)[:, 1]

            indices = self.mlcData.get(b)[0][:, 0]
            unionArea = self.calcApertureArea(indices, aMax, bMax, 200, -200)
            for c, w in self.segWeightData[b].items():
                if w == 0:
                    continue
                indices = self.mlcData.get(b)[c][:, 0]
                A = self.mlcData.get(b)[c][:, 1]
                B = self.mlcData.get(b)[c][:, 2]
                y1 = self.jawData.get(b)[c][3, 1]
                y2 = self.jawData.get(b)[c][2, 1]

                AASeg = self.calcApertureArea(indices, A, B, y1, y2)
                AABeam = AABeam + (AASeg * w)

                AISeg = self.calcApertureIrregularity(indices, A, B, y1, y2)[2]
                AIBeam = AIBeam + (AISeg * w)

                beamMod = 1 - (AABeam / unionArea)

            beamArea[b] = AABeam
            beamIrregularity[b] = AIBeam
            beamModulation[b] = beamMod

        print("Done.")
        return (beamArea, beamIrregularity, beamModulation)
