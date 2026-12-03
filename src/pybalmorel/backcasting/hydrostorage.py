"""
Hydro Storage

Compare the seasonal storage of Balmorel's hydro reservoirs with ENTSO-E's
weekly reservoir filling (16.1.D, 'aggregate_water_reservoirs_and_hydro_storage'),
and Balmorel's monthly generation per category with ENTSO-E's.

MainResults has no reservoir level, so the Reservoir Trajectory is rebuilt
from what a run reports. A week's inflow is WTRRSFLH x WTRRSVAR_S share x
reservoir capacity, as Balmorel's IHYINF_S. The week's release is the run's
HYDRO-RESERVOIRS generation. Their difference moves the level from one week
start to the next, as in QHYRSSEQ:

    level(s+1) = level(s) + inflow(s) - release(s) - spill(s)

The start level is not reported either. QHYRSSEQ is cyclic, so a full year
spills sum(inflow - release):
- Without spill, every start level that keeps the trajectory inside the
  HYRSDATA band (HYRSMINVOL to HYRSMAXVOL times the reservoir volume) at each
  week start fits the run. The trajectory is drawn at the middle of that
  range, and the range is kept as Low and High. Where the trajectory spans the
  whole band, as on the continent, the range is a single level.
- With spill, the reservoir spills only when full: the trajectory is clipped
  at the band's top, and the start level is the one that closes the cycle.

A rolling run fixes each week's start level to its full-year run's
(HYRSBB123=cont), so its trajectory is the full-year run's too.

Created on 03.12.2026
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""
# ------------------------------- #
#        0. Script Settings       #
# ------------------------------- #

from pathlib import Path
from warnings import warn

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.figure import Figure

from ..entsoe import entsoe_code_to_region
from .calendar import N_SEASONS, first_monday
from .flows import canonical_region
from .plotstyle import BALMOREL_COLOUR, ENTSOE_COLOUR, plot_style
from .thermal import technology_fuels

RESERVOIR_QUERY = "aggregate_water_reservoirs_and_hydro_storage"
RESERVOIR_TECH_TYPE = "HYDRO-RESERVOIRS"
RESERVOIR_GDTYPE = "GHYRS"

# Spill below this share of the year's inflow is read as none (rounding in MainResults)
SPILL_TOLERANCE = 1e-3

LEVEL_COLUMNS = [
    "Region", "Season", "Inflow", "Release", "Spill", "Level", "Low", "High",
    "Lower", "Upper", "Observed",
]


def season_labels(n: int = N_SEASONS) -> list[str]:
    """S01 .. S<n>."""
    return [f"S{k:02d}" for k in range(1, n + 1)]


# ------------------------------- #
#        1. Observed filling      #
# ------------------------------- #


def load_observed_filling(entsoe_data_path: str | Path, year: int) -> pd.DataFrame:
    """ENTSO-E's stored energy at the start of each Backcast Calendar week, per canonical region.

    ENTSO-E stamps a week's filling at Monday 00:00 Brussels time, an hour or
    two before the Backcast Calendar's UTC week start, so a stamp belongs to
    the nearest week start. Zero values are read as missing. Zones of one
    canonical region are summed.

    Args:
        entsoe_data_path (str | Path): Folder with the
            <year>_<zone>_aggregate_water_reservoirs_and_hydro_storage.csv's.
        year (int): The Backcast Year.

    Returns:
        pd.DataFrame: Index 'Region', columns S01..S53 (S53 is the start of
            the week after S52), stored energy in MWh.
    """
    start = first_monday(year)
    columns = season_labels(N_SEASONS + 1)
    regions = {}
    for item in sorted(Path(entsoe_data_path).glob(f"{year}_*_{RESERVOIR_QUERY}.csv")):
        code = item.name.removeprefix(f"{year}_").removesuffix(f"_{RESERVOIR_QUERY}.csv")
        region = canonical_region(entsoe_code_to_region(code))
        filling = pd.read_csv(item, index_col=0).iloc[:, 0]
        filling.index = pd.to_datetime(filling.index, utc=True)
        filling = filling[filling > 0]
        week = np.rint((filling.index - start) / pd.Timedelta(weeks=1)).astype(int) + 1
        filling = (
            pd.Series(filling.values, index=week)
            .loc[lambda s: (s.index >= 1) & (s.index <= N_SEASONS + 1)]
            .groupby(level=0)
            .mean()
        )
        filling.index = [f"S{k:02d}" for k in filling.index]
        filling = filling.reindex(columns)
        regions[region] = filling if region not in regions else regions[region] + filling

    return pd.DataFrame(regions, index=columns).T.rename_axis("Region")


# ------------------------------- #
#        2. Balmorel reservoirs   #
# ------------------------------- #


def reservoir_inputs(
    gkfx: pd.DataFrame,
    gdata: pd.DataFrame,
    names: dict[float, str],
    wtrrsflh: pd.DataFrame,
    wtrrsvar_s: pd.DataFrame,
    hyrsmaxvol_g: pd.DataFrame,
    hyrsdata: pd.DataFrame,
    rrraaa: pd.DataFrame,
    year: int,
) -> pd.DataFrame:
    """Weekly inflow and level band of every Balmorel reservoir area.

    Reservoir technologies are those of GDTYPE GHYRS. Columns of the inputs
    are taken by position, as get_input may name them after the raw GAMS domains.

    Args:
        gkfx (pd.DataFrame): GKFX from get_input, ending in (Y, AAA, G, Value).
        gdata (pd.DataFrame): GDATA from get_input, ending in (G, GDATASET, Value).
        names (dict[float, str]): Output of thermal.acronym_names.
        wtrrsflh (pd.DataFrame): WTRRSFLH, ending in (AAA, Value).
        wtrrsvar_s (pd.DataFrame): WTRRSVAR_S, ending in (AAA, SSS, Value).
        hyrsmaxvol_g (pd.DataFrame): HYRSMAXVOL_G, ending in (AAA, G, Value).
        hyrsdata (pd.DataFrame): HYRSDATA, ending in (AAA, HYRSDATASET, SSS, Value).
        rrraaa (pd.DataFrame): RRRAAA, ending in (RRR, AAA).
        year (int): The Backcast Year, the Y of GKFX.

    Returns:
        pd.DataFrame: Columns 'Area', 'BalmorelRegion', 'Season', 'Inflow'
            (MWh in the week), 'Lower' and 'Upper' (MWh, the level band at the
            week's start; 0 to the volume where HYRSDATA has no value) and
            'Volume' (MWh), for every area with reservoir capacity.
    """
    gkfx = gkfx.iloc[:, -4:].set_axis(["Year", "Area", "Technology", "Capacity"], axis=1)
    reservoir = technology_fuels(gdata, names).query("Type == @RESERVOIR_GDTYPE").index
    gkfx = gkfx[
        (gkfx.Year.astype(str) == str(year))
        & gkfx.Technology.isin(reservoir)
        & (gkfx.Capacity.astype(float) > 0)
    ].assign(Capacity=lambda df: df.Capacity.astype(float))

    per_mw = hyrsmaxvol_g.iloc[:, -3:].set_axis(["Area", "Technology", "PerMW"], axis=1)
    gkfx = gkfx.merge(per_mw, on=["Area", "Technology"], how="left").fillna({"PerMW": 0.0})
    areas = gkfx.assign(Volume=gkfx.Capacity * gkfx.PerMW).groupby("Area")[["Capacity", "Volume"]].sum()

    seasons = season_labels()
    flh = wtrrsflh.iloc[:, -2:].set_axis(["Area", "FLH"], axis=1).set_index("Area").FLH
    variation = (
        wtrrsvar_s.iloc[:, -3:].set_axis(["Area", "Season", "Value"], axis=1)
        .pivot_table(index="Area", columns="Season", values="Value", aggfunc="sum")
        .reindex(index=areas.index, columns=seasons)
        .fillna(0.0)
    )
    share = variation.div(variation.sum(axis=1).replace(0, np.nan), axis=0).fillna(0.0)
    inflow = share.mul(flh.reindex(areas.index).fillna(0.0) * areas.Capacity, axis=0)

    hyrsdata = hyrsdata.iloc[:, -4:].set_axis(["Area", "Set", "Season", "Value"], axis=1)
    def bound(name: str, default: float) -> pd.DataFrame:
        share = hyrsdata[hyrsdata.Set.str.upper() == name].pivot_table(
            index="Area", columns="Season", values="Value", aggfunc="sum"
        ).reindex(index=areas.index, columns=seasons)
        # Balmorel skips QHYRSMINVOL/QHYRSMAXVOL where HYRSDATA is 0 or missing
        return share.where(share > 0, default).mul(areas.Volume, axis=0)

    lower, upper = bound("HYRSMINVOL", 0.0), bound("HYRSMAXVOL", 1.0)
    regions = rrraaa.iloc[:, -2:].set_axis(["BalmorelRegion", "Area"], axis=1).set_index("Area").BalmorelRegion

    def long(df: pd.DataFrame, name: str) -> pd.Series:
        return df.rename_axis(index="Area", columns="Season").stack().rename(name)

    out = pd.concat([long(inflow, "Inflow"), long(lower, "Lower"), long(upper, "Upper")], axis=1).reset_index()
    out["Volume"] = out.Area.map(areas.Volume)
    out.insert(1, "BalmorelRegion", out.Area.map(regions))
    return out


def weekly_release(generation: pd.DataFrame) -> pd.DataFrame:
    """Reservoir generation per area and week (MWh), from PRO_YCRAGFST.

    A run that represents a week by fewer than 168 time steps (a full-year
    run) is scaled up by 168 over its number of time steps.

    Args:
        generation (pd.DataFrame): PRO_YCRAGFST of electricity with columns
            'Area', 'Season', 'Time', 'Technology' (the technology type) and
            'Value' (MWh per time step), as in balmorel_generation.csv.

    Returns:
        pd.DataFrame: Columns 'Area', 'Season' and 'Release'.
    """
    reservoir = generation[generation.Technology == RESERVOIR_TECH_TYPE]
    steps = generation.Time.nunique()
    scale = 168 / steps if steps < 168 else 1.0
    return (
        reservoir.groupby(["Area", "Season"], as_index=False)["Value"].sum()
        .assign(Release=lambda df: df.Value * scale)
        .drop(columns="Value")
    )


def reservoir_trajectory(
    inflow: np.ndarray, release: np.ndarray, lower: np.ndarray, upper: np.ndarray
) -> pd.DataFrame:
    """The Reservoir Trajectory of one reservoir over a cyclic year (see the module docstring).

    Args:
        inflow (np.ndarray): Inflow per week (MWh), n weeks.
        release (np.ndarray): Release per week (MWh), n weeks.
        lower (np.ndarray): Lowest level at each week start (MWh), n weeks.
        upper (np.ndarray): Highest level at each week start (MWh), n weeks.

    Returns:
        pd.DataFrame: n + 1 rows, the level at each week start and at the end
            of the year: 'Level' (MWh), 'Low' and 'High' (the range of
            levels that fit the run), and 'Spill' (MWh in the week, NaN in the
            last row).
    """
    inflow, release, lower, upper = (np.asarray(x, dtype=float) for x in (inflow, release, lower, upper))
    net = inflow - release
    n = len(net)
    # The cycle closes, so the end of the year has the first week's band
    lower_cyc, upper_cyc = np.append(lower, lower[0]), np.append(upper, upper[0])
    spill_total = net.sum()

    if spill_total <= SPILL_TOLERANCE * max(inflow.sum(), 1.0):
        change = np.concatenate(([0.0], np.cumsum(net)))
        low_start = np.max(lower_cyc - change)
        high_start = np.min(upper_cyc - change)
        if low_start > high_start:
            # No start fits both bounds: the band isn't the run's (e.g. stale input data)
            high_start = low_start
        low, high = low_start + change, high_start + change
        return pd.DataFrame(
            {"Level": (low + high) / 2, "Low": low, "High": high, "Spill": np.append(np.zeros(n), np.nan)}
        )

    # Spill only when full: clip at the band's top, then find the start that closes the cycle
    def run(start: float) -> tuple[np.ndarray, np.ndarray]:
        level, spill = np.empty(n + 1), np.zeros(n)
        level[0] = start
        for k in range(n):
            unclipped = level[k] + net[k]
            level[k + 1] = min(unclipped, upper_cyc[k + 1])
            spill[k] = unclipped - level[k + 1]
        return level, spill

    # The year's end level minus the start level falls as the start rises: from
    # the whole spill when nothing is clipped, to at most 0 when starting full.
    # Bisect for the start where it is 0.
    high = upper_cyc[0]
    low = high - np.abs(net).sum() - upper_cyc.max()
    for _ in range(200):
        start = (low + high) / 2
        if run(start)[0][-1] > start:
            low = start
        else:
            high = start
    level, spill = run(high)
    return pd.DataFrame({"Level": level, "Low": level, "High": level, "Spill": np.append(spill, np.nan)})


def reservoir_levels(
    inputs: pd.DataFrame, release: pd.DataFrame, observed: pd.DataFrame | None = None
) -> pd.DataFrame:
    """Reservoir Trajectories per canonical region, next to ENTSO-E's filling.

    Areas are summed per canonical region before the trajectory is rebuilt,
    so a region spills only when its reservoirs are full together.

    Args:
        inputs (pd.DataFrame): Output of reservoir_inputs.
        release (pd.DataFrame): Output of weekly_release.
        observed (pd.DataFrame | None, optional): Output of
            load_observed_filling. Defaults to None.

    Returns:
        pd.DataFrame: Columns LEVEL_COLUMNS, one row per region and week start
            S01..S53, in MWh. Inflow, Release and Spill are those of the week
            starting there.
    """
    seasons = season_labels()
    df = inputs.merge(release, on=["Area", "Season"], how="left").fillna({"Release": 0.0})
    df["Region"] = df.BalmorelRegion.map(canonical_region, na_action="ignore").fillna(df.Area)
    unmatched = set(release.Area) - set(inputs.Area)
    if unmatched:
        warn(
            f"Reservoir generation in areas without reservoir capacity in the input data: "
            f"{', '.join(sorted(unmatched))}. The input data may be stale; rerun with --reload-input."
        )

    frames = []
    for region, group in df.groupby("Region"):
        weekly = group.groupby("Season")[["Inflow", "Release", "Lower", "Upper"]].sum().reindex(seasons).fillna(0.0)
        trajectory = reservoir_trajectory(weekly.Inflow, weekly.Release, weekly.Lower, weekly.Upper)
        frame = trajectory.assign(
            Region=region,
            Season=season_labels(N_SEASONS + 1),
            Inflow=np.append(weekly.Inflow.values, np.nan),
            Release=np.append(weekly.Release.values, np.nan),
            Lower=np.append(weekly.Lower.values, weekly.Lower.values[0]),
            Upper=np.append(weekly.Upper.values, weekly.Upper.values[0]),
        )
        frame["Observed"] = (
            observed.loc[region].values if observed is not None and region in observed.index else np.nan
        )
        frames.append(frame)

    return pd.concat(frames, ignore_index=True)[LEVEL_COLUMNS]


def level_summary(levels: pd.DataFrame) -> pd.DataFrame:
    """Annual figures per region in TWh: inflow, release, spill, volume (top of band), and the
    seasonal swing (highest minus lowest level) of Balmorel and ENTSO-E."""
    g = levels.groupby("Region")
    return pd.DataFrame(
        {
            "Inflow": g.Inflow.sum(),
            "Release": g.Release.sum(),
            "Spill": g.Spill.sum(),
            "Top": g.Upper.max(),
            "Swing": g.Level.max() - g.Level.min(),
            "SwingObserved": g.Observed.max() - g.Observed.min(),
            "MeanAbsDiff": (levels.Level - levels.Observed).abs().groupby(levels.Region).mean(),
        }
    ).div(1e6)


# ------------------------------- #
#        3. Monthly generation    #
# ------------------------------- #


def monthly_generation(generation: pd.DataFrame) -> pd.DataFrame:
    """Monthly generation per region and category (TWh), from generation.csv.

    Months are UTC calendar months of the Backcast Calendar's hours, so the
    first and last months may be short.

    Args:
        generation (pd.DataFrame): Columns 'Region', 'Technology', 'Time',
            'ENTSOE' and 'BALMOREL' (MWh per hour), as written by `format`.

    Returns:
        pd.DataFrame: Columns 'Region', 'Technology', 'Month' (1-12),
            'ENTSOE' and 'BALMOREL'.
    """
    generation = generation.reset_index()
    month = pd.to_datetime(generation.Time, utc=True).dt.month.rename("Month")
    return (
        generation.groupby(["Region", "Technology", month])[["ENTSOE", "BALMOREL"]].sum()
        .div(1e6)
        .reset_index()
    )


# ------------------------------- #
#        4. Plots                 #
# ------------------------------- #


def _grid(n: int, columns: int = 5, height: float = 2.6) -> tuple[Figure, np.ndarray]:
    rows = int(np.ceil(n / columns))
    fig, axes = plt.subplots(rows, columns, figsize=(3.6 * columns, height * rows), sharex=True, squeeze=False)
    for ax in axes.flat[n:]:
        ax.axis("off")
    return fig, axes


def plot_reservoir_levels(levels: pd.DataFrame, year: int, title: str = "", style: str = "light") -> tuple[Figure, np.ndarray]:
    """Small multiples of the Reservoir Trajectory against ENTSO-E's filling, per region with filling data.

    Args:
        levels (pd.DataFrame): Output of reservoir_levels.
        year (int): The Backcast Year, for the week start dates.
        title (str, optional): Figure title. Defaults to ''.
        style (str, optional): 'light' or 'dark', see plot_style. Defaults to 'light'.

    Returns:
        tuple[Figure, np.ndarray]: The figure and its axes.
    """
    regions = sorted(levels.loc[levels.Observed.notna(), "Region"].unique())
    dates = first_monday(year) + pd.to_timedelta(np.arange(N_SEASONS + 1), unit="W")
    with plot_style(style) as (tokens, _):
        fig, axes = _grid(len(regions))
        for ax, region in zip(axes.flat, regions):
            r = levels[levels.Region == region]

            def twh(column: str, r: pd.DataFrame = r) -> np.ndarray:
                return r[column].values / 1e6

            ax.fill_between(dates, twh("Lower"), twh("Upper"), color=tokens["grid"], alpha=0.6, lw=0, label="HYRSDATA band")
            if (r.High - r.Low).max() > 1e-6 * max(r.Upper.max(), 1.0):
                ax.fill_between(dates, twh("Low"), twh("High"), color=BALMOREL_COLOUR, alpha=0.25, lw=0, label="Balmorel range")
            ax.plot(dates, twh("Level"), color=BALMOREL_COLOUR, label="Balmorel")
            ax.plot(dates, twh("Observed"), color=ENTSOE_COLOUR, label="ENTSO-E")
            spill = r.Spill.sum() / 1e6
            ax.set_title(region + (f" (spills {spill:.1f} TWh)" if spill > 0.01 else ""), fontsize=10)
            ax.set_ylim(bottom=0)
            ax.tick_params(axis="x", labelrotation=45, labelsize=8)
        for ax in axes[:, 0]:
            ax.set_ylabel("Stored energy (TWh)")
        handles, labels = [], []
        for ax in axes.flat[: len(regions)]:
            for h, l in zip(*ax.get_legend_handles_labels()):
                if l not in labels:
                    handles.append(h)
                    labels.append(l)
        fig.legend(handles, labels, loc="upper center", ncol=len(labels), bbox_to_anchor=(0.5, 1.0), frameon=False)
        if title:
            fig.suptitle(title, y=1.03)
        fig.tight_layout(rect=(0, 0, 1, 0.97))

    return fig, axes


def plot_monthly_generation(
    monthly: pd.DataFrame, by: str = "Technology", category: str | None = None, style: str = "light"
) -> tuple[Figure, np.ndarray]:
    """Small multiples of monthly generation, Balmorel against ENTSO-E.

    Args:
        monthly (pd.DataFrame): Output of monthly_generation.
        by (str, optional): 'Technology' for one panel per category summed over
            regions, 'Region' for one panel per region of `category`. Defaults to 'Technology'.
        category (str | None, optional): The category of the per-region panels. Defaults to None.
        style (str, optional): 'light' or 'dark', see plot_style. Defaults to 'light'.

    Returns:
        tuple[Figure, np.ndarray]: The figure and its axes.
    """
    if by == "Region":
        monthly = monthly[monthly.Technology == category]
    panels = monthly.groupby([by, "Month"])[["ENTSOE", "BALMOREL"]].sum()
    names = [name for name, df in panels.groupby(level=0) if df.abs().to_numpy().sum() > 0.01]
    with plot_style(style):
        fig, axes = _grid(len(names), height=2.3)
        for ax, name in zip(axes.flat, names):
            df = panels.loc[name]
            ax.plot(df.index, df.BALMOREL, color=BALMOREL_COLOUR, marker="o", ms=3, label="Balmorel")
            ax.plot(df.index, df.ENTSOE, color=ENTSOE_COLOUR, marker="o", ms=3, label="ENTSO-E")
            ax.set_title(f"{name} ({df.BALMOREL.sum():.1f} vs {df.ENTSOE.sum():.1f} TWh)", fontsize=10)
            ax.set_xticks(range(1, 13), list("JFMAMJJASOND"))
            ax.set_ylim(bottom=min(0, ax.get_ylim()[0]))
        for ax in axes[:, 0]:
            ax.set_ylabel("TWh")
        axes.flat[0].legend(fontsize=8)
        fig.tight_layout()

    return fig, axes
