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

from pymedphys._dicom.delivery.utilities import (
    check_device_motion,
    meterset_from_weights,
)

from . import data as MLCdata

# from dicompylercore import dicomparser


def openPlan(plan):
    ds = pydicom.dcmread(plan)
    return ds


def getBeamType(ds, b):
    beamType = ds.BeamSequence[b].get("BeamType")
    return beamType


# def getDemographics(file):
#    demographics = dicomparser.DicomParser.GetDemographics(file)
#    print(demographics)


def _device_positions(beam):
    """Read a 60-pair MLCX, Y jaws, and optional X jaws by device type."""
    devices = beam.get("BeamLimitingDeviceSequence", [])
    types = {device.get("RTBeamLimitingDeviceType") for device in devices}
    x = types & {"X", "ASYMX"}
    y = types & {"Y", "ASYMY"}
    if (
        len(devices) != len(types)
        or len(y) != 1
        or len(x) > 1
        or types != {"MLCX"} | x | y
        or any(
            device.get("NumberOfLeafJawPairs")
            != (60 if device.RTBeamLimitingDeviceType == "MLCX" else 1)
            for device in devices
        )
    ):
        raise ValueError("Unsupported beam limiting devices for plan complexity.")

    # A 60-pair HD120 has a different pitch from the Millennium model
    # assumed by the area, perimeter, and modulation calculations.
    (leaves,) = [d for d in devices if d.RTBeamLimitingDeviceType == "MLCX"]
    expected = np.cumsum([0, *MLCdata.TrueBeamThick]) - 200
    if not np.array_equal(leaves.get("LeafPositionBoundaries"), expected):
        raise ValueError("Plan complexity requires Millennium 120 leaf boundaries.")

    # PS3.3 Table C.8-50. Only moving devices appear after the first
    # point. Each device keeps its own position until it is updated.
    x_type = x.pop() if x else None
    y_type = y.pop()
    positions = {}
    points = beam.get("ControlPointSequence", [])
    if len(points) < 2 or len(points) != beam.get("NumberOfControlPoints"):
        raise ValueError("Incomplete control point sequence for plan complexity.")
    for index, point in enumerate(points):
        if point.get("ControlPointIndex") != index:
            raise ValueError("Unexpected control point index for plan complexity.")
        updated = set()
        items = point.get("BeamLimitingDevicePositionSequence", [])
        for item in items:
            kind = item.get("RTBeamLimitingDeviceType")
            values = np.asarray(item.get("LeafJawPositions"), dtype=float)
            count = 120 if kind == "MLCX" else 2
            if (
                kind not in types
                or kind in updated
                or values.shape != (count,)
                or not np.all(np.isfinite(values))
            ):
                raise ValueError("Invalid beam limiting device positions.")
            updated.add(kind)
            positions[kind] = values
        if positions.keys() != types:
            raise ValueError("Missing initial beam limiting device positions.")

        # Keep the four-column jaw convention. Absent X jaws have no
        # measured positions. Check the banks before clipping to the jaws.
        x_jaws = positions.get(x_type, (np.nan, np.nan))
        leaves = positions["MLCX"]
        if (
            np.any(leaves[:60] > leaves[60:])
            or positions[y_type][0] > positions[y_type][1]
        ):
            raise ValueError("Crossed positions are unsupported for plan complexity.")
        if x_type is not None:
            if x_jaws[0] > x_jaws[1]:
                raise ValueError("Invalid X jaw positions.")
            leaves = np.clip(leaves, *x_jaws)
        yield leaves, x_jaws, positions[y_type]


def getMLCdata(ds):
    leafIndices = MLCdata.TrueBeam  # import leaf index values from MLC data file
    beamSequence = ds.BeamSequence
    mlcData = {}
    jawData = {}
    segWeightData = {}
    maxPositions = {}
    maxJawPos = {}
    maxSep = {}
    maxSepSum = {}
    for b in beamSequence:  # looping through the beams
        name = str(b.BeamName)
        if name in mlcData:
            raise ValueError("Plan complexity requires distinct beam names.")
        device_positions = list(_device_positions(b))
        weights = np.diff(meterset_from_weights(b, 1.0))
        check_device_motion(b)

        leafPositions = {}  # empty dictionary to place leaf positions into
        jawPositions = {}
        maxA = np.full(60, np.inf)
        maxB = np.full(60, -np.inf)
        maxJaws = np.zeros(4)
        maxJaws[:2] = device_positions[0][1]
        # N positions bound N-1 intervals. The dynamic modulation score
        # needs the last position as well as all the segment starts.
        segWeight = dict(enumerate(weights.tolist()))
        for i, (mlcPos, xJaws_, yJaws_) in enumerate(device_positions):
            leafPosA = list(map(float, mlcPos[0:60]))
            leafPosB = list(map(float, mlcPos[60:120]))
            leafPositions[i] = np.column_stack((leafIndices, leafPosA, leafPosB))
            xJaws = list(map(float, xJaws_))
            yJaws = list(map(float, yJaws_))
            positions = list((xJaws[0], xJaws[1], yJaws[0], yJaws[1]))
            indices = list(("x1", "x2", "y1", "y2"))
            jawPositions[i] = np.column_stack((indices, positions))

            for l in range(0, 60):
                if leafIndices[l] < yJaws[0] or leafIndices[l] > yJaws[1]:
                    continue
                if leafPosA[l] < maxA[l]:
                    maxA[l] = float(leafPosA[l])
                if leafPosB[l] > maxB[l]:
                    maxB[l] = float(leafPosB[l])

            for l in range(0, 4):
                if abs(positions[l]) > abs(maxJaws[l]):
                    maxJaws[l] = float(positions[l])

        hidden = ~np.isfinite(maxA)
        maxA[hidden] = maxB[hidden] = 0
        maxPos = np.column_stack((maxA, maxB))
        mlcData[name] = leafPositions
        jawData[name] = jawPositions
        segWeightData[name] = segWeight
        maxPositions[name] = maxPos
        maxJawPos[name] = maxJaws

        _ = list(abs(np.array(maxA) - np.array(maxB)))
        maxSepSum[name] = np.nansum(_)
        maxSep[name] = _

    return (mlcData, jawData, segWeightData, maxSep, maxSepSum, maxPositions, maxJawPos)
