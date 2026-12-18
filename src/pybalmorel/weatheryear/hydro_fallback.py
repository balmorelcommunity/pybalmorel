"""
Hydro Inflow Fallback Profiles

CorRES has no inflow profile for some areas with hydro in Balmorel (the
Balkans, CZ, SK, HU and others). Such an area borrows the profile of the
nearest region that has one. Distance is the great-circle distance between
region centres in pybalmorel's geofiles/coordinates_RRR.csv. Balmorel scales
each area's profile to that area's own full-load hours, so only the shape is
borrowed.

A reservoir area with a profile but no inflow in some weeks borrows those
weeks from the nearest other area with a profile. The borrowed values are
scaled to the area's own level in the weeks it has.

This replaces base's catch-alls, which gave every such area SE4A's reservoir
profile and NO2_A1's run-of-river profile. See CONTEXT.md, Hydro Inflow
Fallback.

The borrowing is written as GAMS lines that select the areas of each region
through RRRAAA at run time, so only the profile's own areas need a region
here. A line applies only where the area has hydro of that kind (its
full-load hours, as base's catch-alls did).

Created on 03.12.2026
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""
#%% ------------------------------- ###
###        0. Script Settings       ###
### ------------------------------- ###

import re
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

#%% ------------------------------- ###
###          1. Constants           ###
### ------------------------------- ###

COORDINATES_RRR = Path(__file__).parents[1] / "geofiles" / "coordinates_RRR.csv"
EARTH_RADIUS_KM = 6371.0

# Per profile file: the parameter, its time domain, and when an area has hydro of that kind
PROFILE_FILES = {
    "WTRRSVAR_S.inc": ("WTRRSVAR_S", "SSS", "(WTRRSFLH(AAA) GE 1)"),
    "WTRRRVAR_T.inc": ("WTRRRVAR_T", "SSS,TTT", "WTRRRFLH(AAA)"),
}

# Only reservoir profiles get single weeks filled
WEEK_FILL_FILES = {"WTRRSVAR_S.inc"}

_AREA_REGION = re.compile(r"^\s*([^\s*;/]\S*)\s+\.\s+(\S+)", re.MULTILINE)

#%% ------------------------------- ###
###          2. Functions           ###
### ------------------------------- ###


def read_area_regions(rrraaa: str) -> dict[str, str]:
    """Area -> region from the 'region . area' rows of an RRRAAA.inc's text."""
    return {area: region for region, area in _AREA_REGION.findall(rrraaa)}


def region_coordinates(path: str | Path = COORDINATES_RRR) -> pd.DataFrame:
    """Latitude and longitude (Lat, Lon) of each region's centre, indexed by region."""
    coordinates = pd.read_csv(path)
    return coordinates.query("Type == 'region'").drop_duplicates("RRR").set_index("RRR")[["Lat", "Lon"]]


def distances(origin: str, regions: list[str], coordinates: pd.DataFrame) -> pd.Series:
    """Great-circle distance (km) from `origin`'s centre to each of `regions`' centres."""
    lat1, lon1 = np.radians(coordinates.loc[origin, ["Lat", "Lon"]].to_numpy(float))
    other = np.radians(coordinates.loc[regions, ["Lat", "Lon"]].to_numpy(float))
    lat2, lon2 = other[:, 0], other[:, 1]
    h = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return pd.Series(2 * EARTH_RADIUS_KM * np.arcsin(np.sqrt(h)), index=regions)


def read_profile(text: str, param: str) -> pd.DataFrame:
    """The values `text` assigns to `param` element by element: one row per
    assignment, with the labels in columns Area, Season (and Time) and Value.
    Assignments over sets, like a fallback line, are skipped."""
    records = []
    for keys, value in re.findall(rf"^\s*{param}\(([^)]*)\)\s*=\s*([^;]+);", text, flags=re.MULTILINE):
        labels = [label.strip() for label in keys.split(",")]
        if not all(len(label) > 1 and label[0] == label[-1] == "'" for label in labels):
            continue
        try:
            records.append([label.strip("'") for label in labels] + [float(value)])
        except ValueError:
            continue
    columns = ["Area", "Season", "Time"][: len(records[0]) - 1] if records else ["Area", "Season"]
    return pd.DataFrame(records, columns=columns + ["Value"])


def _nearest(origin: str, candidates: dict[str, str], coordinates: pd.DataFrame) -> tuple[str, str, float]:
    """The candidate area nearest to region `origin`: (area, its region, km).
    A tie goes to the alphabetically first region, then area."""
    gap = distances(origin, sorted(set(candidates.values())), coordinates)
    region = gap.idxmin()
    return min(area for area, r in candidates.items() if r == region), region, float(gap.min())


def _week_fill_lines(profile: pd.DataFrame, param: str, sources: dict[str, str],
                     coordinates: pd.DataFrame) -> list[str]:
    """Lines giving each source area's weeks without inflow the nearest other
    source area's values, scaled by the ratio of the two areas' sums over the
    area's other weeks. A week stays empty where the neighbour's is too."""
    wide = profile.pivot_table(index="Season", columns="Area", values="Value", aggfunc="sum")
    wide = wide.reindex(columns=sorted(sources)).fillna(0.0)
    lines = []
    for area in wide.columns:
        empty = wide.index[wide[area] <= 0]
        others = {a: r for a, r in sources.items() if a != area}
        if not len(empty) or not others:
            continue
        neighbour, region, km = _nearest(sources[area], others, coordinates)
        kept = wide.index.difference(empty)
        reference = wide.loc[kept, neighbour].sum()
        if reference <= 0:
            continue
        scale = wide.loc[kept, area].sum() / reference
        fill = wide.loc[empty, neighbour] * scale
        lines.append(f"* {area}: {len(empty)} weeks without inflow take {neighbour}'s ({region}, {km:.0f} km), "
                     f"x {scale:.4g}, its level relative to {area}'s in the other weeks")
        lines += [f"{param}('{area}','{season}') = {value:.10g};" for season, value in fill.items() if value > 0]
    return lines


def profile_fallback(text: str, filename: str, area_regions: dict[str, str],
                     coordinates: pd.DataFrame | None = None) -> str:
    """The Hydro Inflow Fallback lines to append to a weather year's hydro profile file.

    Args:
        text (str): The profile file's text, as it will be written.
        filename (str): Its name, a key of PROFILE_FILES.
        area_regions (dict[str, str]): Area -> region of the model (its RRRAAA).
        coordinates (pd.DataFrame | None, optional): Region centres as from
            region_coordinates(). Defaults to pybalmorel's.

    Returns:
        str: GAMS lines: first the filled weeks (reservoirs only), then per
            region one assignment giving its areas without a profile the
            nearest region's profile. Empty if `text` has no profile.
    """
    param, domain, has_hydro = PROFILE_FILES[filename]
    centres = region_coordinates() if coordinates is None else coordinates
    profile = read_profile(text, param)
    totals = profile.groupby("Area").Value.sum()
    sources = {}
    for area in totals.index[totals > 0]:
        region = area_regions.get(area)
        if region is None or region not in centres.index:
            warnings.warn(f"{param}: '{area}' has a profile but no region with coordinates, so no area borrows it")
            continue
        sources[area] = region
    if not sources:
        return ""

    lines = [
        f"* Hydro Inflow Fallback (pybalmorel.weatheryear.hydro_fallback): areas without a {param} profile",
        "* take the nearest region's (great-circle distance between region centres).",
    ]
    if filename in WEEK_FILL_FILES:
        lines += _week_fill_lines(profile, param, sources, centres)

    areas_of: dict[str, set[str]] = {}
    for area, region in area_regions.items():
        areas_of.setdefault(region, set()).add(area)
    for region in sorted(areas_of):
        if region not in centres.index:
            warnings.warn(f"{param}: region '{region}' has no coordinates, so its areas borrow no profile")
            continue
        own = sorted(a for a, r in sources.items() if r == region)
        if areas_of[region] <= set(own):
            continue  # every area of the region has its own profile
        area, nearest_region, km = _nearest(region, sources, centres)
        excluded = "".join(f" AND NOT SAMEAS(AAA,'{a}')" for a in own)
        lines.append(f"* {region} -> {area}" + (" (same region)" if km == 0 else f" ({nearest_region}, {km:.0f} km)"))
        lines.append(f"{param}(AAA,{domain})$(RRRAAA('{region}',AAA){excluded} AND {has_hydro})"
                     f" = {param}('{area}',{domain});")
    return "\n".join(lines) + "\n"
