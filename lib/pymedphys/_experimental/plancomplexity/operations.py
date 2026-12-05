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


def _listedDevices(controlPoint, beamIndex, cpIndex):
    # The jaw and MLC positions that one control point lists, by device
    listed = {}
    for item in controlPoint.get("BeamLimitingDevicePositionSequence", []):
        device = DEVICES.get(item.RTBeamLimitingDeviceType)
        if device is None:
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
        cps = b.ControlPointSequence
        cp = len(cps)
        # The cumulative weights run from 0 to the Final Cumulative Meterset
        # Weight, which may be 1, 100 or the beam meterset (DICOM PS3.3
        # C.8.8.14.1), so the weights are divided by it.
        finalWeight = float(b.FinalCumulativeMetersetWeight)

        leafPositions = {}  # empty dictionary to place leaf positions into
        jawPositions = {}
        segWeight = {}
        # Each leaf pair's widest opening in the beam, over the control points
        # at which it is counted in the aperture
        maxA = np.full(60, np.inf)
        maxB = np.full(60, -np.inf)
        maxJaws = np.zeros(4)
        maxPos = []
        # After the first control point, only the devices that move are
        # listed (DICOM PS3.3 C.8.8.14), so the others keep their positions.
        devices = {}
        for i in range(0, cp):  # looping through control points
            devices.update(_listedDevices(cps[i], beamIndex, i))
            missing = [d for d in ("X jaw", "Y jaw", "MLCX") if d not in devices]
            if missing:
                raise ValueError(
                    f"Beam {beamIndex + 1} of the Beam Sequence does not give "
                    f"the {missing[0]} positions at its first control point."
                )
            xJaws_ = devices["X jaw"]
            yJaws_ = devices["Y jaw"]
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

            counted = openInField(leafIndices, leafPosA, leafPosB, yJaws[1], yJaws[0])
            maxA[counted] = np.minimum(maxA, leafPosA)[counted]
            maxB[counted] = np.maximum(maxB, leafPosB)[counted]

            for l in range(0, 4):
                if abs(positions[l]) > abs(maxJaws[l]):
                    maxJaws[l] = float(positions[l])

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
