# ruff: noqa: E741

"""
Created on Fri Mar 13 14:29:35 2020

@author: D. Buckle
*******************************************************************************
Some operations to load and prepare plan data for calculation of plan metrics

openPlan - Opens a DICOM plan file and returns the whole data as 'ds'

getBeamType - extract the beam types from the plan as some metrics are calculated
    differently depending on whether they are VMAT.

getDeomgraphics - Extract the demographics information using the dicompyler-core
    dicomparser module

getmlcdata - Reads in the DICOM data from openPlan and extracts the MLC and
    jaws data per beam and per control point into individual dictionaries for
    easier visualisation and to make them easier to work with.
    Returns a tuple containing the MLC data and the jaw data stored in
    dictionaries. Each beam itself is a dictionary of numpy arrays for each CP

    The devices a beam declares in its Beam Limiting Device Sequence must give
    their positions at the first control point (DICOM PS3.3 C.8.8.14). A
    device that moves anywhere in the beam is listed at every control point;
    a device that never moves may be listed at the first control point only,
    and the later control points then keep its positions. The MLC must be an MLCX whose declared Leaf Position Boundaries
    (300A,00BE) are those of the 60 leaf pairs of the Millennium 120 MLC
    (data.py). A jaw pair that the beam does not declare does not limit the
    field. A control point that adds no meterset is only a repositioning, and
    its positions do not enter the reference opening of each leaf pair, which
    comes from the control points that bound the intervals that do add
    meterset.

*******************************************************************************

"""

from pymedphys._imports import numpy as np
from pymedphys._imports import pydicom

from . import data as MLCdata

# from dicompylercore import dicomparser

# The RT Beam Limiting Device Types read for the jaws and the MLC
DEVICES = {
    "ASYMX": "X jaw",
    "X": "X jaw",
    "ASYMY": "Y jaw",
    "Y": "Y jaw",
    "MLCX": "MLCX",
}


def openPlan(plan):
    ds = pydicom.dcmread(plan)
    return ds


def getBeamType(ds, b):
    beamType = ds.BeamSequence[b].BeamType
    return beamType


# def getDemographics(file):
#    demographics = dicomparser.DicomParser.GetDemographics(file)
#    print(demographics)


def openInField(indices, A, B, y1, y2):
    """The leaf pairs counted in the aperture, as a boolean array.

    A pair counts when its centre (indices, mm) lies between the lower and
    upper Y jaws (y2 and y1) and its leaves (A and B) are at least 1 mm apart.
    """
    indices = np.asarray(indices, dtype=float)
    gaps = np.abs(np.asarray(B, dtype=float) - np.asarray(A, dtype=float))
    inField = (indices <= float(y1)) & (indices >= float(y2))
    return inField & (gaps >= 1)


# How far a declared leaf boundary may differ from the Millennium 120 layout
# (mm); exports round their boundaries to a fraction of a millimetre.
BOUNDARY_TOLERANCE = 0.05


def _millenniumBoundaries():
    # The 61 boundaries of the 60 leaf pairs that data.py gives by centre
    centres = np.asarray(MLCdata.TrueBeam, dtype=float)
    widths = np.asarray(MLCdata.TrueBeamThick, dtype=float)
    return np.append(centres - widths / 2, centres[-1] + widths[-1] / 2)


def _declaredDevices(beam, beamIndex):
    # The devices that the beam declares, after checking that its MLC has the
    # leaf layout that this module knows
    declared = set()
    mlc = None
    for item in beam.get("BeamLimitingDeviceSequence", []):
        device = DEVICES.get(item.RTBeamLimitingDeviceType)
        if device is None:
            continue
        declared.add(device)
        if device == "MLCX":
            mlc = item
    if mlc is None:
        raise ValueError(
            f"Beam {beamIndex + 1} of the Beam Sequence does not declare an "
            "MLCX in its Beam Limiting Device Sequence, so its leaf layout is "
            "unknown."
        )
    boundaries = mlc.get("LeafPositionBoundaries")
    expected = _millenniumBoundaries()
    if (
        boundaries is None
        or len(boundaries) != len(expected)
        or np.max(np.abs(np.asarray(boundaries, dtype=float) - expected))
        > BOUNDARY_TOLERANCE
    ):
        raise ValueError(
            f"The MLC of beam {beamIndex + 1} of the Beam Sequence does not "
            "declare the leaf boundaries of the 120-leaf Millennium MLC, whose "
            "leaf widths are the only ones that this module knows."
        )
    return declared


def _listedDevices(controlPoint, beamIndex, cpIndex, declared):
    # The jaw and MLC positions that one control point lists, by device
    listed = {}
    for item in controlPoint.get("BeamLimitingDevicePositionSequence", []):
        device = DEVICES.get(item.RTBeamLimitingDeviceType)
        if device is None or device not in declared:
            continue
        if device in listed:
            raise ValueError(
                f"Beam {beamIndex + 1} of the Beam Sequence gives the {device} "
                f"positions more than once at control point index {cpIndex}."
            )
        listed[device] = item.LeafJawPositions
    return listed


def getMLCdata(ds):
    leafIndices = MLCdata.TrueBeam  # import leaf index values from MLC data file
    beamSequence = ds.BeamSequence
    beamNames = []  # getting the beam names
    mlcData = {}
    jawData = {}
    segWeightData = {}
    maxPositions = {}
    maxJawPos = {}
    maxSep = {}
    maxSepSum = {}
    for beamIndex, b in enumerate(beamSequence):  # looping through the beams
        name = b.BeamName
        beamNames.append(name)
        declared = _declaredDevices(b, beamIndex)
        cps = b.ControlPointSequence
        cp = len(cps)
        # The cumulative weights run from 0 to the Final Cumulative Meterset
        # Weight, which may be 1, 100 or the beam meterset (DICOM PS3.3
        # C.8.8.14.1), so the weights are divided by it.
        finalWeight = float(b.FinalCumulativeMetersetWeight)

        leafPositions = {}  # empty dictionary to place leaf positions into
        jawPositions = {}
        segWeight = {}
        maxJaws = np.zeros(4)
        # A device that moves anywhere in the beam is listed at every control
        # point, and one that never moves may be listed at the first only
        # (DICOM PS3.3 C.8.8.14), so an unlisted device keeps its positions.
        devices = {}
        for i in range(0, cp):  # looping through control points
            devices.update(_listedDevices(cps[i], beamIndex, i, declared))
            missing = [d for d in ("X jaw", "Y jaw", "MLCX") if d in declared]
            missing = [d for d in missing if d not in devices]
            if missing:
                raise ValueError(
                    f"Beam {beamIndex + 1} of the Beam Sequence does not give "
                    f"the {missing[0]} positions at its first control point."
                )
            # A jaw pair that the beam does not declare does not limit the field
            xJaws_ = devices.get("X jaw", (-np.inf, np.inf))
            yJaws_ = devices.get("Y jaw", (-np.inf, np.inf))
            mlcPos = devices["MLCX"]
            if len(mlcPos) != 120:
                raise ValueError(
                    f"The MLC of beam {beamIndex + 1} of the Beam Sequence does "
                    "not have 60 leaf pairs; this module knows the leaf widths "
                    "of the 120-leaf Millennium MLC only."
                )
            leafPosA = list(map(float, mlcPos[0:60]))
            leafPosB = list(map(float, mlcPos[60:120]))
            leafPositions[i] = np.column_stack((leafIndices, leafPosA, leafPosB))
            xJaws = list(map(float, xJaws_))
            yJaws = list(map(float, yJaws_))
            positions = list((xJaws[0], xJaws[1], yJaws[0], yJaws[1]))
            indices = list(("x1", "x2", "y1", "y2"))
            jawPositions[i] = np.column_stack((indices, positions))

            if i < cp - 1:  # the interval to the next control point
                segWeight[i] = (
                    float(cps[i + 1].CumulativeMetersetWeight)
                    - float(cps[i].CumulativeMetersetWeight)
                ) / finalWeight

            for l in range(0, 4):
                if abs(positions[l]) > abs(maxJaws[l]):
                    maxJaws[l] = float(positions[l])

        # Each leaf pair's widest opening in the beam, over the control points
        # at which it is counted in the aperture. Only the control points that
        # bound an interval that adds meterset count: a configuration that is
        # only a repositioning with the beam off is not part of the delivery.
        irradiating = np.zeros(cp, dtype=bool)
        for i in range(0, cp - 1):
            if segWeight[i] > 0:
                irradiating[i] = irradiating[i + 1] = True
        maxA = np.full(60, np.inf)
        maxB = np.full(60, -np.inf)
        for i in np.flatnonzero(irradiating):
            leafPosA = leafPositions[i][:, 1]
            leafPosB = leafPositions[i][:, 2]
            yJaws = (float(jawPositions[i][2, 1]), float(jawPositions[i][3, 1]))
            counted = openInField(leafIndices, leafPosA, leafPosB, yJaws[1], yJaws[0])
            maxA[counted] = np.minimum(maxA, leafPosA)[counted]
            maxB[counted] = np.maximum(maxB, leafPosB)[counted]

        # Leaf pairs that are never counted stay closed at 0
        never = np.isinf(maxA)
        maxA[never] = 0
        maxB[never] = 0

        string = str(f"{name}")
        maxPos = np.column_stack((maxA, maxB))
        mlcData[string] = leafPositions
        jawData[string] = jawPositions
        segWeightData[string] = segWeight
        maxPositions[string] = maxPos
        maxJawPos[string] = maxJaws

        _ = list(abs(np.array(maxA) - np.array(maxB)))
        maxSepSum[string] = np.nansum(_)
        maxSep[string] = _

    return (mlcData, jawData, segWeightData, maxSep, maxSepSum, maxPositions, maxJawPos)
