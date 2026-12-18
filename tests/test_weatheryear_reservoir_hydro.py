"""
Reservoir Hydro Tests

Tests the reservoir_hydro step of the weatheryear module (see CONTEXT.md,
ADR 0020) and the Hydro Bid Curve estimator it uses, on small synthetic
tables. GAMS-free: Balmorel's inputs are given as DataFrames, and the GKFX
override is run by a small Python stand-in for its GAMS assignments.

Created on 15.12.2026
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""
# %% ------------------------------- ###
###        0. Script Settings       ###
### ------------------------------- ###

import re
from collections import defaultdict

import numpy as np
import pandas as pd
import pytest

from pybalmorel.entsoe.hydro_bid_curve import _comonotone, _isotonic, _smooth, bid_curve
from pybalmorel.weatheryear.config_models import ConfigValidationError, ReservoirHydroConfig
from pybalmorel.weatheryear.reservoir_hydro import (
    PUMPED,
    SINGLE,
    STEP,
    ensure_hook,
    fit_volumes,
    gkfx_lines,
    gomvcosto_lines,
    reservoir_capacity,
    step_capacities,
    step_storage,
    step_voms,
    stepped_areas,
)

STEPS = 10
TECHNOLOGIES = [SINGLE, PUMPED] + [STEP.format(k) for k in range(1, STEPS + 1)]


def gkfx(rows: list[tuple]) -> pd.DataFrame:
    """GKFX as get_input gives it: Scenario, Y, AAA, G, Value."""
    return pd.DataFrame([("sc", str(y), a, g, v) for y, a, g, v in rows],
                        columns=["Scenario", "YYY", "AAA", "GGG", "Value"])


def run_gams(lines: list[str], values: dict) -> dict:
    """Run the GKFX assignments of gkfx_lines on {(year, area, technology): MW}, in every year."""
    out = defaultdict(float, values)
    years = {y for y, _, _ in values} or {"2023"}
    term = re.compile(r"GKFX\(YYY,'([^']+)','([^']+)'\)")
    for line in lines:
        if not line or line.startswith("*"):
            continue
        for year in years:
            statement = term.sub(lambda m: f"out[('{year}','{m.group(1)}','{m.group(2)}')]", line.rstrip(";"))
            exec(statement, {}, {"out": out})
    return {k: v for k, v in out.items() if v}


# %% ------------------------------- ###
###     1. Hydro Bid Curve           ###
### ------------------------------- ###


def test_isotonic_pools_violators():
    assert np.allclose(_isotonic(np.array([1.0, 3.0, 2.0]), np.array([1.0, 1.0, 1.0])), [1.0, 2.5, 2.5])


def test_smooth_fills_gaps_and_starts_at_zero():
    premia = pd.Series([0.0, np.nan, 4.0, np.nan], index=range(4))
    curve = _smooth(premia, pd.Series([100, 0, 100, 0], index=range(4)))
    assert curve.tolist() == [0.0, 2.0, 4.0, 4.0]


def test_comonotone_pairs_by_rank_within_week():
    h = pd.Series([10.0, 30.0, 20.0, 5.0])
    p = pd.Series([3.0, 1.0, 2.0, 9.0])
    week = np.array(["w1", "w1", "w1", "w2"])
    # Lowest price gets the lowest output of its week
    assert _comonotone(h, p, week).tolist() == [30.0, 10.0, 20.0, 5.0]


def test_bid_curve_rises_when_price_follows_hydro():
    hours = pd.date_range("2023-01-02", periods=24 * 7 * 8, freq="h", tz="UTC")
    rng = np.random.default_rng(0)
    h = pd.Series(rng.uniform(0, 1000, len(hours)), index=hours)
    week_level = pd.Series(hours.isocalendar().week.values * 5.0, index=hours)
    df = pd.DataFrame({"h": h, "p": week_level + 0.05 * h})
    curve, row = bid_curve(df, bands=10, min_hours=20)
    assert curve.iloc[0] == 0 and curve.is_monotonic_increasing
    # 1000 MW of output adds 50 EUR/MWh: about 5 per band, bar the edges
    assert row["spread"] == pytest.approx(45, rel=0.15)
    assert row["rank_corr"] > 0.9


# %% ------------------------------- ###
###     2. Reservoir Steps           ###
### ------------------------------- ###


CAPACITY = reservoir_capacity(gkfx([
    (2023, "FR_A", SINGLE, 12000.0),
    (2030, "FR_A", SINGLE, 13000.0),
    (2023, "AT_A", PUMPED, 844.0),
    (2023, "NO2_A1", PUMPED, 100.0),
    (2023, "NO2_A1", STEP.format(1), 300.0),
    (2023, "NO2_A1", STEP.format(2), 900.0),
    (2023, "DK1_A", "GNR_WND-ON", 5000.0),
]))


def test_capacity_keeps_reservoir_hydro_only():
    assert set(CAPACITY["Technology"]) == {SINGLE, PUMPED, STEP.format(1), STEP.format(2)}
    assert CAPACITY["Year"].dtype.kind == "i"


def test_every_area_is_split_unless_kept():
    assert stepped_areas(CAPACITY) == (["AT_A", "FR_A", "NO2_A1"], [])
    assert stepped_areas(CAPACITY, ("NO2_A1",)) == (["AT_A", "FR_A"], ["NO2_A1"])
    with pytest.raises(ValueError, match="FR_A has no Reservoir Steps"):
        stepped_areas(CAPACITY, ("FR_A",))


def test_split_steps_are_equal_slices_of_the_total():
    steps = step_capacities(CAPACITY, ["AT_A", "FR_A", "NO2_A1"], [], STEPS, 2023)
    per_area = steps.groupby("Area")["Capacity"]
    assert per_area.sum().to_dict() == pytest.approx({"AT_A": 844.0, "FR_A": 12000.0, "NO2_A1": 1300.0})
    assert (per_area.nunique() == 1).all() and (per_area.count() == STEPS).all()


def test_kept_steps_count_pumped_as_step_one():
    steps = step_capacities(CAPACITY, [], ["NO2_A1"], STEPS, 2023)
    assert steps.groupby("Step")["Capacity"].sum().to_dict() == {1: 400.0, 2: 900.0}


def test_step_storage_takes_unsplit_value_else_keeps_the_volume():
    per_mw = pd.Series({("FR_A", SINGLE): 1000.0, ("AT_A", SINGLE): 276.0,
                        ("NO2_A1", PUMPED): 3000.0, ("NO2_A1", STEP.format(1)): 3000.0,
                        ("NO2_A1", STEP.format(2)): 4000.0})
    split = ["AT_A", "FR_A", "NO2_A1"]
    storage = step_storage(CAPACITY, per_mw, step_capacities(CAPACITY, split, [], STEPS, 2023), split, 2023)
    assert storage[("FR_A", STEP.format(3))] == 1000.0
    # AT's PMP_MC-01 had no storage of its own; its unsplit value is used
    assert storage[("AT_A", STEP.format(1))] == 276.0
    # NO2 has no unsplit value: its volume (400*3000 + 900*4000) is kept
    assert storage[("NO2_A1", STEP.format(7))] * 1300 == pytest.approx(400 * 3000 + 900 * 4000)


def test_gkfx_split_runs_in_every_year_and_is_idempotent():
    values = {("2023", "FR_A", SINGLE): 12000.0, ("2030", "FR_A", SINGLE): 13000.0,
              ("2023", "NO2_A1", PUMPED): 100.0, ("2023", "NO2_A1", STEP.format(1)): 300.0,
              ("2023", "NO2_A1", STEP.format(2)): 900.0}
    lines = gkfx_lines(["FR_A", "NO2_A1"], TECHNOLOGIES, STEPS)
    once = run_gams(lines, values)
    assert once[("2030", "FR_A", STEP.format(10))] == pytest.approx(1300.0)
    assert once[("2023", "NO2_A1", STEP.format(4))] == pytest.approx(130.0)
    assert ("2023", "FR_A", SINGLE) not in once and ("2023", "NO2_A1", PUMPED) not in once
    assert run_gams(lines, once) == pytest.approx(once)


def test_gkfx_split_leaves_out_technologies_the_data_lacks():
    lines = gkfx_lines(["FR_A"], [SINGLE] + [STEP.format(k) for k in range(1, STEPS + 1)], STEPS)
    assert not any(PUMPED in line for line in lines)


# %% ------------------------------- ###
###     3. Volume and Level Band     ###
### ------------------------------- ###


SEASONS = ["S01", "S02"]


def bounds(rows: dict[str, tuple[list, list]]) -> pd.DataFrame:
    """level_bounds-like table from {area: (HYRSMINVOL per season, HYRSMAXVOL per season)}."""
    data = {}
    for area, (low, high) in rows.items():
        data[(area, "HYRSMINVOL")] = low
        data[(area, "HYRSMAXVOL")] = high
    return pd.DataFrame(data, index=SEASONS).T.rename_axis(["Area", "Bound"])


def weekly(values: list[float]) -> pd.Series:
    return pd.Series(values, index=pd.date_range("2023-01-02", periods=len(values), freq="7D", tz="Europe/Brussels"))


VOLUME = pd.Series({"FR_A": 10e6, "ES_A": 10e6, "NO2_A1": 10e6, "TR_A": 10e6})
REGIONS = {"FR_A": "FR", "ES_A": "ES", "NO2_A1": "NO2", "TR_A": "TR"}
BOUNDS = bounds({"FR_A": ([0.05, 0.05], [0.95, 0.95]), "ES_A": ([0.05, 0.05], [0.95, 0.95]),
                 "NO2_A1": ([0.1, 0.3], [0.6, 0.9]), "TR_A": ([0.05, 0.05], [0.95, 0.95])})
FILLING = {"FR": weekly([2e6, 3.8e6]), "ES": weekly([5e6, 12e6]), "NO2": weekly([1e6, 2e6]), "TR": None}


def test_flat_regions_reach_the_observed_maximum_both_ways():
    table = fit_volumes(VOLUME, BOUNDS, REGIONS, FILLING)
    assert table.loc["FR", "Factor"] == pytest.approx(3.8e6 / 9.5e6)  # cut
    assert table.loc["ES", "Factor"] == pytest.approx(12e6 / 9.5e6)  # raised
    assert table.loc["NO2", "Factor"] == 1.0  # seasonal envelope
    assert table.loc["TR", "Factor"] == 1.0  # no data


def test_volume_fit_is_idempotent():
    table = fit_volumes(VOLUME, BOUNDS, REGIONS, FILLING, ("NO2",))
    fitted = VOLUME * pd.Series(REGIONS).map(table["Factor"])
    band = BOUNDS.copy()
    for area in table.loc["NO2", "Areas"].split():
        band.loc[(area, "HYRSMINVOL")] = table.loc["NO2", "Floor_share"]
        band.loc[(area, "HYRSMAXVOL")] = table.loc["NO2", "Top_share"]
    again = fit_volumes(fitted, band, REGIONS, FILLING, ("NO2",))
    assert again["Factor"].tolist() == pytest.approx([1.0] * 4)
    assert again.loc["NO2", "Floor_share"] == pytest.approx(table.loc["NO2", "Floor_share"])


def test_fitted_band_spans_the_observed_filling():
    row = fit_volumes(VOLUME, BOUNDS, REGIONS, FILLING, ("NO2",)).loc["NO2"]
    volume = row.Factor * 10e6
    assert row.Top_share == pytest.approx(0.9)
    assert row.Top_share * volume == pytest.approx(2e6)
    assert row.Floor_share * volume == pytest.approx(1e6)


def test_fit_band_needs_data():
    with pytest.raises(ValueError, match="TR can't be fitted"):
        fit_volumes(VOLUME, BOUNDS, REGIONS, FILLING, ("TR",))
    with pytest.raises(ValueError, match="no reservoir volume in XX"):
        fit_volumes(VOLUME, BOUNDS, REGIONS, FILLING, ("XX",))


# %% ------------------------------- ###
###     4. Costs and files           ###
### ------------------------------- ###


def test_equal_steps_get_their_band():
    curve = pd.Series(np.arange(10.0), index=range(10))
    voms = step_voms(curve, pd.Series([5.0] * 10, index=range(1, 11)), lowest_vom=1.0)
    assert voms.tolist() == pytest.approx(list(np.arange(10.0) + 1))


def test_zero_vom_is_written_as_eps():
    costs = pd.DataFrame({"Area": ["FR_A"], "Technology": [STEP.format(1)], "Region": ["FR"],
                          "Zone": ["FR"], "Curve": ["FR"], "VOM": [0.0]})
    assert "GOMVCOSTO('FR_A','GNR_RES_WTR_NOPMP_MC-01') = EPS;" in gomvcosto_lines(costs)


def test_hooks_are_appended_once(tmp_path):
    base = tmp_path / "base" / "data"
    base.mkdir(parents=True)
    (base / "GKFX.inc").write_text("TABLE GKFX1(AAA,GGG,YYY)\n;\n")
    assert ensure_hook(base, "GKFX", "base")
    assert not ensure_hook(base, "GKFX", "base")
    text = (base / "GKFX.inc").read_text()
    assert text.startswith("TABLE GKFX1") and text.count("GKFX_RESERVOIR.inc") == 2
    assert "'../../base/data/GKFX_RESERVOIR.inc'" in text
    with pytest.raises(FileNotFoundError):
        ensure_hook(base, "GOMVCOSTO", "base")


def test_scenario_without_own_file_includes_base(tmp_path):
    ensure_hook(tmp_path, "GOMVCOSTO", "backcast")
    lines = (tmp_path / "GOMVCOSTO.inc").read_text().splitlines()
    assert lines[0] == "$include '../../base/data/GOMVCOSTO.inc';"
    assert lines[-1] == "$if EXIST '../data/GOMVCOSTO_RESERVOIR.inc' $INCLUDE '../data/GOMVCOSTO_RESERVOIR.inc';"


# %% ------------------------------- ###
###     5. Config                    ###
### ------------------------------- ###


def test_config_paths_are_relative_to_the_config():
    config = ReservoirHydroConfig.from_raw(
        {"balmorel_path": "../..", "scenario": "backcast", "entsoe_path": "../entsoedata",
         "volume_years": "2021-2023", "fit_band": ["BG"]}, "/repo/backcast/weatheryear")
    assert config.balmorel_path == "/repo" and config.entsoe_path == "/repo/backcast/entsoedata"
    assert config.resolved_volume_years() == [2021, 2022, 2023]
    assert config.fit_band == ("BG",) and config.steps == 10


def test_config_rejects_unknown_keys_and_bad_years():
    base = {"balmorel_path": ".", "scenario": "base", "entsoe_path": "e"}
    with pytest.raises(ConfigValidationError, match="Unknown"):
        ReservoirHydroConfig.from_raw(base | {"seasonal": True})
    with pytest.raises(ConfigValidationError, match="backwards"):
        ReservoirHydroConfig.from_raw(base | {"volume_years": "2023-2021"})
    with pytest.raises(ConfigValidationError, match="scenario"):
        ReservoirHydroConfig.from_raw({"balmorel_path": ".", "entsoe_path": "e"})
