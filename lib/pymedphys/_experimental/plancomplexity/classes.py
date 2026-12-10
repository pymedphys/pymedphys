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
    The aperture is the opening of the leaf strips within the rectangular jaw
    field (Du et al): each leaf strip is clipped to the X and Y jaws, and a
    strip counts when its leaves are at least 1 mm apart (a convention of this
    module). Each interval that adds meterset takes the aperture at its first
    control point; an interval that adds none is skipped.
*******************************************************************************
"""

from math import inf, pi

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


def _apertureStrips(indices, A, B, y1, y2, x1=-inf, x2=inf):
    # The leaf strips of the aperture, clipped to the rectangular jaw field:
    # Y between y2 (lower) and y1 (upper), X between x1 and x2. A strip counts
    # when the leaves are at least 1 mm apart (a convention of this module)
    # and the clipped strip has an area. Returns, for each of the leaf pairs,
    # whether it counts and the clipped X and Y limits (mm).
    centres = np.asarray(indices, dtype=float)
    thick = np.asarray(MLCdata.TrueBeamThick, dtype=float)
    A = np.asarray(A, dtype=float)
    B = np.asarray(B, dtype=float)

    yLower = np.maximum(centres - thick / 2, float(y2))
    yUpper = np.minimum(centres + thick / 2, float(y1))
    xLower = np.maximum(np.minimum(A, B), float(x1))
    xUpper = np.minimum(np.maximum(A, B), float(x2))
    counted = (np.abs(B - A) >= 1) & (yUpper > yLower) & (xUpper > xLower)
    return counted, xLower, xUpper, yLower, yUpper


def _calcApertureArea(indices, A, B, y1, y2, x1=-inf, x2=inf):
    counted, xLower, xUpper, yLower, yUpper = _apertureStrips(
        indices, A, B, y1, y2, x1, x2
    )
    area = (xUpper - xLower) * (yUpper - yLower)
    return float(np.sum(area[counted])) / 100  # converting to cm2


def _calcAperturePerim(indices, A, B, y1, y2, x1=-inf, x2=inf):
    # The aperture is the union of the rectangles of the open leaf strips
    # within the jaw field, each a clipped leaf thickness high and its clipped
    # leaf gap wide. Its perimeter is the sum of their perimeters, less twice
    # the length of each edge that two adjacent open strips share.
    counted, xLower, xUpper, yLower, yUpper = _apertureStrips(
        indices, A, B, y1, y2, x1, x2
    )
    rectangles = np.sum((2 * ((xUpper - xLower) + (yUpper - yLower)))[counted])

    adjacent = counted[:-1] & counted[1:]
    overlap = np.minimum(xUpper[:-1], xUpper[1:]) - np.maximum(xLower[:-1], xLower[1:])
    shared = np.sum(np.clip(overlap, 0, None)[adjacent])

    APSeg = float(rectangles - 2 * shared) / 10  # divide by 10 to convert to cm
    return APSeg


def _calcUnionArea(apertures):
    # The area (cm2) of the union of apertures, each given as the output of
    # _apertureStrips. Du et al Eq. (4): the area of the spatial union of the
    # apertures, which is not the area between the furthest leaf positions
    # when a leaf pair opens in separate places. Strips of one leaf pair can
    # differ in height (moving Y jaws), so each leaf pair is cut into slabs
    # at its strips' Y limits, and the X intervals of each slab are merged.
    total = 0.0
    for pair in range(60):
        strips = [
            (xLower[pair], xUpper[pair], yLower[pair], yUpper[pair])
            for counted, xLower, xUpper, yLower, yUpper in apertures
            if counted[pair]
        ]
        if not strips:
            continue
        cuts = sorted({s[2] for s in strips} | {s[3] for s in strips})
        for bottom, top in zip(cuts[:-1], cuts[1:]):
            spans = sorted(
                (s[0], s[1]) for s in strips if s[2] <= bottom and s[3] >= top
            )
            length = 0.0
            reach = -np.inf
            for left, right in spans:
                left = max(left, reach)
                if right > left:
                    length += right - left
                reach = max(reach, right)
            total += length * (top - bottom)
    return total / 100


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

    def calcApertureIrregularity(self, indices, A, B, y1, y2, x1=-inf, x2=inf):
        AASeg = self.calcApertureArea(indices, A, B, y1, y2, x1, x2)
        APSeg = self.calcAperturePerim(indices, A, B, y1, y2, x1, x2)
        AISeg = (APSeg * APSeg) / (4 * pi * AASeg)
        return AASeg, APSeg, AISeg

    def calcBeamComplexity(self):
        beamArea = {}
        beamIrregularity = {}
        beamModulation = {}
        for b in self.beamNames:
            AABeam = 0
            AIBeam = 0
            apertures = []

            # Each interval between control points that adds meterset, with
            # its first aperture. An interval that adds none is a
            # repositioning with the beam off, and has no aperture to score.
            controlPoints = len(self.mlcData.get(b))
            for c in range(0, controlPoints - 1):
                w = self.segWeightData.get(b)[c]
                if w <= 0:
                    continue
                indices = self.mlcData.get(b)[c][:, 0]
                A = self.mlcData.get(b)[c][:, 1]
                B = self.mlcData.get(b)[c][:, 2]
                x1 = float(self.jawData.get(b)[c][0, 1])
                x2 = float(self.jawData.get(b)[c][1, 1])
                y1 = float(self.jawData.get(b)[c][3, 1])
                y2 = float(self.jawData.get(b)[c][2, 1])

                AASeg, _, AISeg = self.calcApertureIrregularity(
                    indices, A, B, y1, y2, x1, x2
                )
                AABeam = AABeam + (AASeg * w)
                AIBeam = AIBeam + (AISeg * w)
                apertures.append(_apertureStrips(indices, A, B, y1, y2, x1, x2))

            if not apertures:
                raise ValueError(f"Beam {b} delivers no meterset.")

            # Du et al Eq. (4): the union of the apertures that the beam
            # delivers, which is not the reference of the MCS
            beamMod = 1 - (AABeam / _calcUnionArea(apertures))

            beamArea[b] = AABeam
            beamIrregularity[b] = AIBeam
            beamModulation[b] = beamMod

        print("Done.")
        return (beamArea, beamIrregularity, beamModulation)
