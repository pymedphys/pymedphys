"""
Created on Sun Jun  7 13:53:34 2020

@author: D Buckle

File containign the information about each metric which can be printed.

This gives detail on where these have been described in the literature as well
as some detail on how they are calculated

"""

mcsInfo = """
Modulation Complexity Score (MCS):
For further information refer to the references provided.

Description:
    Metric which describes the movement of leaves relative to one another in each
    leaf bank and each control point in an IMRT/VMAT plan. This was originally
    described by McNiven at al and the original definition was applicable to
    step and shoot IMRT fields where leaves do not move during a control point.
    The definition was then extended by Masi et al to take account of the more
    common situation of each 'segment' having a starting and ending control point.
    MCS values range from 0 to 1 with 1 being an open field and 0 being infinitely
    modulated.

Definition:
    MCS is equal to the product of two further quantities: Apperture Area Variation
    (AAV) and Leaf Sequence Variation (LSV).

    AAV = (sum of the leaf gaps of the open leaf pairs in the control point) /
    (sum over the same leaf pairs of the beam span of each leaf pair)
    where the beam span of a leaf pair is the distance from its furthest
    bank A position to its furthest bank B position over the control points
    that bound an interval that adds meterset. The span is a reference for
    the MCS, not the area that the beam covers: it also fills the gap between
    separate openings of a leaf pair.

    LSV = Sum over n = 1 to N - 1 of (PosMax - |Posn - Posn+1|) / ((N - 1) x PosMax)
    where:
        N = number of open leaf pairs in the cp
        PosMax = maximum distance between positions for a leaf bank
        i.e. PosMax = max(Pos) - min(Pos) over those leaf pairs
        Posn = position of the leaf of open leaf pair n
    LSV is calculated for each bank separately
    i.e. LSVsegment  = LSVsegment_RightBank x LSVsegment_LeftBank

    Only the open leaf pairs within the Y jaws count: those whose centre lies
    between the Y jaws and whose leaves are at least 1 mm apart.

    These are calculated for each control point and summed over all control points.

    MCS = Sum over all segments[LSVsegment x AAVsegment x MU weighting for segment]
    where the MU weighting is the segment's fraction of the beam's MU. For an
    arc, each interval between control points is one segment: its LSV is the
    mean of the LSV at its two control points and its AAV the mean of the AAV
    at its two control points, and the segment value is the product of those
    two means, weighted by the interval's fraction of the beam's MU. An
    interval that adds no meterset has weight 0.

References:
    1. McNiven L et al - A new metric for assessing IMRT modulation complexity
    and plan deliverability Med Phys 37(2) Feb 2010

    2. Masi L et al - Impact of plan parameters on the dosimetric accuracy of
    volumetric modulated arc therapy Med Phys 40(7) July 2013

    """

bcInfo = """
Description:
    Metric which describes the beam complexity in terms of the apperture areas
    and the apperture shapes.

Definition:
    There are several metrics which make up this group which can be calculated
    seperately and considered individually or together

    The aperture is the opening of the leaf strips within the rectangular jaw
    field: each leaf strip is clipped to the X and Y jaws, so a Y jaw that
    crosses a strip counts the part inside the jaws. A strip counts when its
    leaves are at least 1 mm apart before clipping; this threshold is a
    convention of this module, not of Du et al.

    Aperture area (AA) is the area of the aperture and aperture perimeter (AP)
    the perimeter of the union of its strips. Aperture irregularity is
    AI = AP^2 / (4 pi AA).

    Beam area (BA) and beam irregularity (BI) are the sums over the intervals
    between control points of the aperture area and the aperture irregularity
    at the interval's first control point, weighted by the interval's fraction
    of the beam's MU. An interval that adds no meterset is skipped, so a
    configuration used only to reposition the leaves with the beam off does not
    count. For an arc the aperture between control points is not sampled: the
    first control point of each interval stands for it.

    Beam modulation is BM = 1 - BA / (area of the union of those apertures),
    where the union is the spatial union of the apertures that were scored
    (Du et al Eq. 4). Where a leaf pair opens in separate places in different
    segments, this union is smaller than the span between the furthest leaf
    positions that the MCS uses as its reference.

References:
    1. Du W et al - Quantification of beam complexity in intensity-modulated
    radiation therapy treatment plans Med Phys 41(2) Feb 2014
   """
