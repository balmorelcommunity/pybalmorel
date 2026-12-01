"""
IAMC Reader

The only part of the IAMC conversion that knows Balmorel symbol and column
names. It reads MainResults into one long table of what each unit does, which
the GAMS-free conversion in convert.py turns into IAMC Variables.

Created on 23.11.2026
@author: Claude, Anthropic
         Mathias Berg Rosendal, PostDoc at DTU Wind and Energy Systems
"""
#%% ------------------------------- ###
###        0. Script Settings       ###
### ------------------------------- ###

import copy
from pathlib import Path
from typing import TYPE_CHECKING
import gams.transfer as gt
import pandas as pd

if TYPE_CHECKING:
    from ..classes import MainResults

# Columns of the long table, by the column names MainResults.get_result gives
long_columns = {
    "Scenario": "scenario",
    "Year": "year",
    "Country": "country",
    "Area": "area",
    "Generation": "unit_name",
    "Technology": "tech_type",
    "Fuel": "fuel",
    "Commodity": "commodity",
    "Category": "demand_category",
    "To": "to_area",
    "Unit": "value_unit",
    "Value": "value",
}
# Columns only some quantities have, '' for the others
extra_columns = ["to_country", "stated_unit", "from_process", "to_process", "flow"]

# The symbols each quantity is read from, the commodity they are of if they don't say, whether
# every scenario must have them, and column renames before long_columns applies. Electricity
# and hydrogen demand and transmission are per region, so their rows have no area. Emissions and
# captured CO2 are per unit but not per commodity; their unit is fixed, as results don't always
# state it right, and the units they may state for it are listed. Fuel input is per unit too; it
# is not reported, but gives the electricity that heat units outside district heating use, and
# derives captured CO2 where the results don't give it. The CO2 tax units pay (ECO_G_YCRAG's
# GENERATION_CO2_TAX) is per unit too; with their emissions it gives the carbon price. 'columns'
# names a symbol's columns where pybalmorel has no format for it, and 'keep' the rows read.
quantity_symbols = [
    {"quantity": "capacity", "symbol": "G_CAP_YCRAF", "commodity": None, "required": True, "renames": {}},
    {"quantity": "output", "symbol": "PRO_YCRAGF", "commodity": None, "required": True, "renames": {}},
    {"quantity": "demand", "symbol": "EL_DEMAND_YCR", "commodity": "ELECTRICITY", "required": False, "renames": {}},
    {"quantity": "demand", "symbol": "H_DEMAND_YCRA", "commodity": "HEAT", "required": False, "renames": {}},
    {"quantity": "demand", "symbol": "H2_DEMAND_YCR", "commodity": "HYDROGEN", "required": False, "renames": {}},
    {"quantity": "exchange", "symbol": "X_FLOW_YCR", "commodity": "ELECTRICITY", "required": False,
     "renames": {"To": "To region"}},
    {"quantity": "exchange", "symbol": "XH_FLOW_YCA", "commodity": "HEAT", "required": False,
     "renames": {"From": "Area"}},
    {"quantity": "exchange", "symbol": "XH2_FLOW_YCR", "commodity": "HYDROGEN", "required": False,
     "renames": {"To": "To region"}},
    {"quantity": "emissions", "symbol": "EMI_YCRAG", "commodity": None, "required": False, "renames": {},
     "unit": "kt CO2", "unit_aliases": {"kton", "kt"}},
    {"quantity": "captured", "symbol": "CC_YCRAG", "commodity": None, "required": False, "renames": {},
     "unit": "kt CO2", "unit_aliases": {"kton", "kt"}},
    {"quantity": "input", "symbol": "F_CONS_YCRA", "commodity": None, "required": False, "renames": {},
     "unit": "TWh", "unit_aliases": {"TWh"}},
    {"quantity": "tax", "symbol": "ECO_G_YCRAG", "commodity": None, "required": False, "renames": {},
     "columns": ["Year", "Country", "Region", "Area", "Generation", "Fuel", "Technology", "Cost category", "Cost",
                 "Unit", "Value"],
     "keep": {"Cost": "GENERATION_CO2_TAX"}, "unit": "Mmoney", "unit_aliases": {"Mmoney"}},
]
# The symbols prices are read from, the commodity they are the price of, the column that says
# where in a country each price holds, and the symbol of the demand there, whose annual sum
# weighs the price when a country has several. Balmorel's AVERAGE price is the mean of the
# hourly marginal prices over the year, not weighted by consumption.
price_symbols = [
    {"symbol": "EL_PRICE_YCR", "commodity": "ELECTRICITY", "place": "Region", "demand": "EL_DEMAND_YCR"},
    {"symbol": "H2_PRICE_YCR", "commodity": "HYDROGEN", "place": "Region", "demand": "H2_DEMAND_YCR"},
    {"symbol": "H_PRICE_YCRA", "commodity": "HEAT", "place": "Area", "demand": "H_DEMAND_YCRA"},
]
price_category = "AVERAGE"
# Demand categories the results give with the opposite sign of Balmorel's balances, by commodity.
# The balances of electricity and heat (QEEQ, QHEQ) count -VFLOWBUFFER as OptiFlow's demand, but
# the output code of Balmorel versions linked to OptiFlow (OUTPUT_SUMMARY.inc) gives ENDO_OPTIFLOW
# as +VFLOWBUFFER, OptiFlow's net supply. Hydrogen's (VFLOWSOURCE) has the same sign in both.
opposite_sign_categories = {"ELECTRICITY": {"ENDO_OPTIFLOW"}, "HEAT": {"ENDO_OPTIFLOW"}}
# The G_CAP_YCRAF category of the capacity Balmorel has invested in up to a year, whose rises
# give capacity additions
invested_category = "ENDOGENOUS"
price_unit = "money/MWh"
price_unit_aliases = {"Money_per_MWh"}
# OptiFlow's flows between processes, and the result file names next to a MainResults file
optiflow_symbol = "VFLOW_Opti_C"
optiflow_columns = {"Y": "year", "CCC": "country", "IPROCFROM": "from_process", "IPROCTO": "to_process",
                    "FLOW": "flow", "value": "value"}
optiflow_prefix = "Optiflow_"
# The symbols of a scenario's Input Data (its compiled '<scenario>_input_data.gdx') that split
# exogenous demand by Demand User, in MWh, with the symbol of the same demand in the results and
# the column there that says where it is. Their domains are year, place and Demand User.
input_data_symbols = [
    {"symbol": "DE", "commodity": "ELECTRICITY", "place": "Region", "results": "EL_DEMAND_YCR"},
    {"symbol": "DH", "commodity": "HEAT", "place": "Area", "results": "H_DEMAND_YCRA"},
]
input_data_columns = ["year", "place", "demand_user", "value"]
# From the MWh of Input Data to the TWh of results
input_data_factor = 1e-6
# The technology data of Input Data that New-Plant Parameters and Investment are read from (ADR
# 0021): each unit's GDATA, by the GDATASET entries kept here; the area's own investment cost
# (GINVCOST, which overrides GDINVCOST0 where nonzero) and efficiency rate (GEFFRATE, which scales
# GDFE), which not every version of Balmorel has; and the investment cost of transmission lines
# (XINVCOST, per year, sending and receiving region), with the results' transmission capacity it
# applies to. Investment costs are in Mmoney/MW, XINVCOST in money/MW.
technology_symbol = "GDATA"
technology_columns = {"GDINVCOST0": "investment_cost", "GDFE": "efficiency", "GDCB": "power_heat_ratio",
                      "GDLIFETIME": "lifetime", "GDSTOHUNLD": "storage_hours"}
area_symbols = {"GINVCOST": "investment_cost", "GEFFRATE": "efficiency_rate"}
line_symbol = "XINVCOST"
line_results_symbol = "X_CAP_YCR"
line_cost_factor = 1e-6
technology_unit = "Mmoney/MW"
# The demand category of the results that the Demand Users of Input Data add up to, and those
# that some versions of Balmorel's output code give part of it in instead: EXO_TRANS, the demand
# of the transport add-on's Demand Users (TRANS_TRAINS, TRANS_BUS, TRANS_EV)
exogenous_category = "EXOGENOUS"
exogenous_apart = ["EXO_TRANS"]
# Columns naming where something is, whose country the Country column gives
place_columns = ["Region", "Area", "From"]
# Columns that give the Balmorel region of a row, and of where exchange goes, when the Reader
# keeps regions (by_region); 'From' is the sending region of electricity and hydrogen exchange
region_columns = {"Region": "balmorel_region", "From": "balmorel_region", "To region": "to_balmorel_region"}


#%% ------------------------------- ###
###          1. Long Table          ###
### ------------------------------- ###

def read_mainresults(results: "MainResults",
                     optiflow: dict[str, str | Path | None] | None = None,
                     by_region: bool = False,
                     scenarios: str | list[str] | None = None) -> pd.DataFrame:
    """Read the long table of what each unit and area does from MainResults.

    Capacity rows keep G_CAP_YCRAF's category ('demand_category'): exogenous, endogenous
    (invested_category) and (negative) decommissioning, which sum to the net capacity. Demand (EL_DEMAND_YCR and H2_DEMAND_YCR per region, H_DEMAND_YCRA
    per area) and exchange (X_FLOW_YCR and XH2_FLOW_YCR, electricity and hydrogen transmission
    between regions; XH_FLOW_YCA, heat transmission from 'area' to 'to_area') are read where the
    results have them; demand categories of opposite_sign_categories are taken with the opposite
    sign of the results. Exchange rows say which country they go to. Emissions (EMI_YCRAG),
    captured CO2 (CC_YCRAG), fuel input (F_CONS_YCRA) and CO2 tax (ECO_G_YCRAG) are per unit, with
    no commodity. Prices (EL_PRICE_YCR, H2_PRICE_YCR, H_PRICE_YCRA) are per region or area, with
    the commodity's annual demand there as weight. Where a scenario was linked to OptiFlow,
    OptiFlow's flows between processes (VFLOW_Opti_C) are read too.

    Args:
        results (MainResults): The loaded result files.
        optiflow (dict[str, str | Path | None] | None, optional): OptiFlow result file per
            scenario; None for a scenario without OptiFlow. Scenarios not listed use
            'Optiflow_<MainResults file>' next to their MainResults file, if it exists.
            Defaults to None.
        by_region (bool, optional): Keep the Balmorel region of each row ('balmorel_region'),
            and of where electricity and hydrogen exchange goes ('to_balmorel_region'), instead
            of summing over the regions of a country. Prices and OptiFlow's flows have none.
            Defaults to False.
        scenarios (str | list[str] | None, optional): Read only these scenarios, e.g. the one a
            plot shows. OptiFlow results given for the others are left unread. Defaults to None,
            all scenarios.

    Returns:
        pd.DataFrame: One row per scenario, year, country, area, unit, fuel, commodity, demand
            category, receiving area and country, and quantity, with the columns of long_columns,
            extra_columns and 'quantity' ('capacity', 'output', 'demand', 'exchange',
            'emissions', 'captured', 'input', 'tax', 'price' or 'flow'). Columns a quantity
            doesn't have are ''. 'stated_unit' is the unit the results state where it isn't one
            the Reader expects. Price rows are one per region or area, so a country can have
            several with the same columns; their 'weight' is the demand they hold for, NaN for
            the other quantities.
    """
    optiflow = optiflow or {}
    unknown = [scenario for scenario in optiflow if scenario not in results.sc]
    if unknown:
        raise Exception(f"OptiFlow results are given for scenarios {unknown}, which the results don't have "
                        f"({results.sc}).")
    if scenarios is not None:
        results = select_scenarios(results, [scenarios] if isinstance(scenarios, str) else scenarios)
        optiflow = {scenario: source for scenario, source in optiflow.items() if scenario in results.sc}

    tables = []
    # Country of each region and area, for where exchange goes
    countries = {}
    for spec in quantity_symbols:
        symbol = spec["symbol"]
        if not spec["required"] and not any(has_symbol(results, scenario, symbol) for scenario in results.sc):
            continue
        table = results.get_result(symbol, cols=spec.get("columns"))
        if table.empty:
            if spec["required"]:
                raise Exception(f"No scenario has '{symbol}', which IAMC {spec['quantity']} is read from.")
            continue
        for column, kept in spec.get("keep", {}).items():
            table = table[table[column].astype(str) == kept]
        if spec["quantity"] == "demand":
            table = correct_sign(table, spec["commodity"])

        for column in place_columns:
            if column in table.columns:
                pairs = table[[column, "Country"]].drop_duplicates().astype(str)
                countries.update(zip(pairs[column], pairs["Country"]))
        to_country = table["To"].astype(str).map(countries).fillna("") if "To" in table.columns else ""

        table = table.rename(columns=spec["renames"]).rename(columns=long_columns)
        if by_region:
            table = table.rename(columns=region_columns)
        if spec["commodity"] is not None:
            table["commodity"] = spec["commodity"]
        kept = list(long_columns.values()) + (list(dict.fromkeys(region_columns.values())) if by_region else [])
        for column in kept:
            if column not in table.columns:
                table[column] = ""
        table = table[kept].assign(to_country=to_country, stated_unit="")
        if "unit" in spec:
            stated = table["value_unit"].astype(str)
            table["stated_unit"] = stated.where(~stated.isin(spec["unit_aliases"]), "")
            table["value_unit"] = spec["unit"]
        keys = [column for column in table.columns if column != "value"]
        # Sums transmission between regions of the same two countries
        table = table.groupby(keys, as_index=False, observed=True)["value"].sum()
        table["quantity"] = spec["quantity"]
        tables.append(table)

    prices = read_prices(results)
    if not prices.empty:
        tables.append(prices)
    flows = read_optiflow(results, optiflow)
    if not flows.empty:
        tables.append(flows)
    long = pd.concat(tables, ignore_index=True)
    columns = list(long_columns.values()) + extra_columns
    if by_region:
        columns += list(dict.fromkeys(region_columns.values()))
    for column in columns:
        if column not in long.columns:
            long[column] = ""
        if column != "value":
            long[column] = long[column].fillna("")
    long["year"] = long["year"].astype(int)
    return long


def correct_sign(demand: pd.DataFrame, commodity: str, category: str = "Category",
                 value: str = "Value") -> pd.DataFrame:
    """Give the demand categories the results have with the wrong sign the sign of Balmorel's balances.

    Args:
        demand (pd.DataFrame): Demand of one commodity, such as MainResults.get_result gives it.
        commodity (str): The commodity it is demand of, in capitals.
        category (str, optional): The column of demand categories. Defaults to 'Category'.
        value (str, optional): The column of values. Defaults to 'Value'.

    Returns:
        pd.DataFrame: The demand, with the values of the categories that opposite_sign_categories
            lists for the commodity negated.
    """
    wrong = demand[category].astype(str).isin(opposite_sign_categories.get(commodity, set()))
    return demand.assign(**{value: demand[value].where(~wrong, -demand[value])})


def select_scenarios(results: "MainResults", scenarios: list[str]) -> "MainResults":
    """Narrow the loaded results to some of their scenarios.

    Args:
        results (MainResults): The loaded result files.
        scenarios (list[str]): The scenarios to keep, by name.

    Returns:
        MainResults: A shallow copy that has only these scenarios, in the order of results.sc,
            and shares their loaded files.
    """
    missing = [scenario for scenario in scenarios if scenario not in results.sc]
    if missing:
        raise Exception(f"The results have no scenarios {missing}; they have {list(results.sc)}.")
    kept = [index for index, scenario in enumerate(results.sc) if scenario in scenarios]
    selected = copy.copy(results)
    selected.sc = [results.sc[index] for index in kept]
    selected.files = [results.files[index] for index in kept]
    selected.paths = [results.paths[index] for index in kept]
    selected.db = {scenario: results.db[scenario] for scenario in selected.sc}
    return selected


def read_prices(results: "MainResults") -> pd.DataFrame:
    """Read Balmorel's average prices per region or area, with the demand they hold for.

    Args:
        results (MainResults): The loaded result files.

    Returns:
        pd.DataFrame: Rows of quantity 'price' with scenario, year, country, area ('' for prices
            per region), commodity, value_unit, stated_unit, value and weight (the commodity's
            annual demand at the same place, summed over demand categories with the signs of
            correct_sign, 0 if negative or none); no rows if no scenario has prices.
    """
    tables = []
    for spec in price_symbols:
        if not any(has_symbol(results, scenario, spec["symbol"]) for scenario in results.sc):
            continue
        prices = results.get_result(spec["symbol"])
        if prices.empty:
            continue
        place = ["Scenario", "Year", "Country", spec["place"]]
        prices = prices[prices["Category"].astype(str) == price_category].astype({column: str for column in place})

        weights = pd.DataFrame({column: pd.Series(dtype=str) for column in place})
        if any(has_symbol(results, scenario, spec["demand"]) for scenario in results.sc):
            demand = results.get_result(spec["demand"])
            if not demand.empty:
                demand = correct_sign(demand, spec["commodity"])
                weights = demand.astype({column: str for column in place}).groupby(place, as_index=False)["Value"].sum()
        weights = weights.rename(columns={"Value": "weight"})
        prices = prices.merge(weights, on=place, how="left")

        stated = prices["Unit"].astype(str)
        tables.append(pd.DataFrame({
            "scenario": prices["Scenario"],
            "year": prices["Year"],
            "country": prices["Country"],
            "area": prices[spec["place"]] if spec["place"] == "Area" else "",
            "commodity": spec["commodity"],
            "value_unit": price_unit,
            "stated_unit": stated.where(~stated.isin(price_unit_aliases), ""),
            "value": prices["Value"],
            "weight": prices.get("weight", pd.Series(0.0, index=prices.index)).fillna(0.0).clip(lower=0.0),
            "quantity": "price",
        }))
    return pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()


def read_optiflow(results: "MainResults", optiflow: dict[str, str | Path | None]) -> pd.DataFrame:
    """Read OptiFlow's flows between processes for the scenarios linked to it.

    Args:
        results (MainResults): The loaded result files.
        optiflow (dict[str, str | Path | None]): OptiFlow result file per scenario, as in
            read_mainresults, for scenarios the results have.

    Returns:
        pd.DataFrame: Rows of quantity 'flow' with scenario, year, country, from_process,
            to_process, flow and value, without zero flows; no rows if no scenario has OptiFlow
            results.
    """
    tables = []
    for scenario, path, file in zip(results.sc, results.paths, results.files):
        if scenario in optiflow:
            source = optiflow[scenario]
            if source is None:
                continue
            source = Path(source)
            if not source.exists():
                raise Exception(f"No OptiFlow results at '{source}' for scenario {scenario}.")
        else:
            source = Path(path) / f"{optiflow_prefix}{file}"
            if not source.exists():
                continue

        container = gt.Container(system_directory=getattr(results, "_gams_system_directory", None))
        try:
            container.read(str(source.absolute()), symbols=[optiflow_symbol])
        except Exception as error:
            raise Exception(f"Could not read {optiflow_symbol} from the OptiFlow results '{source}': {error}")
        flows = container[optiflow_symbol].records
        if flows is None or flows.empty:
            continue
        flows = flows.set_axis(list(optiflow_columns), axis=1).rename(columns=optiflow_columns)
        flows = flows.astype({column: str for column in flows.columns if column != "value"})
        flows = flows[flows["value"] != 0].assign(scenario=scenario, quantity="flow", value_unit="")
        tables.append(flows)
    return pd.concat(tables, ignore_index=True) if tables else pd.DataFrame()


#%% ------------------------------- ###
###          2. Input Data          ###
### ------------------------------- ###

def read_input_data(results: "MainResults",
                    input_data: str | Path | dict[str, str | Path | None],
                    scenarios: str | list[str] | None = None) -> pd.DataFrame:
    """Read the exogenous demand of each Demand User from Input Data, next to the results'
    exogenous demand at the same place.

    Electricity demand (DE) is per region and Demand User, heat demand (DH) per area and
    Demand User. Only places and years the scenario's results have demand for are kept.

    Args:
        results (MainResults): The loaded result files.
        input_data (str | Path | dict[str, str | Path | None]): The Input Data GDX of every
            scenario, or one per scenario; None, or a scenario not listed, for none.
        scenarios (str | list[str] | None, optional): Read only these scenarios. Defaults to
            None, all scenarios.

    Returns:
        pd.DataFrame: One row per scenario, year, place and Demand User, with scenario, year,
            country, balmorel_region, area ('' for electricity), commodity, demand_category
            (exogenous_category), demand_user, value (the user's demand), results (the results'
            exogenous demand at the place and year, on every row of it: their demand in
            exogenous_category and in exogenous_apart), results_apart (the part of results in
            exogenous_apart) and value_unit ('TWh').
            A place the results have demand for and the Input Data has no users at gets one
            row with demand_user '' and value 0; users at a place without exogenous demand in
            the results have results 0. No rows if no scenario has Input Data.
    """
    results, sources = input_data_sources(results, input_data, scenarios)

    # Symbols read per file, as scenarios often share one
    read = {}
    for source in dict.fromkeys(sources.values()):
        symbols = [spec["symbol"] for spec in input_data_symbols]
        container = read_input_file(results, source, symbols)
        read[source] = {}
        for symbol in symbols:
            records = container[symbol].records
            if records is None or records.empty:
                records = pd.DataFrame({column: pd.Series(dtype=float if column == "value" else str)
                                        for column in input_data_columns})
            records = records.set_axis(input_data_columns, axis=1)
            read[source][symbol] = records.astype({column: str for column in input_data_columns if column != "value"})

    tables = []
    for spec in input_data_symbols:
        if not sources or not any(has_symbol(results, scenario, spec["results"]) for scenario in sources):
            continue
        demand = results.get_result(spec["results"])
        if demand.empty:
            continue
        place = spec["place"]
        where = ["Country", "Region"] + (["Area"] if place == "Area" else [])
        demand = demand.astype({column: str for column in ["Scenario", "Year", "Category"] + where})
        for scenario, source in sources.items():
            of_scenario = demand[demand["Scenario"] == scenario]
            if of_scenario.empty:
                continue
            places = of_scenario[where].drop_duplicates(place)
            exogenous = of_scenario[of_scenario["Category"].isin([exogenous_category] + exogenous_apart)]
            exogenous = exogenous.assign(apart=exogenous["Value"].where(exogenous["Category"].isin(exogenous_apart), 0.0))
            exogenous = (exogenous.groupby(["Year", place], as_index=False)[["Value", "apart"]].sum()
                         .rename(columns={"Year": "year", place: "place", "Value": "results", "apart": "results_apart"}))
            users = read[source][spec["symbol"]]
            users = users[users["year"].isin(set(of_scenario["Year"])) & users["place"].isin(set(places[place]))]
            users = users.assign(value=users["value"] * input_data_factor)
            table = users.merge(exogenous, on=["year", "place"], how="outer")
            table = table.merge(places.rename(columns={place: "place"}), on="place", how="left")
            tables.append(pd.DataFrame({
                "scenario": scenario,
                "year": table["year"].astype(int),
                "country": table["Country"],
                "balmorel_region": table["Region"] if place == "Area" else table["place"],
                "area": table["place"] if place == "Area" else "",
                "commodity": spec["commodity"],
                "demand_category": exogenous_category,
                "demand_user": table["demand_user"].fillna(""),
                "value": table["value"].fillna(0.0),
                "results": table["results"].fillna(0.0),
                "results_apart": table["results_apart"].fillna(0.0),
                "value_unit": "TWh",
            }))
    if not tables:
        return pd.DataFrame()
    return pd.concat(tables, ignore_index=True)


def read_technology_data(results: "MainResults",
                         input_data: str | Path | dict[str, str | Path | None],
                         scenarios: str | list[str] | None = None) -> dict[str, pd.DataFrame]:
    """Read the technology data of units and transmission lines from Input Data.

    Investment costs are in Mmoney/MW (technology_unit): per MW of the unit's capacity in
    GDATA, which for hydrogen units is their fuel input, and per MW of transmission capacity.

    Args:
        results (MainResults): The loaded result files.
        input_data (str | Path | dict[str, str | Path | None]): The Input Data GDX of every
            scenario, or one per scenario; None, or a scenario not listed, for none.
        scenarios (str | list[str] | None, optional): Read only these scenarios. Defaults to
            None, all scenarios.

    Returns:
        dict[str, pd.DataFrame]: Tables of the scenarios with Input Data, without rows if none
            has any:
            'units', one row per scenario and unit of GDATA, with scenario, unit_name and the
            columns of technology_columns' values, NaN where GDATA has no value (which GAMS
            reads as 0).
            'areas', one row per scenario, area and unit that GINVCOST or GEFFRATE gives a
            value for, with scenario, area, unit_name, investment_cost and efficiency_rate (NaN
            where the symbol has none or the file lacks it).
            'lines', the results' transmission capacity (X_CAP_YCR) per sending and receiving
            region, with scenario, year, country (of the sending region), balmorel_region,
            to_balmorel_region, demand_category, value_unit, value and cost (XINVCOST in the
            year, NaN where it has none).
            'files', one row per scenario with scenario and file, the Input Data read for it.
    """
    results, sources = input_data_sources(results, input_data, scenarios)

    units, areas, costs = {}, {}, {}
    for source in dict.fromkeys(sources.values()):
        container = read_input_file(results, source, [technology_symbol], list(area_symbols) + [line_symbol])

        records = container[technology_symbol].records
        if records is None:
            records = pd.DataFrame({"unit_name": pd.Series(dtype=str), "dataset": pd.Series(dtype=str),
                                    "value": pd.Series(dtype=float)})
        records = records.set_axis(["unit_name", "dataset", "value"], axis=1).astype({"unit_name": str, "dataset": str})
        records = records[records["dataset"].isin(technology_columns)]
        table = records.pivot(index="unit_name", columns="dataset", values="value")
        units[source] = (table.reindex(columns=list(technology_columns)).rename(columns=technology_columns)
                         .rename_axis(index="unit_name", columns=None).reset_index())

        given = []
        for symbol, column in area_symbols.items():
            records = container[symbol].records if symbol in container.data else None
            if records is None or records.empty:
                continue
            records = records.set_axis(["area", "unit_name", column], axis=1).astype({"area": str, "unit_name": str})
            given.append(records.set_index(["area", "unit_name"]))
        table = pd.concat(given, axis=1).reset_index() if given else pd.DataFrame(columns=["area", "unit_name"])
        areas[source] = table.reindex(columns=["area", "unit_name"] + list(area_symbols.values()))

        records = container[line_symbol].records if line_symbol in container.data else None
        if records is None:
            records = pd.DataFrame({column: pd.Series(dtype=str) for column in ["year", "balmorel_region",
                                                                                "to_balmorel_region"]})
            records["cost"] = pd.Series(dtype=float)
        records = records.set_axis(["year", "balmorel_region", "to_balmorel_region", "cost"], axis=1)
        records = records.astype({"year": str, "balmorel_region": str, "to_balmorel_region": str})
        costs[source] = records.astype({"year": int}).assign(cost=records["cost"] * line_cost_factor)

    lines = []
    if sources and any(has_symbol(results, scenario, line_results_symbol) for scenario in sources):
        capacity = results.get_result(line_results_symbol)
        if not capacity.empty:
            capacity = capacity.rename(columns={"Scenario": "scenario", "Year": "year", "Country": "country",
                                                "From": "balmorel_region", "To": "to_balmorel_region",
                                                "Category": "demand_category", "Unit": "value_unit", "Value": "value"})
            capacity = capacity.astype({column: str for column in capacity.columns if column != "value"})
            capacity = capacity.astype({"year": int})
            for scenario, source in sources.items():
                of_scenario = capacity[capacity["scenario"] == scenario]
                if not of_scenario.empty:
                    lines.append(of_scenario.merge(costs[source], on=["year", "balmorel_region", "to_balmorel_region"],
                                                   how="left"))
    return {
        "units": stack([units[source].assign(scenario=scenario) for scenario, source in sources.items()],
                       ["scenario", "unit_name"], list(technology_columns.values())),
        "areas": stack([areas[source].assign(scenario=scenario) for scenario, source in sources.items()],
                       ["scenario", "area", "unit_name"], list(area_symbols.values())),
        "lines": stack(lines, ["scenario", "year", "country", "balmorel_region", "to_balmorel_region",
                               "demand_category", "value_unit"], ["value", "cost"]),
        "files": pd.DataFrame({"scenario": list(sources), "file": [str(source) for source in sources.values()]}),
    }


def input_data_sources(results: "MainResults",
                       input_data: str | Path | dict[str, str | Path | None],
                       scenarios: str | list[str] | None = None) -> tuple["MainResults", dict[str, Path]]:
    """Find the Input Data file of each scenario and check that it exists.

    Args:
        results (MainResults): The loaded result files.
        input_data (str | Path | dict[str, str | Path | None]): The Input Data GDX of every
            scenario, or one per scenario; None, or a scenario not listed, for none.
        scenarios (str | list[str] | None, optional): Only these scenarios. Defaults to None,
            all scenarios.

    Returns:
        tuple[MainResults, dict[str, Path]]: The results, narrowed to scenarios if given, and
            the Input Data file of each of their scenarios that has one.
    """
    if isinstance(input_data, dict):
        unknown = [scenario for scenario in input_data if scenario not in results.sc]
        if unknown:
            raise Exception(f"Input Data is given for scenarios {unknown}, which the results don't have "
                            f"({results.sc}).")
    if scenarios is not None:
        results = select_scenarios(results, [scenarios] if isinstance(scenarios, str) else scenarios)
    sources = {scenario: input_data.get(scenario) if isinstance(input_data, dict) else input_data
               for scenario in results.sc}
    sources = {scenario: Path(source) for scenario, source in sources.items() if source is not None}
    for source in dict.fromkeys(sources.values()):
        if not source.exists():
            scenarios_of = [scenario for scenario, path in sources.items() if path == source]
            raise Exception(f"No Input Data at '{source}' for scenarios {scenarios_of}.")
    return results, sources


def read_input_file(results: "MainResults", source: Path, symbols: list[str],
                    optional: list[str] | None = None) -> gt.Container:
    """Read symbols from one Input Data file.

    Args:
        results (MainResults): The loaded result files, whose GAMS system directory is used.
        source (Path): The Input Data GDX.
        symbols (list[str]): The symbols to read, which the file must have.
        optional (list[str] | None, optional): Symbols to read too where the file has them.
            Defaults to None.

    Returns:
        gt.Container: The symbols read.
    """
    system_directory = getattr(results, "_gams_system_directory", None)
    try:
        if optional:
            listing = gt.Container(system_directory=system_directory)
            listing.read(str(source.absolute()), records=False)
            symbols = symbols + [symbol for symbol in optional if symbol in listing.data]
        container = gt.Container(system_directory=system_directory)
        container.read(str(source.absolute()), symbols=symbols)
    except Exception as error:
        raise Exception(f"Could not read {symbols} from the Input Data '{source}': {error}")
    return container


#%% ------------------------------- ###
###            3. Helpers           ###
### ------------------------------- ###

def has_symbol(results: "MainResults", scenario: str, symbol: str) -> bool:
    """Whether one scenario's result file has a symbol.

    Args:
        results (MainResults): The loaded result files.
        scenario (str): The scenario.
        symbol (str): The GAMS symbol, e.g. 'XH_FLOW_YCA'.

    Returns:
        bool: True if the file has the symbol, even if it is empty.
    """
    return any(item.name == symbol for item in results.db[scenario])


def stack(tables: list[pd.DataFrame], labels: list[str], numbers: list[str]) -> pd.DataFrame:
    """Stack tables into one with these columns, numbers as floats.

    Args:
        tables (list[pd.DataFrame]): The tables, which may lack some columns or rows.
        labels (list[str]): The columns of labels, first.
        numbers (list[str]): The columns of numbers.

    Returns:
        pd.DataFrame: The rows of all tables with only these columns; no rows if no table has
            any.
    """
    tables = [table for table in tables if not table.empty]
    if not tables:
        return pd.DataFrame({column: pd.Series(dtype=float if column in numbers else object)
                             for column in labels + numbers})
    stacked = pd.concat(tables, ignore_index=True).reindex(columns=labels + numbers)
    return stacked.astype({column: float for column in numbers})
