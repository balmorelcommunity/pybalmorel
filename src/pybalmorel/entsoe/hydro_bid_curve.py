"""
Hydro Bid Curve

Estimates the Hydro Bid Curve of reservoir hydro per bidding zone from one
year of ENTSO-E hourly generation and day-ahead prices (see CONTEXT.md), and
reads the weekly Reservoir Filling (ENTSO-E 16.1.D). Nothing here knows
Balmorel; pybalmorel.weatheryear.reservoir_hydro turns the curves into
Reservoir Steps (see ADR 0020).

Method
------
Within a week the water value is roughly constant. Around it, a reservoir
producer offers more water at higher prices, so within a week hydro output
and price rise together along the producer's bid curve. Per zone:

1. Hydro is 'Hydro Water Reservoir' where ENTSO-E reports it, else 'Hydro
   Run-of-river and pondage' (FI reports its regulated hydro there). Pumped
   storage is left out. Hours without hydro or price are dropped.
2. Utilisation u = hydro / K, where K is the 99.9th percentile of hourly
   output.
3. Within each week (Monday to Sunday, Brussels time), the hours' hydro
   outputs are paired with the prices by rank: the i-th lowest output with
   the i-th lowest price (comonotone pairing). If output rises with price,
   this gives the bid curve the week's hours trace out. It does so without
   the noise of hours in which something else (wind, cables, outages) moved
   the price. Where that assumption is weak, the pairing makes the curve
   steeper, hence the quality gate in 6.
4. Price is regressed on week fixed effects plus dummies for N equal bands
   of u. A band's coefficient is its price premium over the lowest band in
   the same week; the week effects absorb the water value. Bands with fewer
   than `min_hours` hours are left out.
5. The band premia are made non-decreasing by isotonic regression, weighted
   by hours. Bands that were left out are then filled: linearly between
   estimated bands, flat beyond them (no slope without data).
6. A zone passes if all three hold:
   - K >= `min_capacity`;
   - the median within-week rank correlation of hydro and price is
     >= `min_rank_corr`;
   - at least 3 bands are estimated.

The curve is in nominal EUR/MWh of the year, above the lowest band. Like the
rest of pybalmorel.entsoe it doesn't depend on pybalmorel.backcasting, so
converting it to the Price Year is left to the caller.

Created on 15.12.2026, from Balmorel's analysis/hydro_mc_curves.py
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""
#%% ------------------------------- ###
###        0. Script Settings       ###
### ------------------------------- ###

from pathlib import Path

import numpy as np
import pandas as pd

from . import (
    bidding_zone_translation,
    bidding_zones,
    fetch_annual_data,
    get_api_key,
    read_no_data_zones,
    region_to_entsoe_code,
    zone_eic_code,
    zone_to_region,
)
from .profile import _read_generation_csv, _read_series_csv, _zone_files

RESERVOIR = "Hydro Water Reservoir"
# Second spelling is from older entsoe-py versions
PONDAGE = ("Hydro Run-of-river and pondage", "Hydro Run-of-river and poundage")
BID_CURVE_QUERIES = ("generation", "day_ahead_prices")
FILLING_QUERY = "aggregate_water_reservoirs_and_hydro_storage"
TIME_ZONE = "Europe/Brussels"
# ENTSO-E publishes 16.1.D from 2015
FIRST_FILLING_YEAR = 2015


def all_zones() -> list[str]:
    """Every pybalmorel bidding zone, as Balmorel region names (e.g. NO2, FIN)."""
    return list(dict.fromkeys(zone_to_region(zone) for zone in bidding_zones))


def entsoe_area(region: str) -> str:
    """The ENTSO-E area to query a Balmorel region's Reservoir Filling for (DE4-S -> DE_LU)."""
    return region_to_entsoe_code(bidding_zone_translation.get(region, region))


#%% ------------------------------- ###
###       1. ENTSO-E data           ###
### ------------------------------- ###


def fetch_bid_curve_data(path: str | Path, year: int, zones: list[str]) -> None:
    """Download the generation and day-ahead price csv's of `zones` that are
    neither in `path` nor on its no-data list. Asks for the API key only if
    something is missing.

    Args:
        path (str | Path): Folder of the ENTSO-E csv's.
        year (int): The year.
        zones (list[str]): Zones as Balmorel region names.
    """
    path = Path(path)
    missing = {}
    for query in BID_CURVE_QUERIES:
        files = _zone_files(path, year, query)
        no_data = read_no_data_zones(path, year, query)
        missing[query] = [
            region_to_entsoe_code(zone)
            for zone in zones
            if zone_eic_code(zone) not in files and region_to_entsoe_code(zone) not in no_data
        ]
    if not any(missing.values()):
        return
    api_key = get_api_key()
    path.mkdir(parents=True, exist_ok=True)
    for query, codes in missing.items():
        if codes:
            print(f"Downloading {year} {query} for {', '.join(codes)}")
            fetch_annual_data(query, year, codes, path, api_key)


def fetch_reservoir_filling(path: str | Path, years: list[int], codes: list[str]) -> None:
    """Download the Reservoir Filling csv's of the ENTSO-E areas `codes` for
    `years` that are neither in `path` nor on its no-data list.

    Args:
        path (str | Path): Folder of the ENTSO-E csv's.
        years (list[int]): The years.
        codes (list[str]): ENTSO-E areas, e.g. from entsoe_area.
    """
    path = Path(path)
    api_key = None
    for year in years:
        no_data = read_no_data_zones(path, year, FILLING_QUERY)
        missing = [
            code for code in codes
            if code not in no_data and not (path / f"{year}_{code}_{FILLING_QUERY}.csv").exists()
        ]
        if missing:
            api_key = api_key or get_api_key()
            path.mkdir(parents=True, exist_ok=True)
            print(f"Downloading {year} reservoir filling for {', '.join(missing)}")
            fetch_annual_data(FILLING_QUERY, year, missing, path, api_key)


def reservoir_filling(path: str | Path, year: int, code: str) -> pd.Series | None:
    """Weekly Reservoir Filling (MWh) of ENTSO-E area `code` within `year`.

    ENTSO-E stamps the week at Monday 00:00 Brussels time (Sunday 23:00 in the
    csv's UTC), so the index is converted to Brussels time before anything
    takes its date or ISO week.

    Returns:
        pd.Series | None: The positive weekly values, None without data.
    """
    f = Path(path) / f"{year}_{code}_{FILLING_QUERY}.csv"
    if not f.exists():
        return None
    s = pd.read_csv(f, index_col=0).iloc[:, 0]
    s.index = pd.to_datetime(s.index, utc=True).tz_convert(TIME_ZONE)
    s = s[(s.index.year == year) & (s > 0)]
    return s if len(s) else None


def hydro_and_price(path: str | Path, year: int, zone: str) -> tuple[pd.DataFrame | None, str]:
    """Hourly hydro output (MW, column 'h') and day-ahead price (nominal
    EUR/MWh, column 'p') of `zone`, indexed by UTC time, on the hours that
    have both. Also returns the production type used as hydro: reservoir
    where reported, else run-of-river and pondage. Returns (None, reason)
    without data."""
    path = Path(path)
    eic = zone_eic_code(zone)
    generation = _zone_files(path, year, "generation").get(eic)
    prices = _zone_files(path, year, "day_ahead_prices").get(eic)
    if generation is None or prices is None:
        return None, "no generation or price file"

    g = _read_generation_csv(generation)
    if RESERVOIR in g:
        kind, hydro = "reservoir", g[RESERVOIR]
    elif pondage := [c for c in PONDAGE if c in g]:
        kind, hydro = "pondage", g[pondage].sum(axis=1, min_count=1)
    else:
        return None, "no reservoir or pondage hydro"
    df = pd.DataFrame({"h": hydro, "p": _read_series_csv(prices).reindex(g.index)}).dropna()
    return (df, kind) if len(df) else (None, "no hours with both")


def _week_of(index: pd.DatetimeIndex) -> np.ndarray:
    """Monday-start week (its first day, local time) of each UTC hour."""
    local = index.tz_convert(TIME_ZONE).tz_localize(None)
    return local.to_period("W-SUN").start_time.values


#%% ------------------------------- ###
###        2. Bid curve             ###
### ------------------------------- ###


def _comonotone(h: pd.Series, p: pd.Series, week: np.ndarray) -> pd.Series:
    """Hydro outputs re-paired with prices by rank within each week: each
    hour gets the output of the same rank in the week as its price."""
    paired = pd.Series(np.nan, index=h.index)
    for _, hours in pd.Series(np.arange(len(h))).groupby(week).groups.items():
        hours = np.asarray(hours)
        order = np.argsort(p.values[hours], kind="stable")
        paired.iloc[hours[order]] = np.sort(h.values[hours])
    return paired


def _band_premia(p: pd.Series, band: pd.Series, week: np.ndarray, bands: int,
                 min_hours: int) -> tuple[pd.Series, pd.Series]:
    """Price premium of each utilisation band over the lowest estimated band,
    with week fixed effects, and the hours per band. Bands with fewer than
    `min_hours` hours are NaN; their hours are left out."""
    hours = band.value_counts().reindex(range(bands), fill_value=0)
    estimated = hours.index[hours >= min_hours]
    premia = pd.Series(np.nan, index=range(bands))
    if len(estimated) == 0:
        return premia, hours
    premia[estimated[0]] = 0.0
    if len(estimated) == 1:
        return premia, hours

    keep = band.isin(estimated).values
    p, band, week = p[keep], band[keep], week[keep]
    dummies = pd.get_dummies(band).reindex(columns=estimated[1:], fill_value=0).astype(float)
    x = dummies - dummies.groupby(week).transform("mean")
    y = p - p.groupby(week).transform("mean")
    coef, *_ = np.linalg.lstsq(x.values, y.values, rcond=None)
    premia[estimated[1:]] = coef
    return premia, hours


def _isotonic(y: np.ndarray, w: np.ndarray) -> np.ndarray:
    """Weighted least-squares non-decreasing fit (pool adjacent violators)."""
    blocks = []  # [mean, weight, count]
    for yi, wi in zip(y, w):
        blocks.append([yi, wi, 1])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, w2, n2 = blocks.pop()
            m1, w1, n1 = blocks.pop()
            blocks.append([(m1 * w1 + m2 * w2) / (w1 + w2), w1 + w2, n1 + n2])
    return np.repeat([b[0] for b in blocks], [b[2] for b in blocks])


def _smooth(premia: pd.Series, hours: pd.Series) -> pd.Series:
    """Non-decreasing curve over all bands, starting at 0: isotonic over the
    estimated bands, linear between them, flat beyond them."""
    estimated = premia.dropna()
    curve = pd.Series(np.nan, index=premia.index)
    curve[estimated.index] = _isotonic(estimated.values, hours[estimated.index].values)
    curve = curve.interpolate(limit_area="inside").ffill().bfill()
    return curve - curve.iloc[0]


def _mean_step(premia: pd.Series) -> float:
    """Mean premium per band between the lowest and highest estimated band."""
    estimated = premia.dropna()
    if len(estimated) < 2:
        return np.nan
    return (estimated.iloc[-1] - estimated.iloc[0]) / (estimated.index[-1] - estimated.index[0])


def _band_of(h: pd.Series, capacity: float, bands: int) -> pd.Series:
    """The utilisation band (0 = lowest) of each output."""
    return np.clip((h / capacity * bands).astype(int), 0, bands - 1)


def bid_curve(df: pd.DataFrame, bands: int, min_hours: int,
              quantile: float = 0.999) -> tuple[pd.Series, dict]:
    """The Hydro Bid Curve of one zone, in nominal EUR/MWh above the lowest of
    `bands` equal utilisation bands, and its diagnostics.

    Args:
        df (pd.DataFrame): Output of hydro_and_price.
        bands (int): Number of equal utilisation bands.
        min_hours (int): Hours a band needs to be estimated.
        quantile (float, optional): Quantile of hourly output taken as capacity K.
    """
    week = _week_of(df.index)
    capacity = df.h.quantile(quantile)
    rank_corr = df.groupby(week).apply(lambda w: w.h.corr(w.p, method="spearman")).median()

    paired = _comonotone(df.h, df.p, week)
    premia, hours = _band_premia(df.p, _band_of(paired, capacity, bands), week, bands, min_hours)
    raw, _ = _band_premia(df.p, _band_of(df.h, capacity, bands), week, bands, min_hours)
    curve = _smooth(premia, hours)
    return curve, {
        "capacity_MW": capacity,
        "hours": len(df),
        "weeks": len(np.unique(week)),
        "rank_corr": rank_corr,
        "u_p01": (df.h / capacity).quantile(0.01),
        "u_median": (df.h / capacity).median(),
        "bands_estimated": int(premia.notna().sum()),
        "step_comonotone": _mean_step(premia),
        "step_raw": _mean_step(raw),
        "spread": curve.iloc[-1],
        "hours_per_band": " ".join(str(h) for h in hours.values),
    }


def hydro_bid_curves(path: str | Path, year: int, zones: list[str] | None = None, bands: int = 10,
                     min_hours: int = 50, min_capacity: float = 200.0,
                     min_rank_corr: float = 0.5) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Hydro Bid Curves of `zones` from the ENTSO-E data of `year` in `path`.

    Args:
        path (str | Path): Folder of the ENTSO-E csv's (see fetch_bid_curve_data).
        year (int): The year of the hours.
        zones (list[str] | None, optional): Zones as Balmorel region names; all by default.
        bands (int, optional): Number of equal utilisation bands.
        min_hours (int, optional): Hours a band needs to be estimated.
        min_capacity (float, optional): Hydro capacity K (MW) a zone needs to pass.
        min_rank_corr (float, optional): Median within-week rank correlation a zone needs to pass.

    Returns:
        tuple[pd.DataFrame, pd.DataFrame]:
            - the curves in nominal EUR/MWh of `year` above the lowest band,
              one row per zone and one column per band (0 = lowest
              utilisation);
            - per zone, its diagnostics and whether it passes the quality
              gate. Diagnostic prices are nominal EUR/MWh too.
    """
    curves, diagnostics = {}, {}
    for zone in zones or all_zones():
        df, kind = hydro_and_price(path, year, zone)
        if df is None:
            diagnostics[zone] = {"hydro": None, "passes": False, "reason": kind}
            continue
        if (capacity := df.h.quantile(0.999)) < min_capacity:
            diagnostics[zone] = {"hydro": kind, "capacity_MW": capacity, "passes": False,
                                 "reason": f"K < {min_capacity:g} MW"}
            continue
        curve, row = bid_curve(df, bands, min_hours)
        reasons = [
            reason
            for failed, reason in [
                (not row["rank_corr"] >= min_rank_corr, f"rank corr < {min_rank_corr:g}"),
                (row["bands_estimated"] < 3, "< 3 bands"),
            ]
            if failed
        ]
        diagnostics[zone] = {"hydro": kind, **row, "passes": not reasons,
                             "reason": "; ".join(reasons)}
        curves[zone] = curve
    curves = pd.DataFrame(curves).T.rename_axis("Zone")
    curves.columns.name = "Band"
    return curves, pd.DataFrame(diagnostics).T.rename_axis("Zone")
