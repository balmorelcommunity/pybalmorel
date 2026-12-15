"""
Reservoir Hydro

Aligns a Balmorel scenario's reservoir hydro with a weather year (the
`reservoir_hydro` block of the weatheryear config, see ADR 0020):

- Reservoir Steps: every area's reservoir hydro becomes `steps` equal
  GNR_RES_WTR_NOPMP_MC-* steps of its total reservoir capacity, unless the
  area is listed in `keep_capacities`, which keeps its existing steps.
- Hydro Bid Curve: each step's VOM (GOMVCOSTO) is its band of the curve of
  its region's zone (pybalmorel.entsoe.hydro_bid_curve), from the ENTSO-E
  hours of `curve_year`. Zones that fail the quality gate, or have no data,
  take the median curve of the passing zones.
- Reservoir Volume: in regions with a flat Level Band and ENTSO-E Reservoir
  Filling, HYRSMAXVOL_G is set so that the highest level Balmorel can reach
  equals the highest filling over `volume_years`, raised or cut. Regions
  with a seasonal envelope (the Nordics) keep their volume.
- Level Band (only for the regions in `fit_band`, off by default): their
  volume is fitted the same way, and HYRSDATA gets a flat band from the
  lowest filling over `volume_years` to the region's highest HYRSMAXVOL share.

Everything is written as overrides of the scenario's data, never by editing
its tables: <SYMBOL>_RESERVOIR.inc next to GKFX.inc, HYRSMAXVOL_G.inc,
GOMVCOSTO.inc and HYRSDATA.inc, each of which gets one `$if EXIST` include
of its override at the end. A scenario without its own copy of such a file
gets one that includes base's first. Every value written is absolute, so a
rerun on the scenario's own output (its input GDX includes the overrides)
writes the same files: the steps are split inside GAMS from whatever
reservoir capacity the area has, and the volumes and band follow from the
observed filling, not from a factor on the current value.

Everything but write_reservoir_hydro works on DataFrames, so it can be
tested without GAMS.

Created on 15.12.2026, from Balmorel's analysis/hydro_mc_curves.py and
analysis/hydro_reservoir_volumes.py
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""
#%% ------------------------------- ###
###        0. Script Settings       ###
### ------------------------------- ###

import re
from pathlib import Path

import numpy as np
import pandas as pd

from ..backcasting.pricelevel import PRICE_YEAR, deflator
from ..entsoe import bidding_zone_translation, entsoe_subzones
from ..entsoe.hydro_bid_curve import (
    all_zones,
    entsoe_area,
    fetch_bid_curve_data,
    fetch_reservoir_filling,
    hydro_bid_curves,
    reservoir_filling,
)
from .config_models import ReservoirHydroConfig

SINGLE = "GNR_RES_WTR_NOPMP"  # unsplit reservoir hydro
PUMPED = "GNR_RES_WTR_PMP_MC-01"  # reservoir hydro (GHYRS) that doesn't pump, part of step 1
STEP = "GNR_RES_WTR_NOPMP_MC-{:02d}"
MC_STEP = re.compile(r"^GNR_RES_WTR_NOPMP_MC-(\d+)$")
OVERRIDE = "{}_RESERVOIR.inc"
SYMBOLS = ("GKFX", "HYRSMAXVOL_G", "GOMVCOSTO", "HYRSDATA")
GENERATED_BY = "pybalmorel.weatheryear.reservoir_hydro (see pybalmorel ADR 0020) - do not edit, rerun it"


def is_reservoir(technology: str) -> bool:
    """Whether a technology is reservoir hydro: unsplit, PMP_MC-01 or a Reservoir Step."""
    return technology in (SINGLE, PUMPED) or bool(MC_STEP.match(technology))


def step_number(technology: str) -> int:
    """The step of a reservoir technology; PMP_MC-01 and the unsplit one count as step 1."""
    match = MC_STEP.match(technology)
    return int(match.group(1)) if match else 1


#%% ------------------------------- ###
###     1. Balmorel inputs          ###
### ------------------------------- ###


def reservoir_capacity(gkfx: pd.DataFrame) -> pd.DataFrame:
    """The reservoir hydro rows of GKFX (from get_input, ending in (Y, AAA, G, Value)).

    Returns:
        pd.DataFrame: Columns Year (int), Area, Technology, Capacity (MW).
    """
    gkfx = gkfx.iloc[:, -4:].set_axis(["Year", "Area", "Technology", "Capacity"], axis=1)
    gkfx = gkfx[gkfx["Technology"].map(is_reservoir)].copy()
    gkfx["Year"] = gkfx["Year"].astype(int)
    gkfx["Capacity"] = gkfx["Capacity"].astype(float)
    return gkfx.reset_index(drop=True)


def storage_per_mw(hyrsmaxvol_g: pd.DataFrame) -> pd.Series:
    """HYRSMAXVOL_G (MWh per MW, from get_input, ending in (AAA, G, Value)) by (Area, Technology)."""
    df = hyrsmaxvol_g.iloc[:, -3:].set_axis(["Area", "Technology", "Value"], axis=1)
    return df.set_index(["Area", "Technology"])["Value"].astype(float)


def level_bounds(hyrsdata: pd.DataFrame) -> pd.DataFrame:
    """HYRSDATA's HYRSMINVOL and HYRSMAXVOL (from get_input, ending in (AAA, HYRSDATASET, SSS, Value)).

    Returns:
        pd.DataFrame: Index (Area, Bound), one column per season.
    """
    df = hyrsdata.iloc[:, -4:].set_axis(["Area", "Bound", "Season", "Value"], axis=1)
    df = df.assign(Bound=df["Bound"].str.upper())
    df = df[df["Bound"].isin(["HYRSMINVOL", "HYRSMAXVOL"])]
    return df.pivot_table(index=["Area", "Bound"], columns="Season", values="Value", aggfunc="first").sort_index(axis=1)


def area_regions(rrraaa: pd.DataFrame) -> dict[str, str]:
    """Area -> region, from RRRAAA (from get_input, ending in (RRR, AAA))."""
    df = rrraaa.iloc[:, -2:].set_axis(["Region", "Area"], axis=1)
    return dict(zip(df["Area"], df["Region"]))


#%% ------------------------------- ###
###     2. Reservoir Steps          ###
### ------------------------------- ###


def stepped_areas(capacity: pd.DataFrame, keep_capacities: tuple[str, ...] = ()) -> tuple[list[str], list[str]]:
    """The areas whose reservoir hydro is split into equal Reservoir Steps, and
    those that keep their existing steps.

    Args:
        capacity (pd.DataFrame): Output of reservoir_capacity.
        keep_capacities (tuple[str, ...], optional): Areas that keep their
            existing steps; each must have some.

    Returns:
        tuple[list[str], list[str]]: Split areas and kept areas, sorted.
    """
    with_capacity = capacity[capacity["Capacity"] > 0]
    areas = sorted(with_capacity["Area"].unique())
    has_steps = set(with_capacity.loc[with_capacity["Technology"].str.match(MC_STEP), "Area"])
    if unknown := [a for a in keep_capacities if a not in has_steps]:
        raise ValueError(f"keep_capacities: {', '.join(unknown)} has no Reservoir Steps to keep")
    kept = [a for a in areas if a in keep_capacities]
    return [a for a in areas if a not in kept], kept


def step_capacities(capacity: pd.DataFrame, split: list[str], kept: list[str],
                    steps: int, year: int) -> pd.DataFrame:
    """The Reservoir Steps of every stepped area in `year`, as Balmorel will see
    them: split areas have `steps` equal steps of their total; kept areas their
    own steps, with PMP_MC-01 as part of step 1.

    Returns:
        pd.DataFrame: Columns Area, Technology, Step, Capacity (MW).
    """
    in_year = capacity[capacity["Year"] == year]
    if in_year.empty:
        raise ValueError(f"GKFX has no reservoir hydro in {year}")
    total = in_year.groupby("Area")["Capacity"].sum()
    rows = [
        (area, STEP.format(k), k, total.get(area, 0.0) / steps)
        for area in split for k in range(1, steps + 1)
    ]
    own = in_year[in_year["Area"].isin(kept) & (in_year["Technology"] != SINGLE)]
    rows += [(r.Area, r.Technology, step_number(r.Technology), r.Capacity) for r in own.itertuples()]
    return pd.DataFrame(rows, columns=["Area", "Technology", "Step", "Capacity"])


def step_storage(capacity: pd.DataFrame, per_mw: pd.Series, steps_df: pd.DataFrame,
                 split: list[str], year: int) -> pd.Series:
    """Storage per MW (HYRSMAXVOL_G) of every Reservoir Step before the volume fit.

    A split area's steps all get the storage per MW of its unsplit
    GNR_RES_WTR_NOPMP where it has one (as the Nordic areas' steps share
    one value), else the capacity-weighted mean of its reservoir hydro in
    `year`, which keeps its volume. Kept areas keep their own values.

    Returns:
        pd.Series: MWh per MW by (Area, Technology) of the steps in steps_df.
    """
    in_year = capacity[capacity["Year"] == year].set_index(["Area", "Technology"])["Capacity"]
    values = {}
    for area, area_steps in steps_df.groupby("Area"):
        if area in split:
            single = per_mw.get((area, SINGLE), 0.0)
            if single > 0:
                value = single
            else:
                cap = in_year.xs(area, level="Area") if area in in_year.index.get_level_values(0) else pd.Series(dtype=float)
                weights = per_mw.reindex([(area, t) for t in cap.index]).fillna(0.0).values
                value = float((cap.values * weights).sum() / cap.sum()) if cap.sum() > 0 else 0.0
            values.update({(area, t): value for t in area_steps["Technology"]})
        else:
            values.update({(area, t): per_mw.get((area, t), 0.0) for t in area_steps["Technology"]})
    return pd.Series(values, dtype=float).rename_axis(["Area", "Technology"])


#%% ------------------------------- ###
###     3. Volume and Level Band    ###
### ------------------------------- ###


def observed_filling(path: str | Path, years: list[int], code: str) -> pd.Series | None:
    """The weekly Reservoir Filling (MWh) of ENTSO-E area `code` over `years`, None without data."""
    series = [s for year in years if (s := reservoir_filling(path, year, code)) is not None]
    return pd.concat(series).sort_index() if series else None


def fit_volumes(volume: pd.Series, bounds: pd.DataFrame, regions: dict[str, str],
                filling: dict[str, pd.Series | None], fit_band: tuple[str, ...] = ()) -> pd.DataFrame:
    """The volume factor (and Level Band) of every region with reservoir volume.

    Per region: the volume, the highest level Balmorel can reach (max over
    seasons of HYRSMAXVOL x volume), the observed highest and lowest filling,
    and whether its band is seasonal. Factor brings the reachable level to the
    observed maximum, up or down, in regions with a flat band and data; it is
    1 elsewhere. Regions in `fit_band` are fitted whatever their band, and get
    the flat band Floor_share to Top_share of the fitted volume.

    Args:
        volume (pd.Series): Reservoir volume (MWh) per area.
        bounds (pd.DataFrame): Output of level_bounds.
        regions (dict[str, str]): Area -> region.
        filling (dict[str, pd.Series | None]): Region -> weekly observed filling (MWh).
        fit_band (tuple[str, ...], optional): Regions whose Level Band is fitted.

    Returns:
        pd.DataFrame: One row per region.
    """
    areas = volume[volume > 0]
    if unknown := set(fit_band) - {regions.get(a, a) for a in areas.index}:
        raise ValueError(f"fit_band: no reservoir volume in {', '.join(sorted(unknown))}")
    rows = []
    for region, group in areas.groupby(lambda a: regions.get(a, a)):
        upper = bounds.xs("HYRSMAXVOL", level="Bound").reindex(group.index)
        lower = bounds.xs("HYRSMINVOL", level="Bound").reindex(group.index)
        bounded = bool(upper.notna().any(axis=1).all())
        seasonal = bool((upper.nunique(axis=1) > 1).any() or (lower.nunique(axis=1) > 1).any())
        top = upper.mul(group, axis=0).sum().max() if bounded else float("nan")
        obs = filling.get(region)
        row = dict(Region=region, Areas=" ".join(group.index), Volume_GWh=group.sum() / 1e3,
                   Reachable_GWh=top / 1e3,
                   Observed_max_GWh=obs.max() / 1e3 if obs is not None else float("nan"),
                   Observed_min_GWh=obs.min() / 1e3 if obs is not None else float("nan"),
                   Seasonal=seasonal, Fitted=region in fit_band,
                   Factor=1.0, Top_share=float("nan"), Floor_share=float("nan"))
        if row["Fitted"] and (obs is None or not bounded):
            raise ValueError(f"{region} can't be fitted: it has no "
                             f"{'ENTSO-E filling' if obs is None else 'HYRSDATA band'}")
        if obs is not None and bounded and (row["Fitted"] or not seasonal):
            row["Factor"] = obs.max() / top
        if row["Fitted"]:
            row["Top_share"] = top / group.sum()
            row["Floor_share"] = obs.min() / (row["Factor"] * group.sum())
        if obs is not None and bounded:
            # Observed weeks against the fitted envelope of the same season
            season = obs.index.isocalendar().week.clip(upper=52).map(lambda w: f"S{w:02d}")
            scaled = row["Factor"] * group
            if row["Fitted"]:
                hi = np.full(len(obs), row["Top_share"] * scaled.sum())
                lo = np.full(len(obs), row["Floor_share"] * scaled.sum())
            else:
                hi = upper.mul(scaled, axis=0).sum().reindex(season).values
                lo = lower.mul(scaled, axis=0).sum().reindex(season).values
            row["Weeks_above"] = int((obs.values > hi * 1.001).sum())
            row["Weeks_below"] = int((obs.values < lo * 0.999).sum())
        rows.append(row)
    return pd.DataFrame(rows).set_index("Region")


#%% ------------------------------- ###
###     4. Step costs               ###
### ------------------------------- ###


def step_voms(curve: pd.Series, capacities: pd.Series, lowest_vom: float) -> pd.Series:
    """VOM of each step: the curve's mean over the step's slice of cumulative
    capacity, relative to step 1's, on top of `lowest_vom`. Without capacity,
    the slices are equal, so `steps` equal steps over as many bands get
    exactly their band's value."""
    if capacities.sum() > 0:
        edges = np.r_[0, capacities.cumsum().values] / capacities.sum()
    else:
        edges = np.linspace(0, 1, len(capacities) + 1)
    bands = len(curve)
    band_edges = np.arange(bands + 1) / bands

    def mean_over(a, b):
        overlap = np.clip(np.minimum(b, band_edges[1:]) - np.maximum(a, band_edges[:-1]), 0, None)
        return (curve.values * overlap).sum() / (b - a)

    means = np.array([mean_over(a, b) for a, b in zip(edges[:-1], edges[1:])])
    return pd.Series(lowest_vom + means - means[0], index=capacities.index)


def curve_zone(region: str, diagnostics: pd.DataFrame) -> str:
    """The zone whose curve a Balmorel region gets: of the ENTSO-E zones that
    make up the region, the one with the most hydro (K)."""
    zones = entsoe_subzones(bidding_zone_translation.get(region, region))
    capacity = pd.to_numeric(diagnostics.get("capacity_MW"), errors="coerce").reindex(zones).fillna(0)
    return capacity.idxmax()


def step_costs(curves: pd.DataFrame, diagnostics: pd.DataFrame, steps_df: pd.DataFrame,
               regions: dict[str, str], lowest_vom: float) -> tuple[pd.DataFrame, pd.Series]:
    """VOM of every Reservoir Step, from its area's zone curve, or from the
    median curve of the passing zones where that zone fails or has no data.

    Returns:
        tuple[pd.DataFrame, pd.Series]: steps_df with Region, Zone, Curve and
            VOM added, and the median curve.
    """
    passing = diagnostics.index[diagnostics["passes"].astype(bool)]
    median = curves.loc[curves.index.intersection(passing)].median()
    out = []
    for area, area_steps in steps_df.sort_values(["Area", "Step", "Technology"]).groupby("Area"):
        region = regions.get(area, area)
        zone = curve_zone(region, diagnostics)
        source = zone if zone in passing else "median"
        curve = curves.loc[zone] if source == zone else median
        voms = step_voms(curve, area_steps.groupby("Step")["Capacity"].sum(), lowest_vom)
        out.append(area_steps.assign(Region=region, Zone=zone, Curve=source,
                                     VOM=area_steps["Step"].map(voms).values))
    return pd.concat(out, ignore_index=True), median


#%% ------------------------------- ###
###     5. Writing                  ###
### ------------------------------- ###


def gkfx_lines(split: list[str], technologies: list[str], steps: int) -> list[str]:
    """GKFX assignments that split each area's reservoir hydro into `steps`
    equal Reservoir Steps inside GAMS, in every year.

    All reservoir capacity the area may have (every reservoir technology in
    `technologies`, which must all be in GGG) is first gathered in step 1,
    the rest zeroed, and step 1 then spread over the steps. That makes the
    split independent of the state it is applied to, including its own
    output."""
    first = STEP.format(1)
    sources = sorted(t for t in technologies if is_reservoir(t) and t != first)
    lines = []
    for area in split:
        gkfx = "GKFX(YYY,'{}','{}')".format
        lines.append(f"* {area}: all reservoir hydro into {steps} equal Reservoir Steps")
        lines.append(f"{gkfx(area, first)} = {gkfx(area, first)} + " + " + ".join(gkfx(area, t) for t in sources) + ";")
        lines += [f"{gkfx(area, t)} = 0;" for t in sources]
        lines += [f"{gkfx(area, STEP.format(k))} = {gkfx(area, first)} / {steps};" for k in range(2, steps + 1)]
        lines.append(f"{gkfx(area, first)} = {gkfx(area, first)} / {steps};")
        lines.append("")
    return lines


def hyrsmaxvol_lines(per_mw: pd.Series) -> list[str]:
    """HYRSMAXVOL_G assignments (MWh per MW) of the Reservoir Steps, to 10
    significant digits: fewer would change the volumes of the areas whose
    storage is kept, and a rerun on its own output would round them again."""
    return [f"HYRSMAXVOL_G('{area}','{tech}') = {value:.10g};" for (area, tech), value in per_mw.items()]


def gomvcosto_lines(costs: pd.DataFrame) -> list[str]:
    """GOMVCOSTO assignments of the step VOMs. Balmorel replaces a zero
    GOMVCOSTO with GDATA's default, so a zero is written as EPS."""
    lines = []
    for area, rows in costs.groupby("Area", sort=False):
        source = rows["Curve"].iloc[0]
        note = f"zone {source}" if source != "median" else \
            f"median of the passing zones ({rows['Zone'].iloc[0]} fails or has no data)"
        lines.append(f"* {area} ({rows['Region'].iloc[0]}): {note}")
        for row in rows.itertuples():
            value = "EPS" if row.VOM == 0 else f"{row.VOM:.2f}"
            lines.append(f"GOMVCOSTO('{area}','{row.Technology}') = {value};")
        lines.append("")
    return lines


def hyrsdata_lines(table: pd.DataFrame) -> list[str]:
    """HYRSDATA assignments of the fitted regions' flat Level Band."""
    lines = []
    for region, row in table[table["Fitted"]].iterrows():
        lines.append(f"* {region}: {row.Floor_share:.3f}-{row.Top_share:.3f} of the volume, "
                     f"{row.Observed_min_GWh:.0f}-{row.Observed_max_GWh:.0f} GWh")
        for area in row.Areas.split():
            lines += [f"HYRSDATA('{area}','HYRSMINVOL',SSS) = {row.Floor_share:.6f};",
                      f"HYRSDATA('{area}','HYRSMAXVOL',SSS) = {row.Top_share:.6f};"]
    return lines


def data_prefix(scenario: str) -> str:
    """A data folder as Balmorel's model folder sees it: base's from anywhere, a scenario's own as ../data."""
    return "../../base/data/" if scenario == "base" else "../data/"


def ensure_hook(data_dir: Path, symbol: str, scenario: str) -> bool:
    """Append the `$if EXIST` include of <symbol>_RESERVOIR.inc to the
    scenario's <symbol>.inc, unless it is there. A scenario without its own
    <symbol>.inc gets one that includes base's first.

    Returns:
        bool: Whether the file was changed.
    """
    target = data_dir / f"{symbol}.inc"
    override = data_prefix(scenario) + OVERRIDE.format(symbol)
    hook = f"$if EXIST '{override}' $INCLUDE '{override}';"
    if target.exists():
        text = target.read_text()
        if hook in text:
            return False
        text = text + ("" if text.endswith("\n") else "\n")
    elif scenario == "base":
        raise FileNotFoundError(f"{target} doesn't exist")
    else:
        text = f"$include '../../base/data/{symbol}.inc';\n"
    target.write_text(f"{text}\n* Reservoir hydro of the weather year, by {GENERATED_BY.split(' - ')[0]}\n{hook}\n")
    return True


def write_override(data_dir: Path, symbol: str, header: list[str], lines: list[str]) -> Path:
    """Write <symbol>_RESERVOIR.inc."""
    path = data_dir / OVERRIDE.format(symbol)
    path.write_text("\n".join([f"* {line}" for line in header] + [""] + lines) + "\n")
    return path


#%% ------------------------------- ###
###     6. The step                 ###
### ------------------------------- ###


def write_reservoir_hydro(config: ReservoirHydroConfig, year: int, output_folder: str | Path = ".",
                          gams_system_directory: str | None = None) -> dict[str, pd.DataFrame]:
    """Write the reservoir hydro overrides of the weather year into the scenario's data.

    Reads the scenario's input data (Balmorel.load_incfiles, its cached
    <scenario>_input_data.gdx if it exists) and the ENTSO-E csv's in
    `config.entsoe_path`, downloading missing ones unless `config.download`
    is off. Writes the overrides and hooks into <balmorel_path>/<scenario>/data
    and the tables into <output_folder>/<curve_year>/reservoir_hydro.

    Args:
        config (ReservoirHydroConfig): The reservoir_hydro block of the weatheryear config.
        year (int): The weather year, the default curve year.
        output_folder (str | Path, optional): The weatheryear output folder.
        gams_system_directory (str | None, optional): GAMS system directory.

    Returns:
        dict[str, pd.DataFrame]: The curves, diagnostics, steps and volumes tables.
    """
    # Imported here, as classes imports this module's caller
    from ..classes import Balmorel

    curve_year = config.curve_year or year
    capacity_year = config.capacity_year or curve_year
    volume_years = config.resolved_volume_years()

    model = Balmorel(config.balmorel_path, gams_system_directory=gams_system_directory)
    model.load_incfiles(config.scenario)
    capacity = reservoir_capacity(model.get_input("GKFX"))
    per_mw = storage_per_mw(model.get_input("HYRSMAXVOL_G"))
    bounds = level_bounds(model.get_input("HYRSDATA"))
    regions = area_regions(model.get_input("RRRAAA"))
    technologies = set(model.get_input("GGG").iloc[:, -1])

    if missing := [STEP.format(k) for k in range(1, config.steps + 1) if STEP.format(k) not in technologies]:
        raise ValueError(f"The scenario has no technology {', '.join(missing)}: lower `steps` or add them to GGG and GDATA")

    # Reservoir Steps
    split, kept = stepped_areas(capacity, config.keep_capacities)
    steps_df = step_capacities(capacity, split, kept, config.steps, capacity_year)
    step_per_mw = step_storage(capacity, per_mw, steps_df, split, capacity_year)

    # Hydro Bid Curves, in the Price Year
    zones = all_zones()
    if config.download:
        fetch_bid_curve_data(config.entsoe_path, curve_year, zones)
    curves, diagnostics = hydro_bid_curves(config.entsoe_path, curve_year, zones, config.steps,
                                           config.min_hours, config.min_capacity, config.min_rank_corr)
    curves = curves * deflator(curve_year)
    costs, median = step_costs(curves, diagnostics, steps_df, regions, config.lowest_vom)

    # Volume and Level Band
    volume = (steps_df.set_index(["Area", "Technology"])["Capacity"] * step_per_mw).groupby("Area").sum()
    region_names = sorted({regions.get(a, a) for a in volume[volume > 0].index})
    if config.download:
        fetch_reservoir_filling(config.entsoe_path, volume_years, sorted({entsoe_area(r) for r in region_names}))
    filling = {r: observed_filling(config.entsoe_path, volume_years, entsoe_area(r)) for r in region_names}
    volumes = fit_volumes(volume, bounds, regions, filling, config.fit_band)
    factor = pd.Series({a: row.Factor for _, row in volumes.iterrows() for a in row.Areas.split()})
    step_per_mw = step_per_mw * factor.reindex(step_per_mw.index.get_level_values("Area")).fillna(1.0).values

    # Overrides
    data_dir = Path(config.balmorel_path) / config.scenario / "data"
    years = f"{volume_years[0]}-{volume_years[-1]}" if len(volume_years) > 1 else f"{volume_years[0]}"
    header = [f"GENERATED by {GENERATED_BY}.", f"Scenario {config.scenario}, weather year {year}: "
              f"Hydro Bid Curve from ENTSO-E {curve_year}, Reservoir Filling {years}, "
              f"{config.steps} Reservoir Steps" + (f", kept: {' '.join(kept)}" if kept else "") + "."]
    written = [
        write_override(data_dir, "GKFX", header + ["Every area's reservoir hydro split into equal Reservoir Steps, in every year."],
                       gkfx_lines(split, sorted(technologies), config.steps)),
        write_override(data_dir, "HYRSMAXVOL_G", header + [
            "Storage per MW of the Reservoir Steps (MWh/MW). Regions with a flat Level Band and ENTSO-E data",
            "(and the fit_band regions) reach the highest filling; the others keep their volume."],
            hyrsmaxvol_lines(step_per_mw)),
        write_override(data_dir, "GOMVCOSTO", header + [f"VOM of the Reservoir Steps (EUR{PRICE_YEAR}/MWh) from the Hydro Bid Curve."],
                       gomvcosto_lines(costs)),
    ]
    hooks = [s for s in ("GKFX", "HYRSMAXVOL_G", "GOMVCOSTO") if ensure_hook(data_dir, s, config.scenario)]
    band_file = data_dir / OVERRIDE.format("HYRSDATA")
    if config.fit_band:
        written.append(write_override(data_dir, "HYRSDATA", header + [
            "Flat Level Band of the fit_band regions, from the lowest filling to the highest HYRSMAXVOL share."],
            hyrsdata_lines(volumes)))
        hooks += ["HYRSDATA"] if ensure_hook(data_dir, "HYRSDATA", config.scenario) else []
    elif band_file.exists():
        band_file.unlink()
        print(f"Removed {band_file}: fit_band is empty")

    # Tables
    table_dir = Path(output_folder) / str(curve_year) / "reservoir_hydro"
    table_dir.mkdir(parents=True, exist_ok=True)
    curves.loc["median"] = median
    tables = {"curves": curves, "diagnostics": diagnostics, "steps": costs, "volumes": volumes}
    curves.round(3).to_csv(table_dir / "curves.csv")
    diagnostics.to_csv(table_dir / "diagnostics.csv")
    costs.round(3).to_csv(table_dir / "steps.csv", index=False)
    volumes.round(4).to_csv(table_dir / "volumes.csv")

    with pd.option_context("display.width", 250, "display.max_rows", 100, "display.max_columns", None,
                           "display.float_format", "{:.2f}".format):
        print(f"Hydro Bid Curves, EUR{PRICE_YEAR}/MWh above the lowest of {config.steps} bands (ENTSO-E {curve_year}):")
        print(curves.loc[[z for z in curves.index if z == "median" or diagnostics["passes"].get(z, False)]])
        print(f"\nReservoir Step VOMs (EUR{PRICE_YEAR}/MWh), {len(split)} areas split, {len(kept)} kept:")
        print(costs.pivot_table(index=["Area", "Curve"], columns="Step", values="VOM"))
        print(f"\nReservoir Volume against the ENTSO-E filling {years} (GWh), Factor != 1 is changed:")
        print(volumes.drop(columns="Areas").sort_values("Volume_GWh", ascending=False))
    print("\nWrote", *written, sep="\n  ")
    if hooks:
        print("Added the override include to", ", ".join(f"{s}.inc" for s in hooks), "in", data_dir)
    print("Tables in", table_dir)
    return tables
