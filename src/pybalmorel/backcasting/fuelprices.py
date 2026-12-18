"""
Fuel Prices

Convert collected historical fuel price series (Balmorel's
backcast/historicalprices/) into Balmorel's season/term-resolved
FUELPRICE(YYY,AAA,FFF,SSS,TTT) input (see the Balmorel repo's
docs/adr/0001-fuelprice-season-term-resolution.md).

Only NATGAS and COAL are converted here - CO2 belongs to TAX_CO2_ST (see
co2tax.py), and oil is not covered yet. Prices are expressed in the
backcast Price Year (see pricelevel.py) and mapped onto the UTC Backcast
Calendar (see calendar.py).

Created on 13.08.2026
@author: Claude, Anthropic
         Mathias Berg Rosendal, PostDoc at DTU Wind and Energy Systems
"""
# ------------------------------- #
#        0. Script Settings       #
# ------------------------------- #

import re
from pathlib import Path

import pandas as pd

from ..classes import IncFile
from .calendar import daily_to_backcast_grid
from .pricelevel import PRICE_YEAR, to_price_year
from .scenariochecks import check_balopt_option, check_hardcoded_fuelprices

# ------------------------------- #
#          1. Loading             #
# ------------------------------- #

GAS_MWH_TO_GJ = 3.6  # 1 MWh = 3.6 GJ
COAL_LHV_GJ_PER_TONNE = 30.2  # bituminous coal, engineeringtoolbox.com


def _clean_numeric(series: pd.Series) -> pd.Series:
    """Strip thousands separators/quotes from a numeric-looking string column."""
    return pd.to_numeric(
        series.astype(str).str.replace(",", "").str.replace('"', ""), errors="coerce"
    )


def load_ttf_gas_prices(csv_path: str | Path, year: int) -> pd.Series:
    """Load daily TTF natural gas prices, converted to nominal EUR/GJ.

    Args:
        csv_path (str | Path): Path to the Yahoo Finance TTF=F export
            (columns include 'Date' with no year, e.g. 'Dec 30', and 'Adj Close'
            in EUR/MWh).
        year (int): Calendar year the file covers, used to complete 'Date'.

    Returns:
        pd.Series: Daily nominal price in EUR/GJ, indexed by calendar date.
    """
    # Volume has unquoted thousands separators (e.g. "1,119"), so a plain
    # pd.read_csv mis-tokenizes those rows - split each line to the header's
    # field count instead, lumping any extra commas into the unused last field.
    lines = [line for line in Path(csv_path).read_text().splitlines() if line.strip()]
    header = lines[0].split(",")
    rows = [line.split(",", maxsplit=len(header) - 1) for line in lines[1:]]
    df = pd.DataFrame(rows, columns=header)

    dates = pd.to_datetime(df["Date"] + f" {year}", format="%b %d %Y")
    prices_per_mwh = _clean_numeric(df["Adj Close"])
    series = pd.Series((prices_per_mwh / GAS_MWH_TO_GJ).to_numpy(), index=dates)
    return series.dropna().sort_index()


def load_rotterdam_coal_prices(
    csv_path: str | Path,
    lhv_gj_per_tonne: float = COAL_LHV_GJ_PER_TONNE,
) -> pd.Series:
    """Load daily Rotterdam coal futures prices, converted to nominal USD/GJ.

    Args:
        csv_path (str | Path): Path to the investing.com Rotterdam Coal Futures
            export (columns include 'Date' as MM/DD/YYYY and 'Price' in USD/t).
        lhv_gj_per_tonne (float, optional): Lower heating value used to convert
            USD/t to USD/GJ. Defaults to 30.2 (bituminous coal).

    Returns:
        pd.Series: Daily nominal price in USD/GJ, indexed by calendar date.
    """
    df = pd.read_csv(csv_path)
    dates = pd.to_datetime(df["Date"], format="%m/%d/%Y")
    prices_per_tonne_usd = _clean_numeric(df["Price"])
    prices_per_gj = prices_per_tonne_usd / lhv_gj_per_tonne
    series = pd.Series(prices_per_gj.to_numpy(), index=dates)
    return series.dropna().sort_index()


TTF_CSV_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Adj Close", "Volume"]


def split_yahoo_ttf_html(
    html_path: str | Path, output_dir: str | Path
) -> list[Path]:
    """Split a saved Yahoo Finance TTF=F history page into natural_gas_TTF_<year>.csv files.

    Yahoo Finance only offers its CSV download to paying users, but a saved
    copy of https://finance.yahoo.com/quote/TTF%3DF/history/ (any date range,
    e.g. several years) holds the same table. Each calendar year in it is
    written as one CSV in the format load_ttf_gas_prices reads: 'Date' without
    the year (e.g. 'Dec 30') and Volume without thousands separators.

    Args:
        html_path (str | Path): The saved Yahoo Finance history page (.html).
        output_dir (str | Path): Folder to write natural_gas_TTF_<year>.csv to,
            typically Balmorel's backcast/historicalprices/. Existing files are
            overwritten.

    Returns:
        list[Path]: The written CSV files, one per year.
    """
    html = Path(html_path).read_text()
    # Price rows are the only <tr>s with exactly seven plain-text cells -
    # dividend/split rows use a colspan cell and are skipped
    rows = re.findall(r"<tr[^>]*>((?:\s*<td[^>]*>[^<]*</td>){7})\s*</tr>", html)
    if not rows:
        raise Exception(f"No 7-column price rows found in '{html_path}'")
    df = pd.DataFrame(
        [re.findall(r">([^<]*)</td>", row) for row in rows], columns=TTF_CSV_COLUMNS
    )

    dates = pd.to_datetime(df["Date"], format="%b %d, %Y")
    df["Date"] = dates.dt.strftime("%b ") + dates.dt.day.astype(str)
    df["Volume"] = df["Volume"].str.replace(",", "")

    output_dir = Path(output_dir)
    written = []
    for year, year_df in df.groupby(dates.dt.year):
        csv_path = output_dir / f"natural_gas_TTF_{year}.csv"
        year_df.to_csv(csv_path, index=False)
        written.append(csv_path)
    return written


# ------------------------------- #
#  2. FUELPRICE_SERIES.inc        #
# ------------------------------- #

SERIES_FILE = "FUELPRICE_SERIES.inc"
SERIES_HOOK = f"$if EXIST '../data/{SERIES_FILE}' $INCLUDE '../data/{SERIES_FILE}';"


def write_fuelprice_override(
    fuel_grids: dict[str, pd.DataFrame],
    year: int,
    scenario_data_path: str | Path,
) -> IncFile:
    """Write FUELPRICE_SERIES.inc with the (S,T)-resolved prices of the Series Fuels.

    The file holds only the series; the annual prices of every other fuel
    come from whatever the scenario's FUELPRICE.inc already includes, which
    ensure_series_include then makes include this file at its end (see
    docs/adr/0001 in the Balmorel repo). Requires
    FUELPRICE_DOL=YYY_AAA_FFF_SSS_TTT to be set in the scenario's balopt.opt
    (not done here), and FUELPRICE_CONSTANT.inc (see
    write_fuelprice_constant_override) to list every other fuel, or the model
    densely populates IFUELPRICE for every fuel in FFF.

    Args:
        fuel_grids (dict[str, pd.DataFrame]): {FFF fuel name: (S,T) grid},
            e.g. {'NATGAS': ..., 'COAL': ...} as returned by daily_to_backcast_grid.
        year (int): The backcast year these prices apply to.
        scenario_data_path (str | Path): The scenario's 'data' folder.

    Returns:
        IncFile: The saved IncFile instance.
    """
    body_parts = []
    assignments = []
    for fuel, grid in fuel_grids.items():
        table_name = f"FUELPRICE_ST_{fuel}"
        body_parts.append(
            f"TABLE {table_name}(SSS,TTT) 'Historical {fuel} price, backcast {year} (EUR{PRICE_YEAR}/GJ)'\n"
        )
        body_parts.append(grid.to_string())
        body_parts.append("\n;\n\n")
        assignments.append(
            f"FUELPRICE('{year}',AAA,'{fuel}',SSS,TTT) = {table_name}(SSS,TTT);\n"
        )

    inc_file = IncFile(
        prefix=(
            "* Historical (S,T)-resolved fuel prices from backcast/historicalprices\n"
            "* (see docs/adr/0001-fuelprice-season-term-resolution.md) - generated, do not hand-edit\n\n"
        ),
        body="".join(body_parts) + "".join(assignments),
        suffix="",
        name="FUELPRICE_SERIES",
        path=str(scenario_data_path),
    )
    inc_file.save()

    return inc_file


def ensure_series_include(scenario_data_path: str | Path) -> bool:
    """Make the scenario's FUELPRICE.inc include FUELPRICE_SERIES.inc at its end.

    The scenario's FUELPRICE.inc replaces base's, so it must keep providing
    the annual prices: a scenario without one gets a FUELPRICE.inc that
    includes base's and then the series. An existing one only gets the
    `$if EXIST` include appended, whatever else it does (a scenario's own
    choice of annual prices stays its own). A FUELPRICE.inc that still holds
    the series tables itself (written by an earlier pybalmorel) is refused,
    since the tables would be declared twice.

    Args:
        scenario_data_path (str | Path): The scenario's 'data' folder.

    Returns:
        bool: Whether FUELPRICE.inc was changed.
    """
    target = Path(scenario_data_path) / "FUELPRICE.inc"
    if not target.exists():
        target.write_text(
            "$include '../../base/data/FUELPRICE.inc';\n\n"
            "* Historical (S,T)-resolved prices of the Series Fuels (pybalmorel backcasting fuelprices)\n"
            f"{SERIES_HOOK}\n"
        )
        return True

    text = target.read_text()
    if SERIES_HOOK in text:
        return False
    if re.search(r"^\s*TABLE\s+FUELPRICE_ST_", text, flags=re.M | re.I):
        raise ValueError(
            f"{target} still holds the series tables, written by an earlier pybalmorel. They now go to "
            f"{SERIES_FILE}: delete them from {target.name}, keeping what provides the annual prices, "
            "and run again."
        )
    target.write_text(
        text + ("" if text.endswith("\n") else "\n")
        + "\n* Historical (S,T)-resolved prices of the Series Fuels (pybalmorel backcasting fuelprices)\n"
        + f"{SERIES_HOOK}\n"
    )
    return True


def write_fuelprice_constant_override(
    resolved_fuels: list[str], scenario_data_path: str | Path
) -> IncFile:
    """Write FUELPRICE_CONSTANT.inc flagging every fuel except resolved_fuels as annual-only.

    Keeps IFUELPRICE's dense (S,T) broadcast limited to the fuels that actually
    have historical daily data - required for FUELPRICE_DOL=YYY_AAA_FFF_SSS_TTT
    to be affordable (see docs/adr/0001, 'FUELPRICE_CONSTANT' section).

    Args:
        resolved_fuels (list[str]): FFF fuel names with real (S,T) data, e.g.
            ['NATGAS', 'COAL'] - excluded from the constant set.
        scenario_data_path (str | Path): The scenario's 'data' folder.

    Returns:
        IncFile: The saved IncFile instance.
    """
    body = "FUELPRICE_CONSTANT(FFF) = YES;\n" + "".join(
        f"FUELPRICE_CONSTANT('{fuel}') = NO;\n" for fuel in resolved_fuels
    )

    inc_file = IncFile(
        prefix=(
            "* Fuels with historical (S,T)-resolved prices are excluded here so\n"
            "* IFUELPRICE is only densely populated for them - generated, do not hand-edit\n\n"
        ),
        body=body,
        suffix="",
        name="FUELPRICE_CONSTANT",
        path=str(scenario_data_path),
    )
    inc_file.save()

    return inc_file


def generate_fuelprice_overrides(
    historicalprices_path: str | Path,
    year: int,
    balmorel_scenario_path: str | Path,
) -> None:
    """Convert backcast/historicalprices/ into FUELPRICE_SERIES.inc + FUELPRICE_CONSTANT.inc,
    and make the scenario's FUELPRICE.inc include the former.

    Only NATGAS and COAL get real (S,T)-resolved prices - CO2 belongs to
    TAX_CO2_ST (see co2tax.py), and oil is not covered yet. Every other fuel is
    flagged constant (see docs/adr/0001 in the Balmorel repo). Prices are
    converted to the Price Year with the bundled HICP and EUR/USD tables.

    Warns (without changing anything) if the scenario's balopt.opt doesn't set
    FUELPRICE_DOL=YYY_AAA_FFF_SSS_TTT, or if HYDROGEN_FUELPRICE.inc hardcodes
    NATGAS/COAL prices - in both cases Balmorel would ignore this override.

    Args:
        historicalprices_path (str | Path): Path to backcast/historicalprices/.
        year (int): The Backcast Year.
        balmorel_scenario_path (str | Path): The scenario folder (e.g. .../backcast).
    """
    historicalprices_path = Path(historicalprices_path)

    gas_prices = load_ttf_gas_prices(
        historicalprices_path / f"natural_gas_TTF_{year}.csv", year
    )
    coal_prices = load_rotterdam_coal_prices(
        historicalprices_path / "Rotterdam Coal Futures Historical Data.csv"
    )

    fuel_grids = {
        "NATGAS": to_price_year(daily_to_backcast_grid(gas_prices, year), year),
        "COAL": to_price_year(
            daily_to_backcast_grid(coal_prices, year), year, currency="USD"
        ),
    }

    scenario_data_path = Path(balmorel_scenario_path) / "data"
    ensure_series_include(scenario_data_path)
    write_fuelprice_override(fuel_grids, year, scenario_data_path)
    write_fuelprice_constant_override(list(fuel_grids), scenario_data_path)

    check_balopt_option(balmorel_scenario_path, "FUELPRICE_DOL", "YYY_AAA_FFF_SSS_TTT")
    check_hardcoded_fuelprices(balmorel_scenario_path, list(fuel_grids))
