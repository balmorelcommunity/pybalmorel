"""
Tests of the hydro-storage and generation-monthly comparisons (pybalmorel.backcasting.hydrostorage)
"""

import numpy as np
import pandas as pd
import pytest

from pybalmorel.backcasting.calendar import N_SEASONS, first_monday
from pybalmorel.backcasting.hydrostorage import (
    RESERVOIR_QUERY,
    load_observed_filling,
    monthly_generation,
    reservoir_inputs,
    reservoir_levels,
    reservoir_trajectory,
    weekly_release,
)
from pybalmorel.backcasting.thermal import ACRONYM_SCALE


def test_trajectory_without_spill_spanning_the_band_is_unique():
    # Fills 3 in weeks 1-2, empties it in weeks 3-4: spans the whole 1..4 band
    inflow = np.array([2.0, 2.0, 0.0, 0.0])
    release = np.array([0.5, 0.5, 1.5, 1.5])
    trajectory = reservoir_trajectory(inflow, release, np.ones(4), np.full(4, 4.0))

    assert trajectory.Level.tolist() == pytest.approx([1.0, 2.5, 4.0, 2.5, 1.0])
    assert (trajectory.High - trajectory.Low).abs().max() == pytest.approx(0.0)
    assert trajectory.Spill.iloc[:-1].sum() == pytest.approx(0.0)


def test_trajectory_without_spill_keeps_the_range_of_fitting_starts():
    inflow = np.array([1.0, 0.0])
    release = np.array([0.0, 1.0])
    trajectory = reservoir_trajectory(inflow, release, np.zeros(2), np.full(2, 10.0))

    # Starts from 0 to 9 fit; the level is drawn in the middle
    assert trajectory.Low.tolist() == pytest.approx([0.0, 1.0, 0.0])
    assert trajectory.High.tolist() == pytest.approx([9.0, 10.0, 9.0])
    assert trajectory.Level.tolist() == pytest.approx([4.5, 5.5, 4.5])


def test_trajectory_with_spill_spills_only_when_full_and_closes_the_cycle():
    inflow = np.array([3.0, 3.0, 0.0, 0.0])
    release = np.array([0.0, 0.0, 2.0, 2.0])
    trajectory = reservoir_trajectory(inflow, release, np.zeros(4), np.full(4, 5.0))

    assert trajectory.Spill.sum() == pytest.approx(2.0)
    assert trajectory.Level.iloc[-1] == pytest.approx(trajectory.Level.iloc[0])
    assert trajectory.Level.max() == pytest.approx(5.0)
    assert (trajectory.Level <= 5.0 + 1e-9).all()
    # Starting at 1, it is full in week 2 and spills 2 there, then ends at 1 again
    assert trajectory.Level.tolist() == pytest.approx([1.0, 4.0, 5.0, 3.0, 1.0])
    assert trajectory.Spill.iloc[:-1].tolist() == pytest.approx([0.0, 2.0, 0.0, 0.0])


def test_observed_filling_maps_brussels_stamps_to_week_starts(tmp_path):
    start = first_monday(2023)
    # Monday 00:00 Brussels: 23:00 UTC in winter, 22:00 UTC in summer
    stamps = [start - pd.Timedelta(hours=1), start + pd.Timedelta(weeks=1, hours=-1),
              start + pd.Timedelta(weeks=26, hours=-2), start + pd.Timedelta(weeks=27, hours=-2)]
    pd.DataFrame({"": stamps, "0": [100.0, 0.0, 300.0, 400.0]}).to_csv(
        tmp_path / f"2023_10Y1001A1001A44P_{RESERVOIR_QUERY}.csv", index=False
    )
    observed = load_observed_filling(tmp_path, 2023)

    assert observed.index.tolist() == ["SE1"]
    assert observed.columns[-1] == f"S{N_SEASONS + 1}"
    row = observed.loc["SE1"]
    assert row["S01"] == 100.0
    assert np.isnan(row["S02"])  # zero reads as missing
    assert row["S27"] == 300.0 and row["S28"] == 400.0


def test_weekly_release_scales_sampled_weeks():
    times = [f"T{t:03d}" for t in range(1, 25)]
    generation = pd.DataFrame({
        "Area": "A", "Season": "S01", "Time": times * 2,
        "Technology": ["HYDRO-RESERVOIRS"] * 24 + ["WIND-ON"] * 24, "Value": 1.0,
    })
    release = weekly_release(generation)

    assert release.Release.tolist() == pytest.approx([24 * 7.0])


def test_reservoir_inputs_and_levels():
    ghyrs, gcnd = 3 * ACRONYM_SCALE, 4 * ACRONYM_SCALE
    names = {ghyrs: "GHYRS", gcnd: "GCND"}
    gdata = pd.DataFrame({"G": ["RES", "CND"], "GDATASET": "GDTYPE", "Value": [ghyrs, gcnd]})
    gkfx = pd.DataFrame({"Y": "2023", "AAA": ["A1", "A1"], "G": ["RES", "CND"], "Value": [100.0, 500.0]})
    seasons = [f"S{k:02d}" for k in range(1, N_SEASONS + 1)]
    wtrrsflh = pd.DataFrame({"AAA": ["A1"], "Value": [520.0]})
    wtrrsvar = pd.DataFrame({"AAA": "A1", "SSS": seasons, "Value": 1.0})
    hyrsmaxvol = pd.DataFrame({"AAA": ["A1"], "G": ["RES"], "Value": [10.0]})
    hyrsdata = pd.DataFrame({"AAA": "A1", "SET": ["HYRSMINVOL"] * N_SEASONS + ["HYRSMAXVOL"] * N_SEASONS,
                             "SSS": seasons * 2, "Value": [0.1] * N_SEASONS + [0.9] * N_SEASONS})
    rrraaa = pd.DataFrame({"RRR": ["FIN"], "AAA": ["A1"]})
    inputs = reservoir_inputs(gkfx, gdata, names, wtrrsflh, wtrrsvar, hyrsmaxvol, hyrsdata, rrraaa, 2023)

    # 520 FLH x 100 MW spread evenly over 52 weeks; volume 100 MW x 10 h
    assert inputs.Inflow.tolist() == pytest.approx([1000.0] * N_SEASONS)
    assert inputs.Lower.iloc[0] == pytest.approx(100.0) and inputs.Upper.iloc[0] == pytest.approx(900.0)

    release = pd.DataFrame({"Area": "A1", "Season": seasons, "Release": 1000.0})
    levels = reservoir_levels(inputs, release)
    assert levels.Region.unique().tolist() == ["FI"]  # canonical name of FIN
    assert len(levels) == N_SEASONS + 1
    assert levels.Level.tolist() == pytest.approx([500.0] * (N_SEASONS + 1))


def test_monthly_generation_sums_utc_months_in_twh():
    generation = pd.DataFrame({
        "Region": "DK1", "Technology": "Wind",
        "Time": ["2023-01-31 23:00:00+00:00", "2023-02-01 00:00:00+00:00"],
        "ENTSOE": [1e6, 2e6], "BALMOREL": [3e6, 4e6],
    })
    monthly = monthly_generation(generation)

    assert monthly.Month.tolist() == [1, 2]
    assert monthly.ENTSOE.tolist() == pytest.approx([1.0, 2.0])
    assert monthly.BALMOREL.tolist() == pytest.approx([3.0, 4.0])
