"""
Weekly Flow Cap

Turn ENTSO-E's observed cross-border flows into a weekly energy cap per
Balmorel line (XFLOWCAP_S.inc, read by Balmorel's xflowcap addon): per
direction of a canonical border and Backcast Calendar week, the mean observed
flow as a share of the Observed Flow Limit. Balmorel may then move at most the
week's observed energy across the border, in whichever hours it likes, within
the hourly capacity (XKFX times Transmission Availability).

This calibrates on a Validation Metric: a week's cross-border energy is
observed, not knowable for a prospective year, so weekly flow energy stops
being evidence of the model's trade (see CONTEXT.md and docs/adr/0017).

Created on 01.12.2026
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""
# ------------------------------- #
#        0. Script Settings       #
# ------------------------------- #

from pathlib import Path
from warnings import warn

import pandas as pd

from ..classes import IncFile
from .calendar import N_SEASONS, N_TERMS, first_monday
from .flows import load_entsoe_flows
from .nuclear import format_rating
from .thermal import load_scenario_input
from .transmission import border_lines

# A week needs flow data in at least this share of its hours to get a cap;
# fewer hours say too little about the week's energy
MIN_HOURS_SHARE = 0.5

XFLOWCAP_SWITCH = "$if EXIST '../data/XFLOWCAP_S.inc' $Setglobal XFLOWCAP yes"

CAP_COLUMNS = ["From", "To", "Season", "Hours", "MeanFlow", "Limit", "Share"]


# ------------------------------- #
#          1. Weekly caps         #
# ------------------------------- #


def weekly_mean_flows(
    flows: pd.DataFrame, year: int, min_hours_share: float = MIN_HOURS_SHARE
) -> pd.DataFrame:
    """The mean observed flow per direction and Backcast Calendar week.

    Negative values are read as 0, since a direction's flow is its own
    gross flow. The mean is over the hours with data.

    Args:
        flows (pd.DataFrame): Output of flows.load_entsoe_flows.
        year (int): The Backcast Year.
        min_hours_share (float, optional): Weeks with data in fewer than
            this share of their hours are left out. Defaults to MIN_HOURS_SHARE.

    Returns:
        pd.DataFrame: Columns 'From', 'To', 'Season', 'Hours' (with data) and
            'MeanFlow' (MW).
    """
    flows = flows.dropna(subset=["Value"])
    week = (flows["Time"] - first_monday(year)) // pd.Timedelta(weeks=1)
    flows = flows.assign(Week=week, Value=flows["Value"].clip(lower=0))
    flows = flows[(flows["Week"] >= 0) & (flows["Week"] < N_SEASONS)]

    weekly = (
        flows.groupby(["From", "To", "Week"], as_index=False)
        .agg(Hours=("Value", "size"), MeanFlow=("Value", "mean"))
    )
    weekly = weekly[weekly["Hours"] >= min_hours_share * N_TERMS]
    weekly.insert(2, "Season", weekly.pop("Week").map(lambda week: f"S{week + 1:02d}"))
    return weekly.reset_index(drop=True)


def weekly_flow_caps(weekly: pd.DataFrame, limits: pd.Series) -> pd.DataFrame:
    """The weekly flow cap of every direction with an Observed Flow Limit and observed flows.

    Args:
        weekly (pd.DataFrame): Output of weekly_mean_flows.
        limits (pd.Series): Observed Flow Limit (MW) per canonical (From, To),
            the XKFX summed over a border's lines.

    Returns:
        pd.DataFrame: CAP_COLUMNS; 'Share' is the mean flow as a share of the limit.
    """
    limits = limits[limits > 0].rename("Limit").reset_index()
    caps = weekly.merge(limits, on=["From", "To"])
    caps["Share"] = caps["MeanFlow"] / caps["Limit"]
    return caps.reindex(columns=CAP_COLUMNS).sort_values(["From", "To", "Season"], ignore_index=True)


# ------------------------------- #
#           2. Output             #
# ------------------------------- #


def write_xflowcap(caps: pd.DataFrame, lines: pd.DataFrame, scenario_data_path: str | Path) -> IncFile:
    """Write XFLOWCAP_S.inc with the weekly flow caps.

    Every Balmorel line of a capped border direction gets the direction's
    share, so the lines' caps add up to the observed weekly energy.

    Args:
        caps (pd.DataFrame): Output of weekly_flow_caps.
        lines (pd.DataFrame): Output of transmission.border_lines.
        scenario_data_path (str | Path): The scenario's 'data' folder.

    Returns:
        IncFile: The saved IncFile instance.
    """
    capped = lines.merge(caps[["From", "To", "Season", "Share"]], on=["From", "To"])
    body = "".join(
        f"'{row.RegionFrom}'.'{row.RegionTo}'.{row.Season} {format_rating(row.Share)}\n"
        for row in capped.sort_values(["RegionFrom", "RegionTo", "Season"]).itertuples()
    )

    inc_file = IncFile(
        prefix=(
            "* Weekly flow cap: ENTSO-E's mean observed flow in the week, as a share of the Observed Flow\n"
            "* Limit; calibrates on the flow Validation Metric (see CONTEXT.md and pybalmorel docs/adr/0017)\n"
            "* - generated, do not hand-edit\n"
            "PARAMETER XFLOWCAP_S(IRRRE,IRRRI,SSS) 'Most electricity a line may transmit in a season, "
            "as a share of its capacity times the season length (share; eps for 0)'\n"
            "/\n"
        ),
        body=body,
        suffix="/;\n",
        name="XFLOWCAP_S",
        path=str(scenario_data_path),
    )
    inc_file.save()

    return inc_file


def check_xflowcap_switch(balopt_path: str | Path) -> None:
    """Warn if the scenario's balopt.opt never switches the xflowcap addon on.

    Args:
        balopt_path (str | Path): Path to the scenario's balopt.opt.
    """
    balopt_path = Path(balopt_path)
    if not balopt_path.exists() or "XFLOWCAP" not in balopt_path.read_text():
        warn(
            f"{balopt_path} doesn't set XFLOWCAP, so the weekly flow cap has no effect. "
            f"Add `$Setglobal XFLOWCAP` and then:\n{XFLOWCAP_SWITCH}"
        )


def generate_weekly_flow_cap(
    balmorel_model_folder: str | Path,
    scenario: str,
    year: int,
    entsoe_data_path: str | Path,
    gams_system_directory: str | None = None,
    reload_input: bool = False,
    min_hours_share: float = MIN_HOURS_SHARE,
) -> IncFile | None:
    """Write XFLOWCAP_S.inc and backcastoutput/weekly_flow_cap.csv for a scenario.

    Args:
        balmorel_model_folder (str | Path): Top-level Balmorel folder (contains 'base').
        scenario (str): The scenario to write the caps for.
        year (int): The Backcast Year.
        entsoe_data_path (str | Path): Folder with the cross-border flows (from `download`).
        gams_system_directory (str | None, optional): GAMS system directory.
        reload_input (bool, optional): Run ReadData again instead of reusing
            the cached input GDX. Defaults to False.
        min_hours_share (float, optional): See weekly_mean_flows.

    Returns:
        IncFile | None: The saved IncFile instance, or None without observed flows.
    """
    flows = load_entsoe_flows(entsoe_data_path, year)
    if flows.empty:
        warn(
            f"No ENTSO-E cross-border flows for {year} in {entsoe_data_path}, so nothing is "
            f"written. Run `python -m pybalmorel.backcasting download {entsoe_data_path} {year} "
            "--query crossborder_flows`"
        )
        return None

    model, _ = load_scenario_input(
        balmorel_model_folder, scenario, gams_system_directory, reload_input,
        ignore=("XFLOWCAP_S.inc",),  # only XKFX is read
    )
    lines = border_lines(model.get_input("XKFX"), year)
    limits = lines.groupby(["From", "To"])["Capacity"].sum()
    caps = weekly_flow_caps(weekly_mean_flows(flows, year, min_hours_share), limits)

    output_path = Path(balmorel_model_folder) / scenario / "backcastoutput"
    output_path.mkdir(exist_ok=True)
    caps.to_csv(output_path / "weekly_flow_cap.csv", index=False)
    print(f"Wrote the weekly flow caps to {output_path / 'weekly_flow_cap.csv'}")

    capped = caps.groupby(["From", "To"]).agg(
        Limit=("Limit", "first"), Weeks=("Season", "size"),
        MeanShare=("Share", "mean"), MinShare=("Share", "min"), MaxShare=("Share", "max"),
    )
    uncapped = sorted(set(limits[limits > 0].index) - set(capped.index))
    with pd.option_context("display.max_rows", None, "display.width", 200):
        print(f"Capped directions ({len(capped)} of {len(limits[limits > 0])} with a limit), weekly share of the limit:")
        print(capped.round(3))
    if uncapped:
        print(f"Directions with a limit but too little observed flow, uncapped: {', '.join(f'{a}->{b}' for a, b in uncapped)}")
    short_weeks = len(capped) * N_SEASONS - len(caps)
    if short_weeks:
        print(f"Weeks of capped directions left uncapped for too little data: {short_weeks}")
    print(
        f"Capped energy {caps['MeanFlow'].sum() * N_TERMS / 1e6:.1f} TWh; "
        f"limit-weighted mean share {(caps['Share'] * caps['Limit']).sum() / caps['Limit'].sum():.3f}; "
        f"weeks closed (eps) {(caps['Share'].round(4) == 0).sum()}"
    )

    scenario_path = Path(balmorel_model_folder) / scenario
    check_xflowcap_switch(scenario_path / "model" / "balopt.opt")

    return write_xflowcap(caps, lines, scenario_path / "data")
