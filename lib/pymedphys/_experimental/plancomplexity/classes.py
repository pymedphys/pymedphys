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
    Variability as defined by McNiven et al (info.py). This calculation assumes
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
from .operations import getBeamType, getMLCdata, openInField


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
    # McNiven et al 2010: for each bank, compare adjacent leaves among the N
    # open leaf pairs within the Y jaws (the same pairs for both banks), and
    # multiply the two banks' values.
    assert len(left) == len(right)
    counted = openInField(indices, left, right, y1, y2)
    lsvSegment = 1
    for bank in (left, right):
        pos = np.asarray(bank, dtype=float)[counted]
        posMax = np.max(pos) - np.min(pos) if len(pos) > 1 else 0
        if posMax == 0:  # no leaf varies, so this factor is 1
            continue
        leafDiffSum = np.sum(posMax - np.abs(np.diff(pos)))
        lsvSegment = lsvSegment * leafDiffSum / ((len(pos) - 1) * posMax)
    return lsvSegment


class ModulationComplexity(Metrics):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.calcLSV = _calcLSV
        print("Beginning Modulation Complexity Score calculation....")

    def __str__(self):
        return "str function to be coded later"

    def calcAAV(self, left, right, beamName, y1, y2, indices):
        # McNiven et al 2010: the leaf gaps of the open leaf pairs within the
        # Y jaws, over the sum of each leaf pair's widest opening in the beam
        assert len(left) == len(right)
        counted = openInField(indices, left, right, y1, y2)
        leafSepSum = np.sum(np.abs(np.asarray(right) - np.asarray(left))[counted])
        m = self.maxSepSum.get(beamName)
        if m == 0:  # no leaf pair opens in this beam
            return 1

        aavSegment = leafSepSum / m
        return aavSegment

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
            if beamType == "DYNAMIC":
                mcs = self.calcMCSv(b)
            mcsBeam[b] = mcs
            beamTypes[b] = beamType
        print("Done.")
        return (mcsBeam, beamTypes)


#            print(f"MCS for beam {b}: ",round(mcsBeam,3))


def _calcApertureArea(indices, A, B, y1, y2):
    AASeg = 0
    for i in range(0, 60):
        if indices[i] > float(y1) or indices[i] < float(y2):
            continue
        if abs(A[i] - B[i]) < 1:
            continue
        AA_leafPair = abs(A[i] - B[i]) * MLCdata.TrueBeamThick[i]
        AA_leafPair = AA_leafPair / 100  # converting to cm
        AASeg = AASeg + AA_leafPair
    return AASeg


def _calcAperturePerim(indices, A, B, y1, y2):
    # The aperture is the union of the rectangles of the open leaf pairs
    # within the Y jaws, each a leaf thickness high and its leaf gap wide. Its
    # perimeter is the sum of their perimeters, less twice the length of each
    # edge that two adjacent open leaf pairs share.
    counted = openInField(indices, A, B, y1, y2)
    thick = np.asarray(MLCdata.TrueBeamThick, dtype=float)[counted]
    lower = np.minimum(A, B)
    upper = np.maximum(A, B)
    rectangles = np.sum(2 * (thick + (upper - lower)[counted]))

    adjacent = counted[:-1] & counted[1:]
    overlap = np.minimum(upper[:-1], upper[1:]) - np.maximum(lower[:-1], lower[1:])
    shared = np.sum(np.clip(overlap, 0, None)[adjacent])

    APSeg = float(rectangles - 2 * shared) / 10  # divide by 10 to convert to cm
    return APSeg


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

            # The union of the apertures, from each leaf pair's widest opening
            indices = self.mlcData.get(b)[0][:, 0]
            unionArea = self.calcApertureArea(indices, aMax, bMax, 200, -200)
            controlPoints = len(self.mlcData.get(b))
            # each interval between control points, with its first aperture
            for c in range(0, controlPoints - 1):
                indices = self.mlcData.get(b)[c][:, 0]
                A = self.mlcData.get(b)[c][:, 1]
                B = self.mlcData.get(b)[c][:, 2]
                y1 = self.jawData.get(b)[c][3, 1]
                y2 = self.jawData.get(b)[c][2, 1]
                w = self.segWeightData.get(b)[c]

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
