"""
GAMS-free tests of the IAMC conversion: the long table the Reader would give is
built by hand, and converted against a small Definitions Snapshot.

Created on 23.11.2026
@author: Claude, Anthropic
         Mathias Berg Rosendal, PostDoc at DTU Wind and Energy Systems
"""
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import pandas as pd
import pytest

from pybalmorel.backcasting import pricelevel
from pybalmorel.iamc import check_rules, convert, load_rules, write_iamc
from pybalmorel.iamc.convert import amounts, derive_ratios, money_factor
from pybalmorel.iamc.reader import correct_sign, read_prices
from pybalmorel.iamc.rules import definitions_dir

#%% ------------------------------- ###
###            Fixtures             ###
### ------------------------------- ###

capacity_names = [
    "Capacity|Electricity", "Capacity|Electricity|Gas", "Capacity|Electricity|Gas|w/ CCS",
    "Capacity|Electricity|Gas|w/o CCS", "Capacity|Electricity|Wind", "Capacity|Electricity|Wind|Onshore",
    "Capacity|Electricity|Wind|Offshore", "Capacity|Electricity|Other",
    "Capacity|Electricity|Non-Biomass Renewables",
]
generation_names = [
    "Secondary Energy|Electricity", "Secondary Energy|Electricity|Gas",
    "Secondary Energy|Electricity|Gas|w/ CCS", "Secondary Energy|Electricity|Gas|w/o CCS",
    "Secondary Energy|Electricity|Fossil", "Secondary Energy|Electricity|Fossil|w/ CCS",
    "Secondary Energy|Electricity|Fossil|w/o CCS", "Secondary Energy|Electricity|Wind",
    "Secondary Energy|Electricity|Wind|Onshore", "Secondary Energy|Electricity|Wind|Offshore",
    "Secondary Energy|Electricity|Other", "Secondary Energy|Electricity|Non-Biomass Renewables",
]
heat_capacity_names = ["Capacity|Heat", "Capacity|Heat|Gas"]
heat_names = [
    "Secondary Energy|Heat", "Secondary Energy|Heat|Gas", "Secondary Energy|Heat|Biomass",
    "Secondary Energy|Heat|Electricity", "Secondary Energy|Heat|Other", "Final Energy|Heat",
    "Final Energy|Industry|Heat", "Final Energy|Residential and Commercial|Heat",
]
hydrogen_capacity_names = ["Capacity|Hydrogen", "Capacity|Hydrogen|Electricity", "Capacity|Hydrogen|Gas",
                           "Capacity|Hydrogen|Gas|w/o CCS"]
hydrogen_names = [
    "Secondary Energy|Hydrogen", "Secondary Energy|Hydrogen|Electricity", "Secondary Energy|Hydrogen|Gas",
    "Secondary Energy|Hydrogen|Gas|w/o CCS", "Secondary Energy|Hydrogen|Fossil", "Final Energy|Hydrogen",
    "Trade|Secondary Energy|Hydrogen [Volume]", "Final Energy|Liquids", "Final Energy|Liquids|Hydrogen",
    "Final Energy|Transportation", "Final Energy|Transportation|Liquids", "Final Energy|Transportation|Liquids|Hydrogen",
    "Final Energy|Industry|Hydrogen",
]
carbon_names = [
    "Emissions|CO2|Energy|Supply|Electricity", "Emissions|CO2|Energy|Supply|Heat",
    "Emissions|CO2|Energy|Supply|Heat|Biomass", "Emissions|CO2|Energy|Supply|Heat|Gas",
    "Emissions|CO2|Energy|Supply|Heat|Fossil", "Emissions|CO2|Energy|Supply|Heat|Other",
    "Emissions|CO2|Energy|Supply|Hydrogen", "Emissions|CO2|Other Capture and Removal",
    "Carbon Capture|Energy|Supply|Electricity", "Carbon Capture|Energy|Supply|Electricity|Biomass",
    "Carbon Capture|Energy|Supply|Electricity|Fossil", "Carbon Capture|Energy|Supply|Heat",
    "Carbon Capture|Energy|Supply|Heat|Biomass", "Carbon Capture|Energy|Supply|Hydrogen",
    "Carbon Capture|Energy|Supply|Hydrogen|Fossil", "Carbon Capture|Direct Air Capture",
    "Carbon Removal|Geological Storage", "Carbon Removal|Geological Storage|Biomass",
    "Carbon Removal|Geological Storage|Direct Air Capture",
    "Emissions|CO2|Energy|Demand|Industry", "Emissions|CO2|Energy|Demand|Industry|Biomass",
    "Emissions|CO2|Energy|Demand|Residential and Commercial", "Carbon Capture|Energy|Demand|Industry",
    "Carbon Capture|Energy|Demand|Industry|Biomass", "Carbon Capture|Geological Storage",
    "Carbon Capture|Geological Storage|Biomass", "Carbon Capture|Geological Storage|Fossil",
    "Emissions|CO2|Energy|Demand|Bunkers|International Aviation",
    "Emissions|CO2|Energy|Demand|Bunkers|International Shipping",
]
bunker_names = ["Final Energy|Bunkers|Hydrogen"]
electricity_names = [
    "Final Energy|Electricity", "Trade|Secondary Energy|Electricity [Volume]", "Final Energy|Carbon Management",
    "Final Energy|Carbon Management|Electricity",
    "Final Energy|Carbon Management|Carbon Capture and Storage|Electricity", "Final Energy|Transportation|Electricity",
    "Final Energy|Residential and Commercial|Electricity", "Final Energy|Industry|Electricity",
]
primary_names = [
    "Primary Energy", "Primary Energy|Gas", "Primary Energy|Gas|Electricity",
    "Primary Energy|Gas|Electricity|w/ CCS", "Primary Energy|Gas|Electricity|w/o CCS", "Primary Energy|Gas|Hydrogen",
    "Primary Energy|Fossil", "Primary Energy|Fossil|Electricity", "Primary Energy|Fossil|Electricity|w/ CCS",
    "Primary Energy|Fossil|Electricity|w/o CCS", "Primary Energy|Fossil|Hydrogen", "Primary Energy|Biomass",
    "Primary Energy|Biomass|Electricity", "Primary Energy|Biomass|Heat", "Primary Energy|Wind",
    "Primary Energy|Nuclear", "Primary Energy|Geothermal", "Primary Energy|Non-Biomass Renewables",
    "Primary Energy|Other", "Primary Energy|Secondary Energy Trade", "Primary Energy|Gas|w/ CCS",
    "Primary Energy|Gas|w/o CCS", "Primary Energy|Fossil|w/ CCS", "Primary Energy|Fossil|w/o CCS",
    "Primary Energy|Biomass|w/o CCS", "Primary Energy|Biomass|Modern", "Primary Energy|Biomass|Modern|w/o CCS",
]
twh = 3.6e-3


@pytest.fixture
def definitions(tmp_path: Path) -> Path:
    """A small Definitions Snapshot with Denmark and Germany."""
    capacity = capacity_names + heat_capacity_names + hydrogen_capacity_names
    energy = generation_names + heat_names + hydrogen_names + bunker_names + electricity_names
    pd.DataFrame({
        "variable": capacity + energy + carbon_names,
        "unit": ["GW"] * len(capacity) + ["EJ/yr"] * len(energy) + ["Mt CO2/yr"] * len(carbon_names),
    }).to_csv(tmp_path / "variables.csv", index=False)
    pd.DataFrame({"region": ["Denmark", "Germany"], "iso3": ["DNK", "DEU"]}).to_csv(
        tmp_path / "regions.csv", index=False)
    return tmp_path


@pytest.fixture
def primary_definitions(definitions: Path) -> Path:
    """The small Definitions Snapshot with Primary Energy variables. It has 'Primary Energy|Gas'
    with children but no 'Primary Energy|Gas|Heat', and no Solar."""
    variables = pd.read_csv(definitions / "variables.csv")
    primary = pd.DataFrame({"variable": primary_names, "unit": "EJ/yr"})
    pd.concat((variables, primary)).to_csv(definitions / "variables.csv", index=False)
    return definitions


@pytest.fixture
def price_definitions(definitions: Path) -> Path:
    """The small Definitions Snapshot with prices, in USD_2010 as the common definitions have them."""
    variables = pd.read_csv(definitions / "variables.csv")
    prices = pd.DataFrame({
        "variable": ["Price|Secondary Energy|Electricity", "Price|Secondary Energy|Hydrogen",
                     "Price|Secondary Energy|Heat", "Price|Carbon"],
        "unit": ["USD_2010/GJ"] * 3 + ["USD_2010/t CO2"],
    })
    pd.concat((variables, prices)).to_csv(definitions / "variables.csv", index=False)
    return definitions


@pytest.fixture
def total_definitions(definitions: Path) -> Path:
    """The small Definitions Snapshot with Final Energy and Emissions|CO2, and the variables
    between them and their stems."""
    variables = pd.read_csv(definitions / "variables.csv")
    totals = pd.DataFrame({
        "variable": ["Final Energy", "Final Energy|Bunkers", "Emissions|CO2", "Emissions|CO2|Energy",
                     "Emissions|CO2|Energy|Supply", "Emissions|CO2|Energy|Demand", "Emissions|CO2|Energy|Demand|Bunkers"],
        "unit": ["EJ/yr"] * 2 + ["Mt CO2/yr"] * 5,
    })
    pd.concat((variables, totals)).to_csv(definitions / "variables.csv", index=False)
    return definitions


def unit_rows(scenario: str, year: int, country: str, unit_name: str, tech_type: str, fuel: str,
              capacity: float | None, output: float | None, commodity: str = "ELECTRICITY",
              area: str | None = None) -> list[dict]:
    """Long-table rows for one unit's capacity (GW) and output (TWh), in area '<country>_A' by default."""
    rows = []
    for quantity, value, value_unit in (("capacity", capacity, "GW"), ("output", output, "TWh")):
        if value is not None:
            rows.append({
                "scenario": scenario, "year": year, "country": country, "area": area or f"{country}_A",
                "unit_name": unit_name, "tech_type": tech_type, "fuel": fuel, "commodity": commodity,
                "quantity": quantity, "value_unit": value_unit, "value": value,
            })
    return rows


def demand_row(year: int, area: str, category: str, value: float, commodity: str = "HEAT",
               country: str = "DENMARK") -> dict:
    """A long-table row of demand (TWh) in scenario S1, of Danish heat by default."""
    return {"scenario": "S1", "year": year, "country": country, "area": area, "unit_name": "", "tech_type": "",
            "fuel": "", "commodity": commodity, "demand_category": category, "quantity": "demand",
            "value_unit": "TWh", "value": value}


def exchange_row(year: int, from_area: str, to_area: str, value: float) -> dict:
    """A long-table row of Danish heat transmission (TWh) in scenario S1."""
    return {"scenario": "S1", "year": year, "country": "DENMARK", "area": from_area, "to_area": to_area,
            "unit_name": "", "tech_type": "", "fuel": "", "commodity": "HEAT", "quantity": "exchange",
            "value_unit": "TWh", "value": value}


@pytest.fixture
def long() -> pd.DataFrame:
    """Danish units in 2030 and 2050, and one unit in a country without an ISO3 code."""
    rows = []
    for year in (2030, 2050):
        rows += unit_rows("S1", year, "DENMARK", "GNR_CC_NGAS", "CONDENSING", "NATGAS", 2, 10)
        rows += unit_rows("S1", year, "DENMARK", "GNR_CC_NGASCCS", "CONDENSING", "NATGAS", 1, 5)
        rows += unit_rows("S1", year, "DENMARK", "GNR_WT_ON", "WIND-ON", "WIND", 3, 6)
        rows += unit_rows("S1", year, "DENMARK", "GNR_WT_OFF", "WIND-OFF", "WIND", 4, 12)
        rows += unit_rows("S1", year, "DENMARK", "GNR_ESTO", "INTRASEASONAL-ELECT-STORAGE", "ELECTRIC", 1, 2)
        rows += unit_rows("S1", year, "DENMARK", "GNR_BACKUP_ELECTRICITY", "CONDENSING", "NATGAS", 100, 1)
        rows += unit_rows("S1", year, "DENMARK", "GNR_CC_MYSTERY", "CONDENSING", "MYSTERYFUEL", None, 1)
        rows += unit_rows("S1", year, "DENMARK", "GNR_BO_NGAS", "BOILERS", "NATGAS", 1, 3, commodity="HEAT")
        rows += unit_rows("S1", year, "ATLANTIS", "GNR_WT_ON", "WIND-ON", "WIND", 1, 1)
    # Gas capacity is fully decommissioned in 2050
    gone = [row for row in rows if row["unit_name"] == "GNR_CC_NGAS" and row["year"] == 2050]
    for row in gone:
        row["value"] = 0.0 if row["quantity"] == "output" else 1e-16
    return pd.DataFrame(rows)


@pytest.fixture
def heat_long(long: pd.DataFrame) -> pd.DataFrame:
    """The units of `long`, with heat in a district heating area (DENMARK_A, the gas boiler's),
    two industry areas and an individual one, in 2030:

    - DK_IND-MT-DH makes 8 TWh with wood chips and sends 4 to DK_IND-LT-DH, which has no units
      and sends 3.5 into district heating, getting 0.5 back: 3 net from the wood chips.
    - District heating sends 1 net to DK_IND-HT-DH, and 5 to another district heating area.
    - District heating's storage gives 0.5, which is not output.
    - District heating balances: its 6 TWh go to demand, storage, the OptiFlow add-on, losses
      and DK_IND-HT-DH; in 2050 its gas boiler's 3 TWh go to demand.
    - Demand in a category the rules don't know (ENDO_UNKNOWN) is left out.
    """
    year = 2030
    rows = unit_rows("S1", year, "DENMARK", "GNR_BO_WOOD", "BOILERS", "WOODCHIPS", 2, 8, "HEAT", "DK_IND-MT-DH")
    rows += unit_rows("S1", year, "DENMARK", "GNR_HP", "HEATPUMP", "ELECTRIC", 1, 2, "HEAT", "DK_IDVU-SPACEHEAT")
    rows += unit_rows("S1", year, "DENMARK", "GNR_HSTO", "INTRASEASONAL-HEAT-STORAGE", "HEAT", 1, 0.5, "HEAT")
    rows += [
        demand_row(year, "DENMARK_A", "EXOGENOUS", 4),
        demand_row(year, "DENMARK_A", "ENDO_INTRASTO", 0.1),
        demand_row(year, "DENMARK_A", "ENDO_OPTIFLOW", 0.2),
        demand_row(year, "DENMARK_A", "TRANS_LOSSES", 0.7),
        demand_row(year, "DENMARK_A", "ENDO_UNKNOWN", 0.3),
        demand_row(2050, "DENMARK_A", "EXOGENOUS", 3),
        demand_row(year, "DK_IND-MT-DH", "EXOGENOUS", 4),
        exchange_row(year, "DK_IND-MT-DH", "DK_IND-LT-DH", 4),
        exchange_row(year, "DK_IND-LT-DH", "DENMARK_A", 3.5),
        exchange_row(year, "DENMARK_A", "DK_IND-LT-DH", 0.5),
        exchange_row(year, "DENMARK_A", "DK_IND-HT-DH", 1),
        exchange_row(year, "DENMARK_A", "DENMARK_B", 5),
    ]
    return pd.concat((long, pd.DataFrame(rows)), ignore_index=True)


def transmission_row(from_country: str, to_country: str, value: float, commodity: str = "HYDROGEN") -> dict:
    """A long-table row of transmission (TWh) in scenario S1 in 2030, between regions, of
    hydrogen by default."""
    return {"scenario": "S1", "year": 2030, "country": from_country, "area": "", "to_area": "",
            "to_country": to_country, "unit_name": "", "tech_type": "", "fuel": "", "commodity": commodity,
            "quantity": "exchange", "value_unit": "TWh", "value": value}


@pytest.fixture
def hydrogen_long() -> pd.DataFrame:
    """Hydrogen in Denmark and Germany in 2030, which balances in both:

    - Denmark makes 10 TWh with an electrolyser and 4 with a steam reformer, imports 3 with an
      import unit, and its storage gives 1, which is not output. It sends 6 to Germany, gets 1
      back, and sends 2 between its own regions: net exports 6 - 1 - 3 = 2. Its 12 go to
      exogenous demand (9), fuel cells (2), distribution losses and storage.
    - Germany makes 2 TWh with an electrolyser in an industry area and gets 5 net from Denmark.
      Its 7 go to exogenous demand (6), transport (0.5) and transmission losses.

    The electrolysers take in 1.25 TWh of electricity per TWh of hydrogen. Their capacity, 2 and
    1 GW, is that of the hydrogen they make, as for every unit.
    """
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_ELYS", "ELECTROLYZER", "ELECTRIC", 2, 10, "HYDROGEN")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_SMR", "STEAMREFORMING", "NATGAS", 1, 4, "HYDROGEN")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_H2STO", "H2-STORAGE", "HYDROGEN", 1, 1, "HYDROGEN")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_H2_IMPORT", "ELECTROLYZER", "IMPORT_H2", 5, 3, "HYDROGEN")
    rows += unit_rows("S1", 2030, "GERMANY", "GNR_ELYS", "ELECTROLYZER", "ELECTRIC", 1, 2, "HYDROGEN",
                      area="DE4-W_IND-HT-NODH")
    rows += [
        transmission_row("DENMARK", "GERMANY", 6),
        transmission_row("GERMANY", "DENMARK", 1),
        transmission_row("DENMARK", "DENMARK", 2),
        demand_row(2030, "", "EXOGENOUS", 9, "HYDROGEN"),
        demand_row(2030, "", "ENDO_FUELCELL", 2, "HYDROGEN"),
        demand_row(2030, "", "DIST_LOSSES", 0.5, "HYDROGEN"),
        demand_row(2030, "", "ENDO_INTERSTO", 0.5, "HYDROGEN"),
        demand_row(2030, "", "EXOGENOUS", 6, "HYDROGEN", "GERMANY"),
        demand_row(2030, "", "ENDO_OTHERTRANS", 0.5, "HYDROGEN", "GERMANY"),
        demand_row(2030, "", "TRANS_LOSSES", 0.5, "HYDROGEN", "GERMANY"),
        input_row("GNR_ELYS", "ELECTROLYZER", "ELECTRIC", 12.5),
        input_row("GNR_ELYS", "ELECTROLYZER", "ELECTRIC", 2.5, country="GERMANY", area="DE4-W_IND-HT-NODH"),
        input_row("GNR_SMR", "STEAMREFORMING", "NATGAS", 4 / 0.7),
    ]
    return pd.DataFrame(rows)


@pytest.fixture
def electricity_long() -> pd.DataFrame:
    """Electricity in Denmark and Germany in 2030, which balances in both:

    - Denmark makes 30 TWh, sends 5 to Germany and gets 1 back: net exports 4. Its 26 go to
      exogenous demand (15), electric vehicles (2), heat units (5), an electrolyser (2.5),
      carbon capture (1) and distribution losses (0.5).
    - Of the 5 heat units take in, a heat pump in an individual area takes 3, whose heat isn't
      reported, so they are final; an electric boiler in district heating takes 2, whose heat is.
      The electrolyser, in an industry area, takes 2.5 for 2 TWh of hydrogen, which is reported.
    - Germany makes 6 TWh and gets 4 net from Denmark. Its 10 go to exogenous demand (8) and
      the OptiFlow add-on (2).
    """
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_CC_NGAS", "CONDENSING", "NATGAS", 5, 20)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_WT_ON", "WIND-ON", "WIND", 4, 10)
    rows += unit_rows("S1", 2030, "GERMANY", "GNR_WT_ON", "WIND-ON", "WIND", 3, 6)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_HP", "HEATPUMP", "ELECTRIC", 1, 9, "HEAT", "DK_IDVU-SPACEHEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_EB", "ELECT-TO-HEAT", "ELECTRIC", 1, 2, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_ELYS", "ELECTROLYZER", "ELECTRIC", 0.5, 2, "HYDROGEN",
                      area="DK_IND-HT-NODH")
    rows += [
        input_row("GNR_HP", "HEATPUMP", "ELECTRIC", 3, area="DK_IDVU-SPACEHEAT"),
        input_row("GNR_EB", "ELECT-TO-HEAT", "ELECTRIC", 2),
        input_row("GNR_ELYS", "ELECTROLYZER", "ELECTRIC", 2.5, area="DK_IND-HT-NODH"),
        transmission_row("DENMARK", "GERMANY", 5, "ELECTRICITY"),
        transmission_row("GERMANY", "DENMARK", 1, "ELECTRICITY"),
        demand_row(2030, "DENMARK_A", "EXOGENOUS", 2),
        demand_row(2030, "", "EXOGENOUS", 2, "HYDROGEN"),
    ]
    for category, amount in (("EXOGENOUS", 15), ("ENDO_EV", 2), ("ENDOGENOUS_ELECT2HEAT", 5), ("ENDO_H2", 2.5),
                             ("ENDO_CCS", 1), ("DIST_LOSSES", 0.5)):
        rows.append(demand_row(2030, "", category, amount, "ELECTRICITY"))
    rows.append(demand_row(2030, "", "EXOGENOUS", 8, "ELECTRICITY", "GERMANY"))
    rows.append(demand_row(2030, "", "ENDO_OPTIFLOW", 2, "ELECTRICITY", "GERMANY"))
    return pd.DataFrame(rows)


def carbon_row(unit_name: str, tech_type: str, fuel: str, quantity: str, value: float, year: int = 2030,
               country: str = "DENMARK", stated_unit: str = "", area: str | None = None) -> dict:
    """A long-table row of one unit's emissions or captured CO2 (kt CO2) in scenario S1, in area
    '<country>_A' by default; as from the Reader, it has no commodity."""
    return {"scenario": "S1", "year": year, "country": country, "area": area or f"{country}_A", "unit_name": unit_name,
            "tech_type": tech_type, "fuel": fuel, "commodity": "", "quantity": quantity, "value_unit": "kt CO2",
            "stated_unit": stated_unit, "value": value}


def input_row(unit_name: str, tech_type: str, fuel: str, value: float, year: int = 2030, country: str = "DENMARK",
              area: str | None = None) -> dict:
    """A long-table row of one unit's fuel input (TWh) in scenario S1, in area '<country>_A' by
    default, as from the Reader."""
    return carbon_row(unit_name, tech_type, fuel, "input", value, year, country, area=area) | {"value_unit": "TWh"}


def tax_row(unit_name: str, tech_type: str, fuel: str, value: float, year: int = 2030) -> dict:
    """A long-table row of the CO2 tax (Mmoney) one Danish unit pays in scenario S1, as from the Reader."""
    return carbon_row(unit_name, tech_type, fuel, "tax", value, year) | {"value_unit": "Mmoney"}


def price_row(commodity: str, value: float, weight: float, area: str = "", year: int = 2030) -> dict:
    """A long-table row of a Danish price (money/MWh) in scenario S1, with the demand it holds
    for as weight; per region unless an area is given."""
    return {"scenario": "S1", "year": year, "country": "DENMARK", "area": area, "unit_name": "", "tech_type": "",
            "fuel": "", "commodity": commodity, "quantity": "price", "value_unit": "money/MWh", "value": value,
            "weight": weight}


def flow_row(from_process: str, to_process: str, flow: str, value: float) -> dict:
    """A long-table row of one Danish OptiFlow flow in scenario S1 in 2030, as from the Reader."""
    return {"scenario": "S1", "year": 2030, "country": "DENMARK", "area": "", "unit_name": "", "tech_type": "",
            "fuel": "", "commodity": "", "from_process": from_process, "to_process": to_process, "flow": flow,
            "quantity": "flow", "value_unit": "", "value": value}


def base_optiflow_rows() -> pd.DataFrame:
    """The rows of the base OptiFlow Mapping, as load_rules gives them."""
    optiflow = load_rules()["optiflow"]
    return optiflow[optiflow["origin"] == "base"]


@pytest.fixture
def carbon_long() -> pd.DataFrame:
    """Danish units in a district heating area in 2030 that emit or capture CO2:

    - A gas unit with CCS makes 5 TWh of electricity, emits 50 kt CO2 and captures 450.
    - A wood chips CHP unit with CCS makes 6 TWh of electricity and 2 of heat, and captures
      200 kt CO2, which the results also give as -200 kt of emissions.
    - A gas boiler makes 3 TWh of heat and emits 60 kt CO2.
    """
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_CC_NGASCCS", "CONDENSING", "NATGAS", 1, 5)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_ST_WOODCHIPS_CCS", "CHP-EXTRACTION", "WOODCHIPS", 1, 6)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_ST_WOODCHIPS_CCS", "CHP-EXTRACTION", "WOODCHIPS", None, 2, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_BO_NGAS", "BOILERS", "NATGAS", 1, 3, "HEAT")
    rows += [
        carbon_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", "emissions", 50),
        carbon_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", "captured", 450),
        carbon_row("GNR_ST_WOODCHIPS_CCS", "CHP-EXTRACTION", "WOODCHIPS", "emissions", -200),
        carbon_row("GNR_ST_WOODCHIPS_CCS", "CHP-EXTRACTION", "WOODCHIPS", "captured", 200),
        carbon_row("GNR_BO_NGAS", "BOILERS", "NATGAS", "emissions", 60),
        demand_row(2030, "DENMARK_A", "EXOGENOUS", 5),
    ]
    return pd.DataFrame(rows)


@pytest.fixture
def optiflow_rules() -> pd.DataFrame:
    """An OptiFlow Mapping with two CO2 pools, like 2027_fristed's: 'bio' gets the CO2 Balmorel's
    units capture from biomass, 'gen' the CO2 of direct air capture and biogas upgrading, which
    is reported as Carbon Capture only for direct air capture. It also reports hydrogen for ships."""
    columns = ["from_process", "to_process", "flow", "role", "pool", "unit", "variable", "removal", "emissions"]
    return pd.DataFrame([
        ["CO2_Source_Biogen", "CO2_Comp_Bio", "", "balmorel", "bio", "kt CO2", "", "", ""],
        ["CO2_Grid", "CO2_Seq", "CO2_FLOW_BIO", "store", "bio", "kt CO2", "", "", ""],
        ["CO2_DAC_.*", "CO2_Comp_Gen", "", "capture", "gen", "kt CO2", "Carbon Capture|Direct Air Capture",
         "Carbon Removal|Geological Storage|Direct Air Capture", "Emissions|CO2|Other Capture and Removal"],
        ["Biogas_Upgrading_.*", "CO2_Comp_Gen", "", "capture", "gen", "kt CO2", "", "", ""],
        ["CO2_Grid", "CO2_Seq", "CO2_FLOW", "store", "gen", "kt CO2", "", "", ""],
        ["Liquid_Hydrogen", "Hydrogen_(FC_)?Eff", "HYDROGEN_FLOW", "report", "", "PJ", "Final Energy|Bunkers|Hydrogen",
         "", ""],
    ], columns=columns)


@pytest.fixture
def flows() -> pd.DataFrame:
    """OptiFlow flows in Denmark in 2030: 150 of the 200 kt CO2 Balmorel's units capture from
    biomass are stored (Stored Share 0.75), and 100 of the 200 kt that direct air capture and
    biogas upgrading capture (0.5). Ships' fuel cells and engines take in 10 PJ of hydrogen, and
    the fuel cells pass 5 PJ on, which the Mapping must not count again."""
    return pd.DataFrame([
        flow_row("CO2_Source_Biogen", "CO2_Comp_Bio", "CO2_FLOW_BIO", 200),
        flow_row("CO2_Comp_Bio", "CO2_Grid", "CO2_FLOW_BIO", 200),
        flow_row("CO2_Grid", "CO2_Seq", "CO2_FLOW_BIO", 150),
        flow_row("CO2_DAC_Large", "CO2_Comp_Gen", "CO2_FLOW", 80),
        flow_row("Biogas_Upgrading_1", "CO2_Comp_Gen", "CO2_FLOW", 120),
        flow_row("CO2_Grid", "CO2_Seq", "CO2_FLOW", 100),
        flow_row("Liquid_Hydrogen", "Hydrogen_FC_Eff", "HYDROGEN_FLOW", 6),
        flow_row("Liquid_Hydrogen", "Hydrogen_Eff", "HYDROGEN_FLOW", 4),
        flow_row("Hydrogen_FC_Eff", "Shipping_Fuel_Medium", "HYDROGEN_FLOW", 5),
    ])


@pytest.fixture
def primary_long() -> pd.DataFrame:
    """Danish units in 2030, with their fuel input (TWh), in district heating unless said:

    - Gas units make 10 TWh of electricity from 20 of gas, and 5 with CCS from 12.
    - A wood chips CHP unit makes 3 TWh of electricity and 6 of heat from 10.
    - Wind turbines make 18 TWh, of which the results give 6 as input as well; a nuclear unit
      makes 8 from 24; a geothermal unit, whose fuel is waste heat, makes 2 of heat.
    - Waste heat recovery makes 1 TWh of heat, and a heat pump 3 from 1 of electricity.
    - A gas boiler makes 3 TWh of heat from 3.3, an individual wood chips boiler 2 from 2.2.
    - A unit of the DUMMY fuel makes 1 TWh of electricity from 1.
    - A steam reformer makes 4 TWh of hydrogen from 5 of gas; an import unit brings in 3.
    - Denmark sends 5 TWh of electricity to Germany and gets 1 back.
    """
    individual = "DK_IDVU-SPACEHEAT"
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_CC_NGAS", "CONDENSING", "NATGAS", 2, 10)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_CC_NGASCCS", "CONDENSING", "NATGAS", 1, 5)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_ST_WOODCHIPS", "CHP-EXTRACTION", "WOODCHIPS", 1, 3)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_ST_WOODCHIPS", "CHP-EXTRACTION", "WOODCHIPS", None, 6, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_WT_ON", "WIND-ON", "WIND", 3, 6)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_WT_OFF", "WIND-OFF", "WIND", 4, 12)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_NUC", "CONDENSING", "NUCLEAR", 1, 8)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_GEO_HEAT", "HEATPUMP", "WASTEHEAT", 1, 2, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_WH_RECOVERY", "HEATPUMP", "WASTEHEAT", 1, 1, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_HP", "HEATPUMP", "ELECTRIC", 1, 3, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_BO_NGAS", "BOILERS", "NATGAS", 1, 3, "HEAT")
    rows += unit_rows("S1", 2030, "DENMARK", "IDVU_BO_WOODCHIPS", "BOILERS", "WOODCHIPS", 1, 2, "HEAT", individual)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_CC_DUMMY", "CONDENSING", "DUMMY", 1, 1)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_SMR", "STEAMREFORMING", "NATGAS", 1, 4, "HYDROGEN")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_H2_IMPORT", "ELECTROLYZER", "IMPORT_H2", 5, 3, "HYDROGEN")
    rows += [
        input_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", 20),
        input_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", 12),
        input_row("GNR_ST_WOODCHIPS", "CHP-EXTRACTION", "WOODCHIPS", 10),
        input_row("GNR_WT_ON", "WIND-ON", "WIND", 6),
        input_row("GNR_NUC", "CONDENSING", "NUCLEAR", 24),
        input_row("GNR_GEO_HEAT", "HEATPUMP", "WASTEHEAT", 2.5),
        input_row("GNR_WH_RECOVERY", "HEATPUMP", "WASTEHEAT", 1),
        input_row("GNR_HP", "HEATPUMP", "ELECTRIC", 1),
        input_row("GNR_BO_NGAS", "BOILERS", "NATGAS", 3.3),
        input_row("IDVU_BO_WOODCHIPS", "BOILERS", "WOODCHIPS", 2.2, area=individual),
        input_row("GNR_CC_DUMMY", "CONDENSING", "DUMMY", 1),
        input_row("GNR_SMR", "STEAMREFORMING", "NATGAS", 5),
        transmission_row("DENMARK", "GERMANY", 5, "ELECTRICITY"),
        transmission_row("GERMANY", "DENMARK", 1, "ELECTRICITY"),
    ]
    return pd.DataFrame(rows)

@pytest.fixture
def final_definitions(total_definitions: Path) -> Path:
    """The Definitions Snapshot with Final Energy and its totals, and Final Energy by carrier, also
    under Industry and Residential and Commercial. It has no
    'Final Energy|Residential and Commercial|Solar', nor Liquids."""
    variables = pd.read_csv(total_definitions / "variables.csv")
    final = pd.DataFrame({"variable": [
        "Final Energy|Gases", "Final Energy|Gases|Gas", "Final Energy|Gases|Biomass", "Final Energy|Gases|Fossil",
        "Final Energy|Solids", "Final Energy|Solids|Biomass", "Final Energy|Solar", "Final Energy|Industry",
        "Final Energy|Industry|Gases", "Final Energy|Industry|Gases|Gas", "Final Energy|Industry|Gases|Biomass",
        "Final Energy|Industry|Gases|Fossil", "Final Energy|Residential and Commercial",
        "Final Energy|Residential and Commercial|Solids", "Final Energy|Residential and Commercial|Solids|Biomass",
        "Final Energy|Residential and Commercial|Other",
    ], "unit": "EJ/yr"})
    pd.concat((variables, final)).to_csv(total_definitions / "variables.csv", index=False)
    return total_definitions


@pytest.fixture
def on_site_long() -> pd.DataFrame:
    """Danish heat units in 2030 that burn fuel where their heat isn't reported, with their fuel
    input (TWh). Heat and electricity balance:

    - In an individual area, a wood chips boiler makes 2 TWh of heat from 2.5, and solar heating
      1 from 1.
    - In an industry area, a gas boiler makes 4 TWh of heat from 5 and sends 2 into district
      heating; in another, a heat pump makes 4 from 1 of electricity and sends 1 into district
      heating. The heat units' electricity demand (ENDOGENOUS_ELECT2HEAT) is the heat pump's.
    - In a third industry area, a biogas CHP unit makes 1 TWh of electricity and 3 of heat from 5.
    - District heating's gas boiler makes 3 TWh of heat from 3.5; with the 3 it gets, that meets
      its demand of 6.
    """
    individual, gas_area, pump_area = "DK_IDVU-SPACEHEAT", "DK_IND-MT-DH", "DK_IND-LT-DH"
    rows = unit_rows("S1", 2030, "DENMARK", "IDVU_BO_WOODCHIPS", "BOILERS", "WOODCHIPS", 1, 2, "HEAT", individual)
    rows += unit_rows("S1", 2030, "DENMARK", "IDVU_SH", "SOLARHEATING", "SUN", 1, 1, "HEAT", individual)
    rows += unit_rows("S1", 2030, "DENMARK", "IND_BO_NGAS", "BOILERS", "NATGAS", 1, 4, "HEAT", gas_area)
    rows += unit_rows("S1", 2030, "DENMARK", "IND_HP", "HEATPUMP", "ELECTRIC", 1, 4, "HEAT", pump_area)
    rows += unit_rows("S1", 2030, "DENMARK", "IND_CHP_BIOGAS", "CHP-BACK-PRESSURE", "BIOGAS", 1, 1,
                      area="DK_IND-HT-NODH")
    rows += unit_rows("S1", 2030, "DENMARK", "IND_CHP_BIOGAS", "CHP-BACK-PRESSURE", "BIOGAS", None, 3, "HEAT",
                      "DK_IND-HT-NODH")
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_BO_NGAS", "BOILERS", "NATGAS", 1, 3, "HEAT")
    rows += [
        input_row("IDVU_BO_WOODCHIPS", "BOILERS", "WOODCHIPS", 2.5, area=individual),
        input_row("IDVU_SH", "SOLARHEATING", "SUN", 1, area=individual),
        input_row("IND_BO_NGAS", "BOILERS", "NATGAS", 5, area=gas_area),
        input_row("IND_HP", "HEATPUMP", "ELECTRIC", 1, area=pump_area),
        input_row("IND_CHP_BIOGAS", "CHP-BACK-PRESSURE", "BIOGAS", 5, area="DK_IND-HT-NODH"),
        input_row("GNR_BO_NGAS", "BOILERS", "NATGAS", 3.5),
        exchange_row(2030, gas_area, "DENMARK_A", 2),
        exchange_row(2030, pump_area, "DENMARK_A", 1),
        demand_row(2030, "DENMARK_A", "EXOGENOUS", 6),
        demand_row(2030, "", "ENDOGENOUS_ELECT2HEAT", 1, "ELECTRICITY"),
    ]
    return pd.DataFrame(rows)


def value(data: pd.DataFrame, variable: str, year: int, region: str = "Denmark") -> float:
    """The value of one variable, region and year."""
    rows = data[(data["Variable"] == variable) & (data["Region"] == region)]
    assert len(rows) == 1, f"{variable} in {region}: {len(rows)} rows"
    return rows[year].iloc[0]


def is_empty(data: pd.DataFrame, variable: str, year: int, region: str = "Denmark") -> bool:
    """Whether one variable, region and year is left empty: no row, or no value."""
    rows = data[(data["Variable"] == variable) & (data["Region"] == region)]
    return rows.empty or rows[year].isna().all()


#%% ------------------------------- ###
###              Tests              ###
### ------------------------------- ###

def test_electricity_variables(long: pd.DataFrame, definitions: Path) -> None:
    data, _ = convert(long, "Balmorel", definitions=definitions)

    assert list(data.columns[:5]) == ["Model", "Scenario", "Region", "Variable", "Unit"]
    assert value(data, "Capacity|Electricity", 2030) == pytest.approx(2 + 1 + 3 + 4)
    assert value(data, "Capacity|Electricity|Gas|w/ CCS", 2030) == pytest.approx(1)
    # w/o CCS is dropped where the snapshot has no such child
    assert value(data, "Capacity|Electricity|Wind|Onshore", 2030) == pytest.approx(3)
    assert value(data, "Capacity|Electricity|Non-Biomass Renewables", 2030) == pytest.approx(7)
    # Solver noise is 0
    assert value(data, "Capacity|Electricity|Gas|w/o CCS", 2050) == 0.0

    # Backup output counts as supply, storage and heat don't
    assert value(data, "Secondary Energy|Electricity", 2030) == pytest.approx((10 + 5 + 6 + 12 + 1 + 1) * twh)
    assert value(data, "Secondary Energy|Electricity|Gas|w/o CCS", 2030) == pytest.approx((10 + 1) * twh)
    assert value(data, "Secondary Energy|Electricity|Fossil", 2030) == pytest.approx(16 * twh)
    assert value(data, "Secondary Energy|Electricity|Fossil|w/ CCS", 2030) == pytest.approx(5 * twh)
    assert value(data, "Secondary Energy|Electricity|Other", 2030) == pytest.approx(1 * twh)
    assert set(data["Region"]) == {"Denmark"}


def test_notes(long: pd.DataFrame, definitions: Path) -> None:
    _, notes = convert(long, "Balmorel", definitions=definitions)
    text = " ".join(notes["Note"])

    assert "MYSTERYFUEL" in text and "fuel has no Fuel Category" in text
    assert "ATLANTIS" in text
    backup = notes[notes["Note"].str.startswith("Backup units produced")]
    assert backup["Variable"].tolist() == ["Secondary Energy|Electricity|Gas|w/o CCS"]


def test_heat_variables(heat_long: pd.DataFrame, definitions: Path) -> None:
    data, notes = convert(heat_long, "Balmorel", definitions=definitions)

    # The district heating area's gas boiler, and 3 TWh traced to the wood chips boiler
    assert value(data, "Secondary Energy|Heat", 2030) == pytest.approx((3 + 3) * twh)
    assert value(data, "Secondary Energy|Heat|Gas", 2030) == pytest.approx(3 * twh)
    assert value(data, "Secondary Energy|Heat|Biomass", 2030) == pytest.approx(3 * twh)
    assert value(data, "Secondary Energy|Heat", 2050) == pytest.approx(3 * twh)
    # Exogenous demand and the 1 TWh sent net to an industry area, which is also industry's
    assert value(data, "Final Energy|Heat", 2030) == pytest.approx((4 + 1) * twh)
    assert value(data, "Final Energy|Industry|Heat", 2030) == pytest.approx(1 * twh)
    # District heating areas' own demand is assumed to be buildings'
    assert value(data, "Final Energy|Residential and Commercial|Heat", 2030) == pytest.approx(4 * twh)
    buildings = notes[notes["Variable"] == "Final Energy|Residential and Commercial|Heat"]["Note"]
    assert buildings.str.contains("assumed to be buildings' district heat").any()
    industry = notes[notes["Variable"] == "Final Energy|Industry|Heat"]["Note"]
    assert industry.str.startswith("Only the district heat that Balmorel's industry areas get net").any()
    # Capacity in district heating only, without storage
    assert value(data, "Capacity|Heat", 2030) == pytest.approx(1)
    assert "Secondary Energy|Heat|Electricity" not in set(data["Variable"])

    text = " ".join(notes["Note"])
    # Heat outside district heating is left out on purpose, in one note with every amount
    left_out = [line for line in notes["Note"] if "is not reported as heat" in line]
    assert len(left_out) == 1
    assert "output of HEAT in industry areas (2030: 8 TWh)" in left_out[0]
    assert "output of HEAT in individual areas (2030: 2 TWh)" in left_out[0]
    assert "capacity of HEAT in industry areas (2030: 2 GW)" in left_out[0]
    assert "have no row for it: output of HEAT" not in text
    assert ("Demand of HEAT in category ENDO_UNKNOWN in district heating areas is not reported (the "
            "'demand_categories' rules have no row for it): 2030: 0.3 TWh.") in text
    assert "Heat Exchange: district heating sent 2030: 1 TWh" in text
    assert "received 2030: 3 TWh" in text
    assert "doesn't add up" not in text


def test_backup_capacity_counts_in_no_note(heat_long: pd.DataFrame, definitions: Path) -> None:
    """Backup units' capacity, which is never reported, counts in no Conversion Note, not even in
    the one on heat outside district heating being left out on purpose."""
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_BACKUP_HEAT", "BOILERS", "NATGAS", 500, 0.1, "HEAT",
                     "DK_IDVU-SPACEHEAT")
    data, notes = convert(pd.concat((heat_long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)

    left_out = [line for line in notes["Note"] if "is not reported as heat" in line]
    # Only the heat pump's capacity
    assert "capacity of HEAT in individual areas (2030: 1 GW)" in left_out[0]
    assert not notes["Note"].str.contains("501 GW|500 GW").any()
    assert value(data, "Capacity|Heat", 2030) == pytest.approx(1)


def test_notes_name_their_regions(heat_long: pd.DataFrame, definitions: Path) -> None:
    """Heat left out in several regions gets one note per scenario, with the total, that names them."""
    german = unit_rows("S1", 2030, "GERMANY", "GNR_BO_WOOD", "BOILERS", "WOODCHIPS", 1, 2, "HEAT", "DE_IND-MT-DH")
    _, notes = convert(pd.concat((heat_long, pd.DataFrame(german)), ignore_index=True), "Balmorel",
                       definitions=definitions)
    industry = notes[notes["Note"].str.contains("output of HEAT in industry areas", regex=False)]
    assert len(industry) == 1 and industry["Region"].iloc[0] == ""
    assert "output of HEAT in industry areas (2030: 10 TWh)" in industry["Note"].iloc[0]
    assert industry["Note"].iloc[0].endswith("; in 2 regions: Denmark, Germany.")


def test_heat_balance_is_checked(heat_long: pd.DataFrame, definitions: Path) -> None:
    """Results that don't list heat transmission leave district heating short of the 3 TWh it got
    and with 1 TWh it sent unused."""
    without_exchange = heat_long[heat_long["quantity"] != "exchange"]
    _, notes = convert(without_exchange, "Balmorel", definitions=definitions)
    off = notes[notes["Note"].str.startswith("HEAT in district heating areas doesn't add up")]
    assert off["Region"].tolist() == ["Denmark"]
    assert "was 2030: -2, 2050: 0 TWh more" in off["Note"].iloc[0]


def test_final_electricity(electricity_long: pd.DataFrame, definitions: Path) -> None:
    data, notes = convert(electricity_long, "Balmorel", definitions=definitions)

    # Exogenous demand, electric vehicles, the heat pump outside district heating and carbon capture
    assert value(data, "Final Energy|Electricity", 2030) == pytest.approx((15 + 2 + 3 + 1) * twh)
    assert value(data, "Final Energy|Electricity", 2030, "Germany") == pytest.approx(8 * twh)
    # Carbon capture and electric vehicles also by sector, and towards the sectors' totals over all carriers
    assert value(data, "Final Energy|Transportation|Electricity", 2030) == pytest.approx(2 * twh)
    assert is_empty(data, "Final Energy|Transportation|Electricity", 2030, "Germany")
    assert value(data, "Final Energy|Carbon Management|Electricity", 2030) == pytest.approx(1 * twh)
    assert value(data, "Final Energy|Carbon Management|Carbon Capture and Storage|Electricity",
                 2030) == pytest.approx(1 * twh)
    assert value(data, "Final Energy|Carbon Management", 2030) == pytest.approx(1 * twh)
    assert value(data, "Final Energy|Transportation", 2030) == pytest.approx(2 * twh)
    # The heat pump in the individual area is the Residential and Commercial sector's
    assert value(data, "Final Energy|Residential and Commercial|Electricity", 2030) == pytest.approx(3 * twh)
    assert is_empty(data, "Final Energy|Residential and Commercial|Electricity", 2030, "Germany")
    assert "Final Energy|Industry|Electricity" not in set(data["Variable"])
    buildings = notes[notes["Variable"] == "Final Energy|Residential and Commercial|Electricity"]["Note"]
    assert buildings.str.startswith("Only the electricity that the heat units of Balmorel's individual areas use").any()
    assert value(data, "Trade|Secondary Energy|Electricity [Volume]", 2030) == pytest.approx(4 * twh)
    assert value(data, "Trade|Secondary Energy|Electricity [Volume]", 2030, "Germany") == pytest.approx(-4 * twh)
    # Fuel input is not reported as such
    assert value(data, "Secondary Energy|Heat", 2030) == pytest.approx(2 * twh)
    assert value(data, "Secondary Energy|Hydrogen", 2030) == pytest.approx(2 * twh)

    text = " ".join(notes["Note"])
    assert ("Of ELECTRICITY demand in category ENDOGENOUS_ELECT2HEAT, what units in individual areas take in as "
            "Electricity fuels counts as final demand (ON_SITE), as what they make there isn't reported: 2030: 3 TWh. "
            "The rest, 2030: 2 TWh, does not. Units: HEATPUMP.") in text
    assert "doesn't add up" not in text
    assert "more than ELECTRICITY demand" not in text
    assert "Demand of ELECTRICITY" not in text
    assert "Only the electricity Balmorel's CCS units use for the CO2 they capture (ENDO_CCS)." in text


def test_negative_demand_response_lowers_final_demand(electricity_long: pd.DataFrame, definitions: Path) -> None:
    """Demand response that gives back more than it takes lowers final demand."""
    long = pd.concat((electricity_long, pd.DataFrame([demand_row(2030, "", "ENDO_DR", -1, "ELECTRICITY")])))
    data, _ = convert(long, "Balmorel", definitions=definitions)

    assert value(data, "Final Energy|Electricity", 2030) == pytest.approx((15 + 2 + 3 + 1 - 1) * twh)


def test_on_site_use_beyond_its_category(electricity_long: pd.DataFrame, definitions: Path) -> None:
    """Heat units outside district heating that take in more than the category gives count in full."""
    is_heat_units = electricity_long["demand_category"] == "ENDOGENOUS_ELECT2HEAT"
    long = electricity_long.assign(value=electricity_long["value"].where(~is_heat_units, 1.0))
    data, notes = convert(long, "Balmorel", definitions=definitions)

    assert value(data, "Final Energy|Electricity", 2030) == pytest.approx((15 + 2 + 3 + 1) * twh)
    text = " ".join(notes["Note"])
    assert ("In Denmark, units in areas whose output isn't reported took in 2030: 3 TWh of Electricity fuels, more "
            "than ELECTRICITY demand in category ENDOGENOUS_ELECT2HEAT there (2030: 1 TWh).") in text


def test_wrong_sign_category_is_named(electricity_long: pd.DataFrame, definitions: Path) -> None:
    """Electrolysers' use given with the wrong sign leaves Denmark 5 TWh short, twice its size."""
    is_electrolysis = electricity_long["demand_category"] == "ENDO_H2"
    long = electricity_long.assign(value=electricity_long["value"].where(~is_electrolysis, -2.5))
    _, notes = convert(long, "Balmorel", definitions=definitions)

    off = notes[notes["Note"].str.startswith("ELECTRICITY doesn't add up")]
    assert off["Region"].tolist() == [""]
    assert off["Note"].iloc[0] == (
        "ELECTRICITY doesn't add up in Denmark: there, its output less net exports differs from its demand in the "
        "categories the 'demand_categories' rules know by twice its demand in category ENDO_H2, with the "
        "opposite sign (ENDO_H2: 2030: -2.5 TWh). The results likely give ENDO_H2 with the wrong sign; "
        "taken with the opposite sign, ELECTRICITY adds up there. As the category isn't final demand, of what is "
        "reported only the demand that weighs a country's mean price of ELECTRICITY depends on it.")


def test_category_the_reader_flips_is_named(electricity_long: pd.DataFrame, definitions: Path) -> None:
    """OptiFlow's use, which the Reader takes with the opposite sign of the results, leaves
    Germany 4 TWh short where the results give it right."""
    is_optiflow = electricity_long["demand_category"] == "ENDO_OPTIFLOW"
    long = electricity_long.assign(value=electricity_long["value"].where(~is_optiflow, -2.0))
    data, notes = convert(long, "Balmorel", definitions=definitions)

    assert value(data, "Final Energy|Electricity", 2030, "Germany") == pytest.approx(8 * twh)
    off = notes[notes["Note"].str.startswith("ELECTRICITY doesn't add up")]
    assert off["Region"].tolist() == [""]
    assert off["Note"].iloc[0] == (
        "ELECTRICITY doesn't add up in Germany: there, its output less net exports differs from its demand in the "
        "categories the 'demand_categories' rules know by twice its demand in category ENDO_OPTIFLOW, with the "
        "opposite sign (ENDO_OPTIFLOW: 2030: -2 TWh). The Reader takes ENDO_OPTIFLOW with the opposite sign of the "
        "results, as the output code of Balmorel versions linked to OptiFlow gives it with the wrong sign "
        "(opposite_sign_categories), but these results likely give it right; taken as they give it, ELECTRICITY "
        "adds up there. As the category isn't final demand, of what is reported only the demand that weighs a "
        "country's mean price of ELECTRICITY depends on it.")


def test_small_category_is_not_blamed_for_another_gap(electricity_long: pd.DataFrame, definitions: Path) -> None:
    """Germany is 0.11 TWh short for another cause. Taking OptiFlow's 0.04 TWh with the opposite
    sign brings that within balance_tolerance, but doesn't close it."""
    is_optiflow = electricity_long["demand_category"] == "ENDO_OPTIFLOW"
    is_german_demand = (electricity_long["country"] == "GERMANY") & (electricity_long["demand_category"] == "EXOGENOUS")
    long = electricity_long.assign(value=electricity_long["value"].where(~is_optiflow, -0.04)
                                   .where(~is_german_demand, 9.93))
    _, notes = convert(long, "Balmorel", definitions=definitions)

    off = notes[notes["Note"].str.startswith("ELECTRICITY doesn't add up")]
    assert off["Region"].tolist() == ["Germany"]
    assert "was 2030: 0.11 TWh more" in off["Note"].iloc[0]
    assert "taken with the opposite sign, ENDO_OPTIFLOW would leave a gap of 2030: 0.03 TWh" in off["Note"].iloc[0]


class FakeResults:
    """Stands in for MainResults: one scenario, 'S', whose result file has the given tables."""

    def __init__(self, tables: dict[str, pd.DataFrame]) -> None:
        self.sc = ["S"]
        self.db = {"S": [SimpleNamespace(name=symbol) for symbol in tables]}
        self.tables = tables

    def get_result(self, symbol: str, cols: list[str] | None = None) -> pd.DataFrame:
        return self.tables[symbol].assign(Scenario="S")


def test_optiflow_demand_takes_the_sign_of_the_balances() -> None:
    """Balmorel's output code gives OptiFlow's demand of electricity and heat as its net supply."""
    demand = pd.DataFrame({"Category": pd.Categorical(["EXOGENOUS", "ENDO_OPTIFLOW"]), "Value": [3.0, -2.0]})

    assert correct_sign(demand, "ELECTRICITY")["Value"].tolist() == [3.0, 2.0]
    assert correct_sign(demand, "HEAT")["Value"].tolist() == [3.0, 2.0]
    assert correct_sign(demand, "HYDROGEN")["Value"].tolist() == [3.0, -2.0]
    # As the production profile plot reads it, with the GDX's column names
    raw = demand.rename(columns={"Category": "VARIABLE_CATEGORY", "Value": "Val"})
    assert correct_sign(raw, "HEAT", category="VARIABLE_CATEGORY", value="Val")["Val"].tolist() == [3.0, 2.0]


def test_optiflow_demand_weighs_prices() -> None:
    """OptiFlow takes 4 TWh in DK1, which the results give as -4: DK1's price holds for 10 + 4 TWh."""
    where = {"Year": "2030", "Country": "DENMARK"}
    tables = {
        "EL_PRICE_YCR": pd.DataFrame({**where, "Region": ["DK1", "DK2"], "Category": "AVERAGE",
                                      "Unit": "Money_per_MWh", "Value": [100.0, 200.0]}),
        "EL_DEMAND_YCR": pd.DataFrame({**where, "Region": ["DK1", "DK1", "DK2"],
                                       "Category": ["EXOGENOUS", "ENDO_OPTIFLOW", "EXOGENOUS"],
                                       "Unit": "TWh", "Value": [10.0, -4.0, 6.0]}),
    }
    prices = read_prices(FakeResults(tables))

    assert prices["weight"].tolist() == [14.0, 6.0]


def test_wrong_sign_of_supply_is_named(heat_long: pd.DataFrame, definitions: Path) -> None:
    """OptiFlow gives district heating 0.2 TWh of excess heat, which goes to losses, and the
    results give it as demand: the gap is 0.4 TWh, with the opposite sign."""
    is_losses = heat_long["demand_category"] == "TRANS_LOSSES"
    long = heat_long.assign(value=heat_long["value"].where(~is_losses, 0.7 + 0.2 + 0.2))
    _, notes = convert(long, "Balmorel", definitions=definitions)

    off = notes[notes["Note"].str.startswith("HEAT in district heating areas doesn't add up")]
    assert len(off) == 1
    assert off["Note"].iloc[0].startswith(
        "HEAT in district heating areas doesn't add up in Denmark: there, its output less net exports differs from "
        "its demand in the categories the 'demand_categories' rules know by twice its demand in category "
        "ENDO_OPTIFLOW, with the opposite sign (ENDO_OPTIFLOW: 2030: 0.2, 2050: 0 TWh).")


def test_negative_demand_category_is_hinted(electricity_long: pd.DataFrame, definitions: Path) -> None:
    """With OptiFlow's use given with the wrong sign and 1 TWh unaccounted for, Germany's gap is
    5 TWh: taking OptiFlow's use with the opposite sign leaves the 1 TWh."""
    is_optiflow = electricity_long["demand_category"] == "ENDO_OPTIFLOW"
    is_german_demand = (electricity_long["country"] == "GERMANY") & (electricity_long["demand_category"] == "EXOGENOUS")
    long = electricity_long.assign(value=electricity_long["value"].where(~is_optiflow, -2.0)
                                   .where(~is_german_demand, 7.0))
    _, notes = convert(long, "Balmorel", definitions=definitions)

    off = notes[notes["Note"].str.startswith("ELECTRICITY doesn't add up")]
    assert off["Region"].tolist() == ["Germany"]
    assert "was 2030: 5 TWh more" in off["Note"].iloc[0]
    assert off["Note"].iloc[0].endswith(
        "Its demand there is negative in some years in categories ENDO_OPTIFLOW, 2030: -2 TWh. A category given with "
        "the wrong sign makes a gap of twice its size, with the opposite sign: taken with the opposite sign, "
        "ENDO_OPTIFLOW would leave a gap of 2030: 1 TWh.")


def test_hydrogen_variables(hydrogen_long: pd.DataFrame, definitions: Path) -> None:
    data, notes = convert(hydrogen_long, "Balmorel", definitions=definitions)

    # Without storage and the import unit; electrolysers by hydrogen output, like every unit
    assert value(data, "Capacity|Hydrogen", 2030) == pytest.approx(2 + 1)
    assert value(data, "Capacity|Hydrogen|Electricity", 2030) == pytest.approx(2)
    assert value(data, "Capacity|Hydrogen|Gas|w/o CCS", 2030) == pytest.approx(1)
    assert value(data, "Secondary Energy|Hydrogen", 2030) == pytest.approx((10 + 4) * twh)
    assert value(data, "Secondary Energy|Hydrogen|Electricity", 2030) == pytest.approx(10 * twh)
    assert value(data, "Secondary Energy|Hydrogen|Fossil", 2030) == pytest.approx(4 * twh)
    # Hydrogen units count in every kind of area, here an industry area
    assert value(data, "Capacity|Hydrogen", 2030, "Germany") == pytest.approx(1)
    assert value(data, "Secondary Energy|Hydrogen", 2030, "Germany") == pytest.approx(2 * twh)
    # Fuel cells, losses and storage are not final; exogenous demand is assumed to be industry's
    assert value(data, "Final Energy|Hydrogen", 2030) == pytest.approx(9 * twh)
    assert value(data, "Final Energy|Industry|Hydrogen", 2030) == pytest.approx(9 * twh)
    assert value(data, "Final Energy|Industry|Hydrogen", 2030, "Germany") == pytest.approx(6 * twh)
    # The transport add-on's hydrogen is that of liquid fuels, in the Transportation sector and its
    # total, not Final Energy|Hydrogen
    assert value(data, "Final Energy|Hydrogen", 2030, "Germany") == pytest.approx(6 * twh)
    assert value(data, "Final Energy|Liquids|Hydrogen", 2030, "Germany") == pytest.approx(0.5 * twh)
    assert value(data, "Final Energy|Liquids", 2030, "Germany") == pytest.approx(0.5 * twh)
    assert value(data, "Final Energy|Transportation|Liquids|Hydrogen", 2030, "Germany") == pytest.approx(0.5 * twh)
    assert value(data, "Final Energy|Transportation|Liquids", 2030, "Germany") == pytest.approx(0.5 * twh)
    assert value(data, "Final Energy|Transportation", 2030, "Germany") == pytest.approx(0.5 * twh)
    assert is_empty(data, "Final Energy|Liquids|Hydrogen", 2030)
    # Net exports: transmission between countries, less imports from outside the model
    assert value(data, "Trade|Secondary Energy|Hydrogen [Volume]", 2030) == pytest.approx((6 - 1 - 3) * twh)
    assert value(data, "Trade|Secondary Energy|Hydrogen [Volume]", 2030, "Germany") == pytest.approx(-5 * twh)

    text = " ".join(notes["Note"])
    assert "Import units (ELECTROLYZER/IMPORT_H2) brought 2030: 3 TWh of HYDROGEN" in text
    assert "doesn't add up" not in text
    assert "have no row for it" not in text
    noted = notes[notes["Note"].str.contains("ENDO_OTHERTRANS")]
    assert set(noted["Variable"]) == {"Final Energy|Liquids|Hydrogen", "Final Energy|Transportation|Liquids|Hydrogen",
                                      "Final Energy|Transportation"}
    assert noted.loc[noted["Variable"] == "Final Energy|Liquids|Hydrogen", "Note"].str.contains(
        "losses are not in it").all()
    industry = notes.loc[notes["Variable"] == "Final Energy|Industry|Hydrogen", "Note"]
    assert industry.str.contains("assumed to be industry's").any()


def test_hydrogen_transport_counts_once(hydrogen_long: pd.DataFrame, total_definitions: Path) -> None:
    """The transport add-on's hydrogen counts towards Final Energy once, as liquid fuels."""
    data, _ = convert(hydrogen_long, "Balmorel", definitions=total_definitions)
    assert value(data, "Final Energy", 2030, "Germany") == pytest.approx(6.5 * twh)


def test_hydrogen_balance_is_checked(hydrogen_long: pd.DataFrame, definitions: Path) -> None:
    """Results that don't list hydrogen transmission leave Denmark with 5 TWh more than it uses,
    and Germany 5 short; transmission to a region of unknown country is noted."""
    without_transmission = hydrogen_long[hydrogen_long["quantity"] != "exchange"]
    lost = pd.DataFrame([transmission_row("DENMARK", "", 0.5)])
    _, notes = convert(pd.concat((without_transmission, lost)), "Balmorel", definitions=definitions)

    off = notes[notes["Note"].str.startswith("HYDROGEN doesn't add up")]
    assert off["Region"].tolist() == ["Denmark", "Germany"]
    assert "was 2030: 5 TWh more" in off["Note"].iloc[0]
    assert "was 2030: -5 TWh more" in off["Note"].iloc[1]
    assert notes["Note"].str.contains("whose country the results don't give is not counted as Trade: 2030: 0.5").any()


def test_hydrogen_without_demand(hydrogen_long: pd.DataFrame, definitions: Path) -> None:
    """Results without hydrogen demand get one note, not one per region."""
    data, notes = convert(hydrogen_long[hydrogen_long["quantity"] != "demand"], "Balmorel", definitions=definitions)

    assert "Final Energy|Hydrogen" not in set(data["Variable"])
    assert not notes["Note"].str.contains("HYDROGEN doesn't add up").any()
    missing = notes[notes["Note"].str.startswith("The results give no demand of HYDROGEN")]
    assert len(missing) == 1 and "made 2030: 16 TWh" in missing["Note"].iloc[0]


def test_note_amounts_drop_rounding_errors() -> None:
    assert amounts(pd.Series({2030: -2.297e-17, 2050: 2.273})) == "2030: 0, 2050: 2.273"
    assert amounts(pd.Series({2030: 0.0, 2050: -0.0})) == "2030: 0, 2050: 0"


def test_heat_exchange_without_units(long: pd.DataFrame, definitions: Path) -> None:
    """Heat an industry area sends without making it goes to Other, as does heat that went
    out of district heating and back in."""
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_BO_WOOD", "BOILERS", "WOODCHIPS", 1, 1, "HEAT", "DK_IND-MT-DH")
    rows += [
        exchange_row(2030, "DK_IND-HT-DH", "DENMARK_A", 2),
        exchange_row(2030, "DENMARK_A", "DK_IND-MT-DH", 1),
        exchange_row(2030, "DK_IND-MT-DH", "DK_IND-LT-DH", 2),
        exchange_row(2030, "DK_IND-LT-DH", "DENMARK_A", 2),
    ]
    data, notes = convert(pd.concat((long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)

    assert value(data, "Secondary Energy|Heat", 2030) == pytest.approx((3 + 2 + 2) * twh)
    # Half of what DK_IND-LT-DH sends is the wood chips', half came from district heating
    assert value(data, "Secondary Energy|Heat|Biomass", 2030) == pytest.approx(1 * twh)
    assert value(data, "Secondary Energy|Heat|Other", 2030) == pytest.approx((2 + 1) * twh)
    assert value(data, "Final Energy|Heat", 2030) == pytest.approx(1 * twh)
    text = " ".join(notes["Note"])
    assert "no unit could be traced to" in text and "came from district heating" in text


def test_backup_units_excluded(long: pd.DataFrame, definitions: Path) -> None:
    data, notes = convert(long, "Balmorel", definitions=definitions, backup_units="exclude")
    assert value(data, "Secondary Energy|Electricity|Gas|w/o CCS", 2030) == pytest.approx(10 * 3.6e-3)
    assert notes["Note"].str.contains("left out").any()


def test_caller_rules_take_precedence(long: pd.DataFrame, definitions: Path) -> None:
    rules = {
        "fuels": pd.DataFrame({"fuel": ["MYSTERYFUEL"], "category": ["Gas"]}),
        "mapping": pd.DataFrame({
            "tech_type": ["WIND-OFF"], "fuel": [""], "commodity": [""], "unit_pattern": [""], "segments": ["-"],
        }),
    }
    data, notes = convert(long, "Balmorel", definitions=definitions, rules=rules)
    assert value(data, "Capacity|Electricity|Wind", 2030) == pytest.approx(3)
    assert value(data, "Secondary Energy|Electricity|Gas|w/o CCS", 2030) == pytest.approx(12 * 3.6e-3)
    assert not notes["Note"].str.contains("MYSTERYFUEL").any()


def test_scenarios_with_shared_years_are_refused(long: pd.DataFrame, definitions: Path) -> None:
    other_run = long.assign(scenario="S2")
    with pytest.raises(Exception, match="must not share years"):
        convert(pd.concat((long, other_run)), "Balmorel", scenarios={"S1": "LTS", "S2": "LTS"},
                definitions=definitions)

    later_run = other_run.assign(year=other_run["year"] + 5)
    data, _ = convert(pd.concat((long, later_run)), "Balmorel", scenarios={"S1": "LTS", "S2": "LTS"},
                      definitions=definitions)
    assert set(data["Scenario"]) == {"LTS"}
    assert [column for column in data.columns if isinstance(column, int)] == [2030, 2035, 2050, 2055]


def test_template_limits_variables(long: pd.DataFrame, definitions: Path, tmp_path: Path) -> None:
    template = tmp_path / "template.xlsx"
    with pd.ExcelWriter(template) as writer:
        pd.DataFrame({"variable": ["Capacity|Electricity", "Capacity|Electricity|Wind"]}).to_excel(
            writer, sheet_name="Extended List", index=False)
        pd.DataFrame({"region": ["Germany"]}).to_excel(writer, sheet_name="Region", index=False)

    data, notes = convert(long, "Balmorel", template=template, definitions=definitions)
    assert set(data["Variable"]) == {"Capacity|Electricity", "Capacity|Electricity|Wind"}
    assert notes["Note"].str.contains("Region sheet").any()


def test_template_data_sheet_limits_variables(long: pd.DataFrame, definitions: Path, tmp_path: Path) -> None:
    """The Data sheet, which intercomparison accepts, limits the output, not the longer Extended List."""
    template = tmp_path / "template.xlsx"
    with pd.ExcelWriter(template) as writer:
        pd.DataFrame({"Model": [""], "Variable": ["Capacity|Electricity"]}).to_excel(
            writer, sheet_name="Data", index=False)
        pd.DataFrame({"variable": ["Capacity|Electricity", "Capacity|Electricity|Wind"]}).to_excel(
            writer, sheet_name="Extended List", index=False)

    data, notes = convert(long, "Balmorel", template=template, definitions=definitions)
    assert set(data["Variable"]) == {"Capacity|Electricity"}


def test_template_without_variables_raises(long: pd.DataFrame, definitions: Path, tmp_path: Path) -> None:
    template = tmp_path / "template.xlsx"
    pd.DataFrame({"region": ["Germany"]}).to_excel(template, sheet_name="Region", index=False)
    with pytest.raises(Exception, match="neither a 'Data' nor an 'Extended List' sheet"):
        convert(long, "Balmorel", template=template, definitions=definitions)


def test_write_iamc(long: pd.DataFrame, definitions: Path, tmp_path: Path) -> None:
    data, notes = convert(long, "Balmorel", definitions=definitions)
    write_iamc(data, notes, tmp_path / "iamc.xlsx")
    sheets = pd.read_excel(tmp_path / "iamc.xlsx", sheet_name=None)
    assert set(sheets) == {"Data", "notes"}
    assert len(sheets["Data"]) == len(data)


def test_area_kinds_follow_caller_rules(heat_long: pd.DataFrame, definitions: Path) -> None:
    """Calling the industry areas district heating reports their heat, and leaves no Heat Exchange to split."""
    rules = {"areas": pd.DataFrame({"pattern": ["(^|_)IND-"], "area_kind": ["district heating"]})}
    data, _ = convert(heat_long, "Balmorel", definitions=definitions, rules=rules)
    assert value(data, "Secondary Energy|Heat|Biomass", 2030) == pytest.approx(8 * twh)
    assert value(data, "Final Energy|Heat", 2030) == pytest.approx((4 + 4) * twh)


@pytest.mark.parametrize("change", ["final", "fuel_category", "sector", "area_kind"])
def test_unclear_demand_categories_are_refused(change: str) -> None:
    demand_categories = load_rules()["demand_categories"]
    on_site = demand_categories["final"] == "on-site"
    if change == "final":
        demand_categories.loc[on_site, "final"] = "maybe"
        message = "need one of"
    elif change == "fuel_category":
        demand_categories.loc[on_site, "fuel_category"] = "Moonlight"
        message = "need a fuel_category"
    elif change == "sector":
        demand_categories.loc[on_site, "sector"] = "Residential and Commercial"
        message = "with a sector need 'yes'"
    else:
        demand_categories.loc[on_site, "area_kind"] = "individual"
        message = "apply to every Area Kind"
    with pytest.raises(Exception, match=message):
        load_rules({"demand_categories": demand_categories[on_site]})


def test_demand_categories_by_area_kind(heat_long: pd.DataFrame, definitions: Path) -> None:
    """A caller's row for an Area Kind gives heat sent there its own sector, and the rules check the kind exists."""
    to_industry = pd.DataFrame([{"commodity": "HEAT", "demand_category": "NET_EXCHANGE", "area_kind": "industry",
                                 "final": "yes", "sector": "Residential and Commercial"}])
    data, _ = convert(heat_long, "Balmorel", definitions=definitions, rules={"demand_categories": to_industry})
    # With the district heating area's own demand
    assert value(data, "Final Energy|Residential and Commercial|Heat", 2030) == pytest.approx((1 + 4) * twh)
    assert "Final Energy|Industry|Heat" not in set(data["Variable"])
    # A row for the kind can leave it out of final demand altogether, unlike the row for any kind
    left_out = pd.DataFrame([{"commodity": "HEAT", "demand_category": "NET_EXCHANGE", "area_kind": "industry",
                              "final": "no"}])
    data, _ = convert(heat_long, "Balmorel", definitions=definitions, rules={"demand_categories": left_out})
    assert value(data, "Final Energy|Heat", 2030) == pytest.approx(4 * twh)

    listed = check_rules(definitions, {"demand_categories": to_industry.assign(area_kind="harbour")})
    assert listed[listed["table"] == "demand_categories"]["value"].tolist() == ["harbour"]


def test_repeated_rule_keys_are_refused() -> None:
    fuels = pd.DataFrame({"fuel": ["NATGAS", "NATGAS"], "category": ["Gas", "Oil"]})
    with pytest.raises(Exception, match="repeat keys"):
        load_rules({"fuels": fuels})


@pytest.mark.skipif(not (definitions_dir / "variables.csv").exists(),
                    reason="No Definitions Snapshot yet: run `pixi run update-iamc-definitions`")
def test_shipped_rules_match_shipped_snapshot() -> None:
    problems = check_rules()
    assert problems.empty, f"Rules target names the Definitions Snapshot lacks:\n{problems.to_string()}"


def test_sector_without_variables_is_listed(definitions: Path) -> None:
    """A Final Energy Sector is checked at each of its levels, under every demand stem of its commodity."""
    demand_categories = pd.DataFrame([{"commodity": "ELECTRICITY", "demand_category": "ENDO_CCS", "final": "yes",
                                       "sector": "Carbon Management|Moonlight"}])
    problems = check_rules(definitions, {"demand_categories": demand_categories})

    listed = problems[problems["table"] == "demand_categories"]
    assert listed["value"].tolist() == ["Final Energy|Carbon Management|Moonlight|Electricity"]


def test_demand_carrier_without_variables_is_listed(definitions: Path) -> None:
    """A demand category's carrier is checked under every demand stem of its commodity, with its sector."""
    demand_categories = pd.DataFrame([
        {"commodity": "HYDROGEN", "demand_category": "ENDO_OTHERTRANS", "final": "yes", "carrier": "Gases|Hydrogen"},
        {"commodity": "HYDROGEN", "demand_category": "ENDO_REGIONAL", "final": "yes", "sector": "Industry",
         "carrier": "Liquids|Hydrogen"},
    ])
    problems = check_rules(definitions, {"demand_categories": demand_categories})

    listed = problems[problems["table"] == "demand_categories"]
    assert sorted(listed["value"]) == ["Final Energy|Gases|Hydrogen", "Final Energy|Industry|Liquids|Hydrogen"]


def test_demand_carrier_needs_final_demand() -> None:
    demand_categories = pd.DataFrame([{"commodity": "HYDROGEN", "demand_category": "ENDO_FUELCELL", "final": "no",
                                       "carrier": "Liquids|Hydrogen"}])
    with pytest.raises(Exception, match="with a carrier need 'yes'"):
        load_rules({"demand_categories": demand_categories})


def test_carbon_not_linked_to_optiflow(carbon_long: pd.DataFrame, definitions: Path) -> None:
    """Without OptiFlow, all captured CO2 counts as stored, as Geological Storage; that from
    biomass also as Carbon Removal, and as negative emissions in place of those the results give.
    The CHP unit's CO2 is split by its output: 3/4 to electricity, 1/4 to heat."""
    data, notes = convert(carbon_long, "Balmorel", definitions=definitions)

    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2030) == pytest.approx((50 - 150) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Heat", 2030) == pytest.approx((60 - 50) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Heat|Gas", 2030) == pytest.approx(60 / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Heat|Fossil", 2030) == pytest.approx(60 / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Heat|Biomass", 2030) == pytest.approx(-50 / 1e3)
    # Gas has no child of Carbon Capture: it counts towards the stem and Fossil
    assert value(data, "Carbon Capture|Energy|Supply|Electricity", 2030) == pytest.approx((450 + 150) / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Electricity|Fossil", 2030) == pytest.approx(450 / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Electricity|Biomass", 2030) == pytest.approx(150 / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Heat|Biomass", 2030) == pytest.approx(50 / 1e3)
    assert value(data, "Carbon Removal|Geological Storage", 2030) == pytest.approx(200 / 1e3)
    assert value(data, "Carbon Removal|Geological Storage|Biomass", 2030) == pytest.approx(200 / 1e3)
    # Gas has no child of Geological Storage either
    assert value(data, "Carbon Capture|Geological Storage", 2030) == pytest.approx((450 + 200) / 1e3)
    assert value(data, "Carbon Capture|Geological Storage|Fossil", 2030) == pytest.approx(450 / 1e3)
    assert value(data, "Carbon Capture|Geological Storage|Biomass", 2030) == pytest.approx(200 / 1e3)

    text = " ".join(notes["Note"])
    assert "(ELECTRICITY and HEAT)" in text and "(Output-Share Split)" in text
    assert ("Not linked to OptiFlow, so all CO2 that units capture is taken to be stored: 2030: 650 kt CO2, of which "
            "from biomass, so removed: 2030: 200 kt CO2.") in text
    assert "negative emissions of biomass on units that capture CO2, 2030: -200 kt CO2 in Denmark" in text
    assert "don't mark them w/ CCS" not in text and "no captured CO2" not in text


@pytest.mark.parametrize("case", ["consistent", "inconsistent", "given"])
def test_capture_derived_from_fuel_input(long: pd.DataFrame, definitions: Path, case: str) -> None:
    """Where the results give no captured CO2, that of units w/ CCS is their fuel input times what
    units without CCS emit per unit of the same fuel, less their own emissions: 10 TWh of gas at
    201.96 kt CO2/TWh, of which 10% is emitted, makes 1817.64 kt captured, all stored. The factor
    must fit every unit without CCS of that fuel. Captured CO2 the results give is kept."""
    boiler_emissions = 900 if case == "inconsistent" else 3.3 * 201.96
    rows = [
        input_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", 20),
        input_row("GNR_BO_NGAS", "BOILERS", "NATGAS", 3.3),
        input_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", 10),
        input_row("GNR_WT_ON", "WIND-ON", "WIND", 7),
        carbon_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", "emissions", 20 * 201.96),
        carbon_row("GNR_BO_NGAS", "BOILERS", "NATGAS", "emissions", boiler_emissions),
        carbon_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", "emissions", 201.96),
    ]
    if case == "given":
        rows.append(carbon_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", "captured", 1000))
    data, notes = convert(pd.concat((long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)

    text = " ".join(notes["Note"])
    captured = {"consistent": 10 * 201.96 - 201.96, "given": 1000}.get(case)
    if captured is None:
        assert is_empty(data, "Carbon Capture|Energy|Supply|Electricity", 2030)
        assert "can't be derived, and is not reported, for fuels: NATGAS (units without CCS emit 201.96 to 272.73" in text
        assert "The results give no captured CO2: Carbon Capture and Carbon Removal are not reported" in text
    else:
        for variable in ("Carbon Capture|Energy|Supply|Electricity", "Carbon Capture|Energy|Supply|Electricity|Fossil",
                         "Carbon Capture|Geological Storage", "Carbon Capture|Geological Storage|Fossil"):
            assert value(data, variable, 2030) == pytest.approx(captured / 1e3)
        assert ("Emission factors: NATGAS 201.96 kt CO2/TWh. Captured CO2: 2030: 1818 kt CO2." in text) == (
            case == "consistent")
    # Fuel input itself is not reported
    assert "input" not in " ".join(notes.loc[notes["Note"].str.contains("Not reported"), "Note"])


def test_demand_side_carbon(carbon_long: pd.DataFrame, definitions: Path) -> None:
    """Emissions and captured CO2 of heat units in industry and individual areas are reported on
    the demand side, with a note on what they cover; the electricity those units make counts as
    supply."""
    industry, individual = "DK_IND-MT-DH", "DK_IDVU-SPACEHEAT"
    rows = unit_rows("S1", 2030, "DENMARK", "IND_ENG_NGAS", "CHP-BACK-PRESSURE", "NATGAS", 1, 1, area=industry)
    rows += unit_rows("S1", 2030, "DENMARK", "IND_ENG_NGAS", "CHP-BACK-PRESSURE", "NATGAS", None, 3, "HEAT", industry)
    rows += unit_rows("S1", 2030, "DENMARK", "IND_BO_WOODCHIPS_CCS", "BOILERS", "WOODCHIPS", 1, 2, "HEAT", industry)
    rows += unit_rows("S1", 2030, "DENMARK", "IDVU_BO_NGAS", "BOILERS", "NATGAS", 1, 1, "HEAT", individual)
    rows += [
        carbon_row("IND_ENG_NGAS", "CHP-BACK-PRESSURE", "NATGAS", "emissions", 40, area=industry),
        carbon_row("IND_BO_WOODCHIPS_CCS", "BOILERS", "WOODCHIPS", "emissions", -20, area=industry),
        carbon_row("IND_BO_WOODCHIPS_CCS", "BOILERS", "WOODCHIPS", "captured", 20, area=industry),
        carbon_row("IDVU_BO_NGAS", "BOILERS", "NATGAS", "emissions", 15, area=individual),
    ]
    data, notes = convert(pd.concat((carbon_long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)

    # Gas has no child of the industry stem: it counts towards the total only
    assert value(data, "Emissions|CO2|Energy|Demand|Industry", 2030) == pytest.approx((30 - 20) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Demand|Industry|Biomass", 2030) == pytest.approx(-20 / 1e3)
    assert value(data, "Emissions|CO2|Energy|Demand|Residential and Commercial", 2030) == pytest.approx(15 / 1e3)
    assert value(data, "Carbon Capture|Energy|Demand|Industry|Biomass", 2030) == pytest.approx(20 / 1e3)
    assert value(data, "Carbon Removal|Geological Storage|Biomass", 2030) == pytest.approx((200 + 20) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2030) == pytest.approx((50 - 150 + 10) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Heat", 2030) == pytest.approx((60 - 50) / 1e3)

    covered = set(notes.loc[notes["Note"].str.startswith("Covers only the heat units"), "Variable"])
    assert covered == {"Emissions|CO2|Energy|Demand|Industry", "Emissions|CO2|Energy|Demand|Residential and Commercial",
                       "Carbon Capture|Energy|Demand|Industry"}


def test_carbon_linked_to_optiflow(carbon_long: pd.DataFrame, flows: pd.DataFrame, optiflow_rules: pd.DataFrame,
                                   definitions: Path) -> None:
    """Linked to OptiFlow, the stored part of the CO2 captured from biomass is its pool's Stored
    Share. OptiFlow's direct air capture, and hydrogen for ships, are reported as the OptiFlow
    Mapping says."""
    data, notes = convert(pd.concat((carbon_long, flows)), "Balmorel", definitions=definitions,
                          rules={"optiflow": optiflow_rules})

    stored = 200 * 0.75
    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2030) == pytest.approx((50 - 0.75 * stored) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Heat|Biomass", 2030) == pytest.approx(-0.25 * stored / 1e3)
    assert value(data, "Carbon Removal|Geological Storage|Biomass", 2030) == pytest.approx(stored / 1e3)
    assert value(data, "Carbon Removal|Geological Storage|Direct Air Capture", 2030) == pytest.approx(80 * 0.5 / 1e3)
    assert value(data, "Carbon Removal|Geological Storage", 2030) == pytest.approx((stored + 40) / 1e3)
    assert value(data, "Carbon Capture|Direct Air Capture", 2030) == pytest.approx(80 / 1e3)
    assert value(data, "Emissions|CO2|Other Capture and Removal", 2030) == pytest.approx(-40 / 1e3)
    # Captured CO2 is what units capture, stored or not
    assert value(data, "Carbon Capture|Energy|Supply|Electricity|Biomass", 2030) == pytest.approx(150 / 1e3)
    assert value(data, "Final Energy|Bunkers|Hydrogen", 2030) == pytest.approx(10 / 1e3)

    text = " ".join(notes["Note"])
    assert "OptiFlow stores 2030: 0.75 of the CO2 entering pool 'bio'" in text
    assert "OptiFlow stores 2030: 0.5 of the CO2 entering pool 'gen'" in text
    assert "the share stored in OptiFlow is taken: 2030: 0.75." in text
    assert "check those rules" not in text and "Not linked" not in text


@pytest.mark.parametrize("link", ["flows", "carried", "stored"])
def test_carbon_linked_without_optiflow_mapping(carbon_long: pd.DataFrame, definitions: Path, link: str) -> None:
    """Linked to OptiFlow by flows of a design the base OptiFlow Mapping doesn't fit, or by
    OptiFlow's emissions the results carry, and without a Mapping of the study's own, the stored
    part of the CO2 captured from biomass can't be known: what it counts towards is left empty,
    and the rest is reported. Negative carried emissions, as in 2027_madsen, are flagged as
    likely stored CO2."""
    carried_kt = -500 if link == "stored" else 500
    carried = pd.DataFrame([carbon_row("AROS3_ST_FUELOIL_EXT", "OPTIFLOW", "FUELOIL", "emissions", carried_kt)])
    other_design = pd.DataFrame([
        flow_row("CO2_Source_Biogen", "CO2", "CO2_FLOW", 200),
        flow_row("CO2", "CO2_SEQUESTRATION", "CO2_FLOW", 150),
    ])
    data, notes = convert(pd.concat((carbon_long, other_design if link == "flows" else carried)), "Balmorel",
                          definitions=definitions)

    for variable in ("Emissions|CO2|Energy|Supply|Electricity", "Emissions|CO2|Energy|Supply|Heat",
                     "Emissions|CO2|Energy|Supply|Heat|Biomass", "Carbon Removal|Geological Storage",
                     "Carbon Removal|Geological Storage|Biomass"):
        assert is_empty(data, variable, 2030), variable
    assert value(data, "Emissions|CO2|Energy|Supply|Heat|Gas", 2030) == pytest.approx(60 / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Electricity", 2030) == pytest.approx((450 + 150) / 1e3)

    text = " ".join(notes["Note"])
    assert "gives no share stored of the CO2 that units capture from biomass: 2030: 200 kt CO2 in Denmark" in text
    if link == "flows":
        assert "so the base one shipped with pybalmorel is used" in text
        assert f"{len(base_optiflow_rows())} of its {len(base_optiflow_rows())} rows match no OptiFlow flow here" in text
        assert "pass its own Mapping with rules={'optiflow': ...}" in text
        assert "Final Energy|Bunkers|Hydrogen" not in set(data["Variable"])
    else:
        assert "Not reported as Balmorel's: OptiFlow's emissions that the results carry on units OPTIFLOW/FUELOIL, " \
               f"2030: {carried_kt} kt CO2." in text
        assert "Units whose output the results don't give" not in text
        assert ("likely CO2 that OptiFlow stores" in text) == (link == "stored")


@pytest.mark.parametrize("mapping", [False, True])
def test_heat_buffer(long: pd.DataFrame, flows: pd.DataFrame, optiflow_rules: pd.DataFrame, definitions: Path,
                     mapping: bool) -> None:
    """The heat and electricity OptiFlow gives district heating and the grid through the add-on's
    HeatBuffer and ElecBuffer (in TWh) are reported by the shipped 'optiflow' rules under
    Secondary Energy|Heat|Other and Secondary Energy|Electricity|Other, with or without a study's
    Mapping, and count towards Secondary Energy|Heat and |Electricity. What OptiFlow takes from
    them is not netted out."""
    buffer = pd.DataFrame([
        flow_row("Heat_Opti_to_Bal_Conv", "HeatBuffer", "HEATFLOW", 2),
        flow_row("HeatBuffer", "Heat_Bal_to_Opti_Conv", "HEATFLOW", 5),
        flow_row("EL_Opti_to_Bal_Conv", "ElecBuffer", "ELECFLOW", 1),
        flow_row("ElecBuffer", "EL_Bal_to_Opti_Conv", "ELECFLOW", 4),
    ])
    data, notes = convert(pd.concat((long, flows, buffer)), "Balmorel", definitions=definitions,
                          rules={"optiflow": optiflow_rules} if mapping else None)
    without, _ = convert(pd.concat((long, flows)), "Balmorel", definitions=definitions,
                         rules={"optiflow": optiflow_rules} if mapping else None)
    assert value(data, "Secondary Energy|Heat|Other", 2030) == pytest.approx(2 * twh)
    assert value(data, "Secondary Energy|Heat", 2030) == pytest.approx((3 + 2) * twh)
    assert value(data, "Secondary Energy|Electricity", 2030) == pytest.approx((10 + 5 + 6 + 12 + 1 + 1 + 1) * twh)
    assert (value(data, "Secondary Energy|Electricity|Other", 2030)
            - value(without, "Secondary Energy|Electricity|Other", 2030)) == pytest.approx(1 * twh)

    text = " ".join(notes["Note"])
    assert "The heat OptiFlow's processes give to district heating" in text
    assert "The electricity OptiFlow's processes give to the grid" in text
    assert ("so the base one shipped with pybalmorel is used" in text) == (not mapping)


def test_passed_optiflow_mapping_replaces_base(optiflow_rules: pd.DataFrame) -> None:
    """Without a passed OptiFlow Mapping, the base one applies; a passed one, even an empty one,
    replaces it. The rows for the add-on's own flows (its HeatBuffer and ElecBuffer) apply either
    way."""
    default = load_rules()["optiflow"]
    addon = default[default["origin"] == "add-on"]
    assert set(default["origin"]) == {"base", "add-on"}
    assert set(addon["to_process"]) == {"HeatBuffer", "ElecBuffer"}

    passed = load_rules({"optiflow": optiflow_rules})["optiflow"]
    assert passed["origin"].value_counts().to_dict() == {"passed": len(optiflow_rules), "add-on": len(addon)}
    empty = load_rules({"optiflow": optiflow_rules.iloc[:0]})["optiflow"]
    assert empty["origin"].value_counts().to_dict() == {"add-on": len(addon)}


def test_base_optiflow_mapping(carbon_long: pd.DataFrame, flows: pd.DataFrame, optiflow_rules: pd.DataFrame,
                               definitions: Path) -> None:
    """Linked to OptiFlow and without a passed OptiFlow Mapping, OptiFlow's results are reported as
    the base one says, and a note names what its rows that match no flow would report. A passed
    Mapping replaces it: what only the base one reports is left out, and there is no such note."""
    data, notes = convert(pd.concat((carbon_long, flows)), "Balmorel", definitions=definitions)
    passed, passed_notes = convert(pd.concat((carbon_long, flows)), "Balmorel", definitions=definitions,
                                   rules={"optiflow": optiflow_rules})

    assert value(data, "Final Energy|Bunkers|Hydrogen", 2030) == pytest.approx(10 / 1e3)
    # The base Mapping is in Mt CO2, the flows here in kt: only the shares are comparable
    assert value(data, "Carbon Capture|Geological Storage|Biomass", 2030) == pytest.approx(150)
    assert is_empty(passed, "Carbon Capture|Geological Storage|Biomass", 2030)

    text = " ".join(notes["Note"])
    assert "OptiFlow stores 2030: 0.75 of the CO2 entering pool 'bio'" in text
    assert "OptiFlow stores 2030: 0.5 of the CO2 entering pool 'gen'" in text
    assert "so the base one shipped with pybalmorel is used, made for the newest OptiFlow design" in text
    unmatched = notes.loc[notes["Note"].str.contains("match no OptiFlow flow here"), "Note"].item()
    assert "Carbon Capture|Geological Storage|Fossil" in unmatched
    assert "Carbon Capture|Direct Air Capture" not in unmatched
    assert "so the base one shipped" not in " ".join(passed_notes["Note"])


@pytest.fixture
def fuel_rules() -> pd.DataFrame:
    """'fuel' rules for OptiFlow's fossil jet fuel, LNG for ships and diesel for road transport,
    whose CO2 Balmorel's results carry, as in 2026_fristed. Ships capture CO2 on board into
    pool 'occ', and the stored part of it is taken off their emissions; diesel's CO2 is not
    reported. What 'occ' stores is reported as Geological Storage. The jet fuel rule has a note."""
    columns = ["from_process", "to_process", "flow", "role", "pool", "unit", "factor", "variable", "removal",
               "emissions", "note"]
    aviation = "Emissions|CO2|Energy|Demand|Bunkers|International Aviation"
    shipping = "Emissions|CO2|Energy|Demand|Bunkers|International Shipping"
    return pd.DataFrame([
        ["Jet_Source", "Aviation_Fuel", "", "fuel", "", "Mt CO2", "0.0732", "", "", aviation,
         "All aviation counted as international."],
        ["LNG_Source", "OCC", "", "fuel", "", "Mt CO2", "0.057", "", "", shipping, ""],
        ["Diesel_Source", "Road_Fuels", "", "fuel", "", "Mt CO2", "0.0741", "", "", "", ""],
        ["OCC", "CO2_Grid_In", "CO2_FLOW_OCC", "capture", "occ", "Mt CO2", "", "", "", shipping, ""],
        ["CO2_Grid_Out", "CO2_Seq", "CO2_FLOW_OCC_SEQ", "store", "occ", "Mt CO2", "", "", "", "", ""],
        ["CO2_Grid_Out", "CO2_Seq", "CO2_FLOW_OCC_SEQ", "report", "", "Mt CO2", "",
         "Carbon Capture|Geological Storage|Fossil", "", "", ""],
    ], columns=columns)


@pytest.fixture
def fuel_flows() -> pd.DataFrame:
    """OptiFlow's fuels in Denmark in 2030, for fuel_rules: 10 PJ of jet fuel, 5 of LNG and 1 of
    diesel, which make 1091.1 kt CO2. Ships capture 0.2 Mt CO2 on board, of which 0.16 is stored."""
    return pd.DataFrame([
        flow_row("Jet_Source", "Aviation_Fuel", "JET_FLOW", 10),
        flow_row("LNG_Source", "OCC", "LNG_FLOW", 5),
        flow_row("Diesel_Source", "Road_Fuels", "DIESEL_FLOW", 1),
        flow_row("OCC", "CO2_Grid_In", "CO2_FLOW_OCC", 0.2),
        flow_row("CO2_Grid_Out", "CO2_Seq", "CO2_FLOW_OCC_SEQ", 0.16),
    ])


@pytest.mark.parametrize("carried_kt", [1091.1, 1500])
def test_optiflow_fuel_rules(carbon_long: pd.DataFrame, flows: pd.DataFrame, optiflow_rules: pd.DataFrame,
                             fuel_rules: pd.DataFrame, fuel_flows: pd.DataFrame, definitions: Path,
                             carried_kt: float) -> None:
    """'fuel' rules report the CO2 of OptiFlow's fossil fuels, as flow times factor, net of the
    stored part of CO2 captured from them, and are checked against the emissions the results
    carry for OptiFlow."""
    carried = pd.DataFrame([carbon_row("AROS3_ST_FUELOIL_EXT", "OPTIFLOW", "FUELOIL", "emissions", carried_kt)])
    data, notes = convert(pd.concat((carbon_long, flows, fuel_flows, carried)), "Balmorel", definitions=definitions,
                          rules={"optiflow": pd.concat((optiflow_rules, fuel_rules))})

    assert value(data, "Emissions|CO2|Energy|Demand|Bunkers|International Aviation", 2030) == pytest.approx(0.732)
    assert value(data, "Emissions|CO2|Energy|Demand|Bunkers|International Shipping", 2030) == pytest.approx(
        0.285 - 0.2 * 0.8)
    assert value(data, "Carbon Capture|Geological Storage|Fossil", 2030) == pytest.approx(0.16)
    # Balmorel's own emissions are reported as without the fuel rules
    assert value(data, "Emissions|CO2|Energy|Supply|Heat|Gas", 2030) == pytest.approx(60 / 1e3)

    text = " ".join(notes["Note"])
    assert ("The 'fuel' rules give OptiFlow's fossil fuels 2030: 1.091 Mt CO2/yr; the results carry "
            f"2030: {carried_kt / 1e3:.4g} Mt CO2/yr for OptiFlow") in text
    assert "Not reported, as their rules give no emissions variable: Diesel_Source -> Road_Fuels, 2030: 0.0741" in text
    assert ("They differ" in text) == (carried_kt == 1500)
    # A rule's note goes to the IAMC Variable it reports under
    noted = notes[notes["Note"] == "All aviation counted as international."]
    assert set(noted["Variable"]) == {"Emissions|CO2|Energy|Demand|Bunkers|International Aviation"}


def test_carbon_notes(long: pd.DataFrame, definitions: Path) -> None:
    """Results without captured CO2 report emissions as they are; emissions of units without
    output can't be split over commodities, unless they are solver residue, and a unit the
    results state wrongly is noted."""
    rows = [
        carbon_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", "emissions", 30, stated_unit="mton"),
        carbon_row("GNR_BACKUP_ELECTRICITY", "CONDENSING", "NATGAS", "emissions", 20),
        carbon_row("GNR_ENG_NOOUTPUT", "ENGINE", "NATGAS", "emissions", 7),
        carbon_row("GNR_BO_NGAS", "BOILERS", "NATGAS", "emissions", 60, year=2050),
        carbon_row("GNR_ENG_NOOUTPUT", "ENGINE", "NATGAS", "emissions", 1e-8, year=2050),
    ]
    data, notes = convert(pd.concat((long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)

    # Backup units' emissions are reported with their output
    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2030) == pytest.approx((30 + 20) / 1e3)
    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2050) == 0.0
    assert "Carbon Removal|Geological Storage" not in set(data["Variable"])

    text = " ".join(notes["Note"])
    assert "The results give no captured CO2" in text
    assert ("Units whose output the results don't give, in any year or area, nor their capacity, had emissions of "
            "2030: 7 kt CO2; not reported") in text
    assert "GNR_ENG_NOOUTPUT" in text
    assert "The results state 'mton' as the unit of emissions; it is taken to be kt CO2" in text
    assert "Backup units' emissions came to 2030: 20 kt CO2 in Denmark; reported." in text

    data, notes = convert(pd.concat((long, pd.DataFrame(rows))), "Balmorel", definitions=definitions,
                          backup_units="exclude")
    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2030) == pytest.approx(30 / 1e3)
    assert notes["Note"].str.contains("Backup units' emissions came to 2030: 20 kt CO2 in Denmark; left out.").any()

    # A unit is solver residue as a whole: in an area where it makes nothing, the CCS unit's
    # emissions in 2050 are below residue of the year's total, but its captured CO2 isn't, so both
    # count towards the electricity it makes elsewhere. Its emissions in 2030 are noise, dropped anyway
    for year, emitted in ((2030, 1e-10), (2050, 1e-5)):
        rows += [
            carbon_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", "emissions", emitted, year=year, area="DENMARK_B"),
            carbon_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", "captured", 1, year=year, area="DENMARK_B"),
        ]
    data, notes = convert(pd.concat((long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)
    assert value(data, "Emissions|CO2|Energy|Supply|Electricity", 2050) == pytest.approx(1e-5 / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Electricity", 2050) == pytest.approx(1 / 1e3)
    text = " ".join(notes["Note"])
    assert "had emissions of 2050: 1e-05 kt CO2 there; counted towards ELECTRICITY" in text
    # Units with nothing above residue are still dropped
    assert "had emissions of 2030: 7 kt CO2; not reported" in text


def test_units_without_output_count_where_they_belong(carbon_long: pd.DataFrame, total_definitions: Path,
                                                      primary_definitions: Path) -> None:
    """What units have in a year they make nothing counts towards the commodity they make in other
    years, or, if they make several, towards the common parent of those commodities' stems on the
    way to their total (under the Source for primary energy). Captured CO2, whose stems share no
    total, is left out, but the stored CO2, which has one stem, is reported."""
    rows = unit_rows("S1", 2030, "DENMARK", "GNR_ST_NGAS_CCS", "CHP-EXTRACTION", "NATGAS", 1, 4)
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_ST_NGAS_CCS", "CHP-EXTRACTION", "NATGAS", None, 1, "HEAT")
    rows += [
        carbon_row("GNR_ST_NGAS_CCS", "CHP-EXTRACTION", "NATGAS", "emissions", 30, year=2050),
        carbon_row("GNR_ST_NGAS_CCS", "CHP-EXTRACTION", "NATGAS", "captured", 70, year=2050),
        input_row("GNR_ST_NGAS_CCS", "CHP-EXTRACTION", "NATGAS", 2, year=2050),
        carbon_row("GNR_BO_NGAS", "BOILERS", "NATGAS", "emissions", 10, year=2050),
    ]
    data, notes = convert(pd.concat((carbon_long, pd.DataFrame(rows))), "Balmorel", definitions=total_definitions)
    text = " ".join(notes["Note"])

    # The boiler makes only heat
    assert value(data, "Emissions|CO2|Energy|Supply|Heat", 2050) == pytest.approx(10 / 1e3)
    assert "counted towards HEAT, the only commodity they make" in text
    # The CHP unit makes electricity and heat
    assert value(data, "Emissions|CO2|Energy|Supply", 2050) == pytest.approx(40 / 1e3)
    assert value(data, "Emissions|CO2", 2050) == pytest.approx(40 / 1e3)
    assert is_empty(data, "Emissions|CO2|Energy|Supply|Electricity", 2050) or value(data, "Emissions|CO2|Energy|Supply|Electricity", 2050) == 0.0
    parent = notes.loc[notes["Variable"] == "Emissions|CO2|Energy|Supply", "Note"]
    assert parent.str.contains("Includes emissions of units whose output the results don't give, but which make "
                               "ELECTRICITY and HEAT").any()
    assert parent.str.contains("GNR_ST_NGAS_CCS").any()
    assert is_empty(data, "Carbon Capture|Energy|Supply|Electricity", 2050) or value(data, "Carbon Capture|Energy|Supply|Electricity", 2050) == 0.0
    assert ("Captured CO2 of units whose output the results don't give, but which make ELECTRICITY and HEAT in the "
            "results' other years and areas: 2050: 70 kt CO2 in Denmark. Not reported") in text
    assert value(data, "Carbon Capture|Geological Storage", 2050) == pytest.approx(70 / 1e3)
    # On-site fuel use of units in district heating isn't final energy, shared or not
    assert "on-site fuel use of units" not in text

    data, notes = convert(pd.concat((carbon_long, pd.DataFrame(rows))), "Balmorel", definitions=primary_definitions)
    for variable in ("Primary Energy|Gas", "Primary Energy|Gas|w/ CCS", "Primary Energy|Fossil", "Primary Energy"):
        assert value(data, variable, 2050) == pytest.approx(2 * twh), variable
    assert is_empty(data, "Primary Energy|Gas|Electricity", 2050) or value(data, "Primary Energy|Gas|Electricity", 2050) == 0.0
    assert notes["Note"].str.contains("it counts only towards 'Primary Energy|<Source>' and the totals above it",
                                      regex=False).any()


def test_hydrogen_carbon(hydrogen_long: pd.DataFrame, definitions: Path) -> None:
    """A steam reformer that captures CO2 without 'CCS' in its name is reported w/o CCS, with a
    note; import units' emissions are made outside the model and not reported."""
    rows = [
        carbon_row("GNR_SMR", "STEAMREFORMING", "NATGAS", "emissions", 10),
        carbon_row("GNR_SMR", "STEAMREFORMING", "NATGAS", "captured", 30),
        carbon_row("GNR_H2_IMPORT", "ELECTROLYZER", "IMPORT_H2", "emissions", 5),
    ]
    data, notes = convert(pd.concat((hydrogen_long, pd.DataFrame(rows))), "Balmorel", definitions=definitions)

    assert value(data, "Emissions|CO2|Energy|Supply|Hydrogen", 2030) == pytest.approx(10 / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Hydrogen|Fossil", 2030) == pytest.approx(30 / 1e3)
    assert value(data, "Carbon Capture|Energy|Supply|Hydrogen", 2030) == pytest.approx(30 / 1e3)

    text = " ".join(notes["Note"])
    assert "the Mapping Rules don't mark them w/ CCS" in text and "reported w/o CCS: GNR_SMR." in text
    assert "Not reported: import units' emissions, 2030: 5 kt CO2" in text


def test_invalid_optiflow_rules_are_refused(optiflow_rules: pd.DataFrame) -> None:
    with pytest.raises(Exception, match="need a role"):
        load_rules({"optiflow": optiflow_rules.assign(role="sink")})
    with pytest.raises(Exception, match="need a pool"):
        load_rules({"optiflow": optiflow_rules.assign(pool="")})
    with pytest.raises(Exception, match="no regular expression"):
        load_rules({"optiflow": optiflow_rules.assign(from_process="CO2_(")})
    with pytest.raises(Exception, match="need a number or nothing under factor"):
        load_rules({"optiflow": optiflow_rules.assign(factor="0,0732")})
    with pytest.raises(Exception, match="of roles other than 'report' take no sector"):
        load_rules({"optiflow": optiflow_rules.assign(sector="Carbon Management|Direct Air Capture")})


def test_invalid_fuel_rules_are_refused(fuel_rules: pd.DataFrame, carbon_long: pd.DataFrame, flows: pd.DataFrame,
                                        definitions: Path) -> None:
    with pytest.raises(Exception, match="of role 'fuel' take no variable or removal"):
        load_rules({"optiflow": fuel_rules.assign(variable="Final Energy|Bunkers|Liquids|Oil")})
    with pytest.raises(Exception, match="need a unit of CO2"):
        convert(pd.concat((carbon_long, flows)), "Balmorel", definitions=definitions,
                rules={"optiflow": fuel_rules.assign(unit="PJ")})



def test_primary_energy(primary_long: pd.DataFrame, primary_definitions: Path) -> None:
    """Primary Energy is units' fuel input, split over what they make by output; nuclear, wind
    and geothermal count what they make (direct equivalent); secondary carriers and waste heat
    count nothing. Fossil and Non-Biomass Renewables are copied from their Sources, and net
    imports of electricity and hydrogen are Secondary Energy Trade. Primary Energy and its
    totals per Source sum all of it once, with what has no variable by use: the gas boiler's
    heat, as there is no 'Primary Energy|Gas|Heat', and the individual boiler's."""
    data, notes = convert(primary_long, "Balmorel", definitions=primary_definitions)

    expected = {
        "Primary Energy|Gas|Electricity": 32, "Primary Energy|Gas|Electricity|w/ CCS": 12,
        "Primary Energy|Gas|Electricity|w/o CCS": 20, "Primary Energy|Fossil|Electricity": 32,
        "Primary Energy|Fossil|Electricity|w/ CCS": 12, "Primary Energy|Fossil|Electricity|w/o CCS": 20,
        # The CHP unit's input is split by its output: 3 of 9 TWh is electricity
        "Primary Energy|Biomass|Electricity": 10 / 3, "Primary Energy|Biomass|Heat": 20 / 3,
        # Wind's input, where the results give it, is not counted again
        "Primary Energy|Wind": 18, "Primary Energy|Nuclear": 8, "Primary Energy|Geothermal": 2,
        "Primary Energy|Non-Biomass Renewables": 20, "Primary Energy|Other": 1,
        "Primary Energy|Gas|Hydrogen": 5, "Primary Energy|Fossil|Hydrogen": 5,
        # Net exports of 4 TWh of electricity, and 3 of hydrogen brought in by the import unit
        "Primary Energy|Secondary Energy Trade": -1,
        # Totals per Source: the gas boiler's 3.3 TWh and the individual boiler's 2.2 count there only
        "Primary Energy|Gas": 32 + 5 + 3.3, "Primary Energy|Gas|w/ CCS": 12, "Primary Energy|Gas|w/o CCS": 20 + 5 + 3.3,
        "Primary Energy|Fossil": 40.3, "Primary Energy|Fossil|w/ CCS": 12, "Primary Energy|Fossil|w/o CCS": 28.3,
        "Primary Energy|Biomass": 10 + 2.2, "Primary Energy|Biomass|w/o CCS": 12.2,
        "Primary Energy|Biomass|Modern": 12.2, "Primary Energy|Biomass|Modern|w/o CCS": 12.2,
        # Each Source once: Fossil and Non-Biomass Renewables don't count again
        "Primary Energy": 40.3 + 12.2 + 18 + 8 + 2 + 1 - 1,
    }
    for variable, twh_value in expected.items():
        assert value(data, variable, 2030) == pytest.approx(twh_value * twh), variable
    assert value(data, "Primary Energy|Secondary Energy Trade", 2030, "Germany") == pytest.approx(4 * twh)
    assert value(data, "Primary Energy", 2030, "Germany") == pytest.approx(4 * twh)

    text = " ".join(notes["Note"])
    assert ("Counted only towards 'Primary Energy|Gas' and the totals above it, as the Definitions Snapshot has no "
            "'Primary Energy|Gas|Heat': primary energy of BOILERS/NATGAS, 2030: 3.3 TWh in Denmark.") in text
    assert "the 'stems' rules have no row for it: primary energy" not in text
    total = notes.loc[notes["Variable"] == "Primary Energy", "Note"]
    assert total.str.startswith("Counts only primary energy of ELECTRICITY, HEAT in district heating, individual and "
                                "industry areas, HYDROGEN, BIOMETHANE; and net imports of ELECTRICITY, HYDROGEN").any()
    assert total.str.contains("heat units of Balmorel's individual areas").any()
    assert not notes.loc[notes["Variable"] != "Primary Energy", "Note"].str.contains("individual areas use").any()
    assert ("Instead, the 'primary' rules count units of NUCLEAR, WIND and units GNR_GEO_HEAT (WASTEHEAT) by what "
            "they make (direct equivalent); and units of ELECTRIC, IMPORT_H2, WASTEHEAT (other units) not at all") in text
    assert "(ELECTRICITY and HEAT)" in text
    other = notes[notes["Variable"] == "Primary Energy|Other"]
    assert "CONDENSING/DUMMY (Fuel Category Other)" in " ".join(other["Note"])


def test_primary_energy_without_fuel_input(long: pd.DataFrame, primary_definitions: Path) -> None:
    """Results that give no fuel input still give the primary energy of units counted by what
    they make; units counted by their input that have none are noted."""
    data, notes = convert(long, "Balmorel", definitions=primary_definitions)

    assert value(data, "Primary Energy|Wind", 2030) == pytest.approx(18 * twh)
    assert is_empty(data, "Primary Energy|Gas|Electricity", 2030)
    assert notes["Note"].str.startswith("The results give no fuel input, so Primary Energy only has what units "
                                        "count by what they make.").any()

    data, notes = convert(pd.concat((long, pd.DataFrame([input_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", 20)]))),
                          "Balmorel", definitions=primary_definitions)
    assert value(data, "Primary Energy|Gas|Electricity|w/o CCS", 2030) == pytest.approx(20 * twh)
    missing = notes.loc[notes["Note"].str.contains("but the results give no fuel input for them"), "Note"]
    assert len(missing) == 1
    assert "GNR_CC_NGASCCS" in " ".join(missing)


def test_primary_energy_of_optiflow_is_noted(carbon_long: pd.DataFrame, primary_definitions: Path) -> None:
    """Fuel input that the results carry for OptiFlow is not Balmorel's, and is noted."""
    carried = pd.DataFrame([input_row("AROS3_ST_STRAW", "OPTIFLOW", "STRAW", 40)])
    data, notes = convert(pd.concat((carbon_long, carried)), "Balmorel", definitions=primary_definitions)

    assert is_empty(data, "Primary Energy|Biomass|Electricity", 2030)
    assert notes["Note"].str.contains("Not reported as Balmorel's: OptiFlow's fuel input that the results carry on "
                                      "units OPTIFLOW/STRAW, 2030: 40 TWh.", regex=False).any()


def test_invalid_primary_rules_are_refused() -> None:
    fuels = pd.DataFrame({"fuel": ["NATGAS"], "category": ["Gas"], "primary": ["maybe"]})
    with pytest.raises(Exception, match="under primary"):
        load_rules({"fuels": fuels})
    mapping = pd.DataFrame({"tech_type": [""], "fuel": ["NATGAS"], "commodity": ["HEAT"], "unit_pattern": [""],
                            "segments": ["Gas"], "primary": ["output"]})
    with pytest.raises(Exception, match="can't set primary"):
        load_rules({"mapping": mapping})
    for stem in ("{source}|Primary Energy", "Primary Energy|{source}|{source}", "Primary Energy|X{source}"):
        stems = pd.DataFrame({"quantity": ["primary"], "commodity": ["ELECTRICITY"], "area_kind": [""],
                              "stem": [stem]})
        with pytest.raises(Exception, match="once, as a whole segment after the first"):
            load_rules({"stems": stems})
    for stem, total in (("Primary Energy|{source}|Electricity", "Primary Energy|Gas"),
                        ("Primary Energy|Secondary Energy Trade", "Primary Energy|Secondary Energy Trade"),
                        ("Primary Energy|Secondary Energy Trade", "Secondary Energy")):
        stems = pd.DataFrame({"quantity": ["primary"], "commodity": ["ELECTRICITY"], "area_kind": [""],
                              "stem": [stem], "total": [total]})
        with pytest.raises(Exception, match="A stem's total must be above it"):
            load_rules({"stems": stems})


def test_check_rules_lists_missing_sources(primary_definitions: Path) -> None:
    """For a stem with the Source placeholder, check_rules lists the Sources the snapshot has no
    variable for: whether their use counts towards the totals only, isn't reported, or goes to
    Other."""
    problems = check_rules(primary_definitions)
    heat = problems[(problems["table"] == "stems") & (problems["value"] == "Primary Energy|{source}|Heat")]
    assert ("has no IAMC Variable for Source 'Gas', which counts towards 'Primary Energy|Gas' and the totals above it "
            "only") in set(heat["problem"])
    assert "has no IAMC Variable for Source 'Solar', reported under Other" in set(heat["problem"])
    # Sources that count no primary energy are not listed
    assert not heat["problem"].str.contains("'Electricity'|'Hydrogen'").any()

    # Without a total, use the Source's variable would count beyond Balmorel's is not reported
    stems = load_rules()["stems"]
    problems = check_rules(primary_definitions, {"stems": stems.assign(total="")})
    heat = problems[(problems["table"] == "stems") & (problems["value"] == "Primary Energy|{source}|Heat")]
    assert "has no IAMC Variable for Source 'Gas', which is not reported" in set(heat["problem"])


def test_check_rules_lists_missing_totals(definitions: Path) -> None:
    """check_rules lists a stem's total that the snapshot doesn't have."""
    problems = check_rules(definitions)
    for total in ("Primary Energy", "Final Energy", "Emissions|CO2"):
        assert "total is not an IAMC Variable" in set(problems.loc[problems["value"] == total, "problem"]), total


def test_final_energy_total(electricity_long: pd.DataFrame, total_definitions: Path) -> None:
    """Final Energy sums final demand of electricity, district heat and hydrogen once: carbon
    capture's electricity, also reported by sector, doesn't count again, but counts towards the
    sector's total. Notes say what the totals count, and the sector's what is under no sector:
    only electricity, as district heating areas' heat and exogenous hydrogen have sectors."""
    data, notes = convert(electricity_long, "Balmorel", definitions=total_definitions)

    assert value(data, "Final Energy", 2030) == pytest.approx((21 + 2 + 2) * twh)
    assert value(data, "Final Energy", 2030, "Germany") == pytest.approx(8 * twh)
    assert value(data, "Final Energy|Carbon Management", 2030) == pytest.approx(1 * twh)
    sector = notes.loc[notes["Variable"] == "Final Energy|Carbon Management", "Note"]
    assert sector.str.startswith("Counts only demand of ELECTRICITY (ENDO_CCS), as Balmorel's results give them. "
                                 "Final demand the results or the Input Data don't split by sector, which is in no "
                                 "sector's total, is reported under the carriers only: ELECTRICITY 2030: 23 TWh in "
                                 "2 regions: Denmark, Germany. What").any()
    assert value(data, "Final Energy|Residential and Commercial|Heat", 2030) == pytest.approx(2 * twh)
    assert value(data, "Final Energy|Industry|Hydrogen", 2030) == pytest.approx(2 * twh)
    total = notes.loc[notes["Variable"] == "Final Energy", "Note"]
    assert total.str.startswith("Counts only demand of ELECTRICITY, HEAT in district heating areas, HYDROGEN; and "
                                "on-site fuel use for HEAT in individual and industry areas, as Balmorel's results "
                                "give them. What Balmorel doesn't model").any()


def test_optiflow_report_rows_by_sector(electricity_long: pd.DataFrame, total_definitions: Path) -> None:
    """An OptiFlow Mapping 'report' row with a Final Energy Sector reports its flow under its
    carrier and under the sector's variables, as final demand with a sector: direct air capture's
    3 PJ of heat and 1 PJ of electricity from OptiFlow's buffers count towards Final Energy|Heat,
    |Electricity and Final Energy once, and by sector beside carbon capture's electricity, and
    towards the sector's totals over all carriers once. Heat other processes take is not reported."""
    variables = pd.read_csv(total_definitions / "variables.csv")
    sector = pd.DataFrame({
        "variable": ["Final Energy|Carbon Management|Heat", "Final Energy|Carbon Management|Direct Air Capture",
                     "Final Energy|Carbon Management|Direct Air Capture|Heat",
                     "Final Energy|Carbon Management|Direct Air Capture|Electricity"],
        "unit": "EJ/yr",
    })
    pd.concat((variables, sector)).to_csv(total_definitions / "variables.csv", index=False)
    columns = ["from_process", "to_process", "flow", "role", "pool", "unit", "variable", "removal", "emissions",
               "sector"]
    rules = pd.DataFrame([
        ["HeatBuffer_GJ", "CO2_DAC_.*", "HEATFLOW_GJ", "report", "", "PJ", "Final Energy|Heat", "", "",
         "Carbon Management|Direct Air Capture"],
        ["ElecBuffer_GJ", "CO2_DAC_.*", "ELECFLOW_GJ", "report", "", "PJ", "Final Energy|Electricity", "", "",
         "Carbon Management|Direct Air Capture"],
    ], columns=columns)
    dac = pd.DataFrame([
        flow_row("HeatBuffer_GJ", "CO2_DAC_Large", "HEATFLOW_GJ", 3),
        flow_row("ElecBuffer_GJ", "CO2_DAC_Large", "ELECFLOW_GJ", 1),
        flow_row("HeatBuffer_GJ", "Biogas_Digester", "HEATFLOW_GJ", 7),
    ])
    data, _ = convert(pd.concat((electricity_long, dac)), "Balmorel", definitions=total_definitions,
                      rules={"optiflow": rules})

    pj = 1e-3
    assert value(data, "Final Energy|Heat", 2030) == pytest.approx(2 * twh + 3 * pj)
    assert value(data, "Final Energy|Electricity", 2030) == pytest.approx(21 * twh + 1 * pj)
    assert value(data, "Final Energy", 2030) == pytest.approx(25 * twh + 4 * pj)
    assert value(data, "Final Energy|Carbon Management|Heat", 2030) == pytest.approx(3 * pj)
    assert value(data, "Final Energy|Carbon Management|Direct Air Capture|Heat", 2030) == pytest.approx(3 * pj)
    assert value(data, "Final Energy|Carbon Management|Direct Air Capture|Electricity",
                 2030) == pytest.approx(1 * pj)
    assert value(data, "Final Energy|Carbon Management|Electricity", 2030) == pytest.approx(1 * twh + 1 * pj)
    assert value(data, "Final Energy|Carbon Management|Carbon Capture and Storage|Electricity",
                 2030) == pytest.approx(1 * twh)
    assert value(data, "Final Energy|Carbon Management", 2030) == pytest.approx(1 * twh + 4 * pj)
    assert value(data, "Final Energy|Carbon Management|Direct Air Capture", 2030) == pytest.approx(4 * pj)

    # The sector's variables must be in the snapshot
    problems = check_rules(definitions=total_definitions,
                           rules={"optiflow": rules.assign(sector="Carbon Management|Moonlight")})
    listed = problems[(problems["table"] == "optiflow") & problems["problem"].str.startswith("sector")]
    assert set(listed["value"]) == {"Final Energy|Carbon Management|Moonlight|Heat",
                                    "Final Energy|Carbon Management|Moonlight|Electricity"}


def test_base_optiflow_mapping_co2_compression(electricity_long: pd.DataFrame, total_definitions: Path) -> None:
    """The base OptiFlow Mapping reports the electricity OptiFlow uses to compress CO2 (2.5 PJ) under
    Carbon Capture and Storage, beside carbon capture's own 1 TWh, and direct air capture's 1 PJ
    under Direct Air Capture: both count towards Final Energy|Electricity once, with a note."""
    variables = pd.read_csv(total_definitions / "variables.csv")
    sector = pd.DataFrame({
        "variable": ["Final Energy|Carbon Management|Direct Air Capture|Electricity"],
        "unit": "EJ/yr",
    })
    pd.concat((variables, sector)).to_csv(total_definitions / "variables.csv", index=False)
    optiflow = pd.DataFrame([
        flow_row("ElecBuffer_GJ", "CO2_DAC_Large", "ELECFLOW_GJ", 1),
        flow_row("ElecBuffer_GJ", "CO2_Comp_Bio", "ELECFLOW_GJ", 2),
        flow_row("ElecBuffer_GJ", "CO2_Comp_Fos", "ELECFLOW_GJ", 0.5),
    ])
    data, notes = convert(pd.concat((electricity_long, optiflow)), "Balmorel", definitions=total_definitions)

    pj = 1e-3
    assert value(data, "Final Energy|Electricity", 2030) == pytest.approx(21 * twh + 3.5 * pj)
    assert value(data, "Final Energy", 2030) == pytest.approx(25 * twh + 3.5 * pj)
    assert value(data, "Final Energy|Carbon Management|Electricity", 2030) == pytest.approx(1 * twh + 3.5 * pj)
    assert value(data, "Final Energy|Carbon Management|Carbon Capture and Storage|Electricity",
                 2030) == pytest.approx(1 * twh + 2.5 * pj)
    assert value(data, "Final Energy|Carbon Management|Direct Air Capture|Electricity",
                 2030) == pytest.approx(1 * pj)
    ccs = notes.loc[notes["Variable"] == "Final Energy|Carbon Management|Carbon Capture and Storage|Electricity",
                    "Note"]
    assert ccs.str.contains("compress the CO2 it collects").any()


def test_on_site_fuel_use(on_site_long: pd.DataFrame, final_definitions: Path) -> None:
    """The fuel heat units in individual and industry areas burn is final energy by carrier, and
    under Residential and Commercial or Industry, or the sector's Other where it has no such
    variable, and in the sector's total. A CHP unit's is split by its output, and the heat sent into district heating takes
    its share of the fuel and electricity out. District heating's own fuel is not final energy."""
    data, notes = convert(on_site_long, "Balmorel", definitions=final_definitions)

    expected = {
        "Final Energy|Solids|Biomass": 2.5, "Final Energy|Residential and Commercial|Solids|Biomass": 2.5,
        "Final Energy|Residential and Commercial|Solids": 2.5, "Final Energy|Solar": 1,
        "Final Energy|Residential and Commercial|Other": 1,
        # The industry gas boiler sends half its heat into district heating
        "Final Energy|Gases|Gas": 2.5, "Final Energy|Gases|Fossil": 2.5, "Final Energy|Industry|Gases|Gas": 2.5,
        "Final Energy|Industry|Gases|Fossil": 2.5,
        # The CHP unit's 5 TWh are split by its output: 3 of 4 is heat
        "Final Energy|Gases|Biomass": 3.75, "Final Energy|Industry|Gases|Biomass": 3.75,
        "Final Energy|Gases": 6.25, "Final Energy|Industry|Gases": 6.25,
        # The heat pump sends a quarter of its heat into district heating
        "Final Energy|Electricity": 0.75, "Final Energy|Heat": 6, "Secondary Energy|Heat": 6,
        "Final Energy": 2.5 + 1 + 6.25 + 0.75 + 6,
        # The heat pump is in the industry area; district heating's demand counts under Residential
        # and Commercial
        "Final Energy|Industry": 6.25 + 0.75, "Final Energy|Residential and Commercial": 2.5 + 1 + 6,
    }
    for variable, twh_value in expected.items():
        assert value(data, variable, 2030) == pytest.approx(twh_value * twh), variable
    industry = notes.loc[notes["Variable"] == "Final Energy|Industry", "Note"]
    assert industry.str.startswith("Counts only demand of ELECTRICITY (ON_SITE in industry areas); and on-site fuel "
                                   "use for HEAT (in industry areas), as Balmorel's results give them.").any()

    text = " ".join(notes["Note"])
    other = notes[notes["Variable"] == "Final Energy|Residential and Commercial|Other"]
    assert (other["Note"] == ("Reported under Other, as the Definitions Snapshot has no "
                              "'Final Energy|Residential and Commercial|Solar'.")).any()
    for variable in ("Final Energy|Gases", "Final Energy|Industry|Gases", "Final Energy|Solar"):
        assert notes.loc[notes["Variable"] == variable, "Note"].str.startswith(
            "Only the fuel that the heat units of Balmorel's individual and industry areas take in").any(), variable
    assert "no longer count as final energy there" in text
    assert "on-site fuel use for HEAT in individual and industry areas" in text
    assert "primary energy and on-site fuel use are per unit" in text
    assert "on-site fuel use of" not in text


def test_on_site_fuel_use_rules_are_checked(final_definitions: Path) -> None:
    """check_rules lists carriers a stem of on-site fuel use has no variable for, and sector
    variables that have neither the carrier nor an Other."""
    problems = check_rules(final_definitions)
    listed = problems[(problems["table"] == "stems") & (problems["value"] == "Final Energy|{carrier}")]
    assert "has no IAMC Variable for carrier 'Liquids|Oil'" in set(listed["problem"])
    assert "has no IAMC Variable for carrier 'Gases|Gas'" not in set(listed["problem"])
    stems = pd.DataFrame([{"quantity": "final", "commodity": "HEAT", "area_kind": "individual",
                           "stem": "Final Energy|{carrier}", "total": "Final Energy", "sector": "Moonlight"}])
    problems = check_rules(final_definitions, {"stems": stems})
    assert "sector 'Moonlight' gives no IAMC Variable, nor an Other" in set(
        problems.loc[problems["value"] == "Final Energy|Moonlight|Gases", "problem"])


def test_invalid_on_site_fuel_use_rules_are_refused() -> None:
    """A Mapping Rule with a commodity sets no carrier; only stems of on-site fuel use hold the
    carrier placeholder, as their last segment, and take a sector; and they can't cover what an
    'output' stem covers."""
    mapping = pd.DataFrame({"tech_type": [""], "fuel": ["NATGAS"], "commodity": ["HEAT"], "unit_pattern": [""],
                            "segments": ["Gas"], "carrier": ["Gases|Gas"]})
    with pytest.raises(Exception, match="can't set primary or carrier"):
        load_rules({"mapping": mapping})

    def stem_rule(quantity: str, commodity: str, area_kind: str, stem: str, sector: str = "") -> dict:
        return {"stems": pd.DataFrame([{"quantity": quantity, "commodity": commodity, "area_kind": area_kind,
                                        "stem": stem, "sector": sector}])}

    for rule in (stem_rule("demand", "HEAT", "individual", "Final Energy|{carrier}"),
                 stem_rule("final", "HEAT", "individual", "Final Energy|{carrier}|Heat")):
        with pytest.raises(Exception, match="may hold"):
            load_rules(rule)
    with pytest.raises(Exception, match="can't hold"):
        load_rules(stem_rule("final", "HEAT", "individual", "Final Energy|{source}"))
    with pytest.raises(Exception, match="take a sector"):
        load_rules(stem_rule("emissions", "HEAT", "industry", "Emissions|CO2|Energy|Demand|Industry", "Industry"))
    for commodity, kind in (("HEAT", "district heating"), ("HEAT", ""), ("ELECTRICITY", "individual")):
        with pytest.raises(Exception, match="can't cover a commodity and Area Kind"):
            load_rules(stem_rule("final", commodity, kind, "Final Energy|{carrier}"))


@pytest.mark.parametrize("change", [{"note": ""}, {"total": "Final Energy"}, {"sector": "Industry"}])
def test_unclear_left_out_stems_are_refused(change: dict) -> None:
    """A stem row that leaves a quantity out on purpose ('-') needs a note saying why, and takes no total or sector."""
    row = {"quantity": "output", "commodity": "HEAT", "area_kind": "industry", "stem": "-", "total": "",
           "sector": "", "note": "Made where it is used."}
    with pytest.raises(Exception, match="not reported on purpose"):
        load_rules({"stems": pd.DataFrame([row | change])})
    assert "-" in set(load_rules({"stems": pd.DataFrame([row])})["stems"]["stem"])


def user_rows(country: str, balmorel_region: str, area: str, commodity: str, results: float,
              demand: dict[str, float], apart: float = 0.0) -> list[dict]:
    """Rows of the Demand Users' demand (TWh) at one place in scenario S1 in 2030, as from
    read_input_data: 'results' is the results' exogenous demand there, 'apart' the part of it
    the results give apart from EXOGENOUS (EXO_TRANS)."""
    return [{"scenario": "S1", "year": 2030, "country": country, "balmorel_region": balmorel_region, "area": area,
             "commodity": commodity, "demand_category": "EXOGENOUS", "demand_user": user, "value": amount,
             "results": results, "results_apart": apart, "value_unit": "TWh"} for user, amount in demand.items()]


@pytest.fixture
def sector_definitions(final_definitions: Path) -> Path:
    """The Definitions Snapshot of final_definitions, with Residential, Commercial, Industry and
    Other Sector: their totals, Electricity, Solids, Solids|Biomass and Other (but Industry's
    Electricity only), and the emissions of Residential and Commercial."""
    variables = pd.read_csv(final_definitions / "variables.csv")
    names = [f"Final Energy|{sector}{carrier}" for sector in ("Residential", "Commercial", "Other Sector")
             for carrier in ("", "|Electricity", "|Solids", "|Solids|Biomass", "|Other")]
    names += ["Final Energy|Residential and Commercial|Electricity"]
    emissions = ["Emissions|CO2|Energy|Demand|Residential", "Emissions|CO2|Energy|Demand|Commercial"]
    sectors = pd.DataFrame({"variable": names + emissions, "unit": ["EJ/yr"] * len(names) + ["Mt CO2/yr"] * 2})
    pd.concat((variables, sectors)).drop_duplicates("variable").to_csv(final_definitions / "variables.csv",
                                                                       index=False)
    return final_definitions


def test_input_data_splits_electricity_by_demand_user(electricity_long: pd.DataFrame,
                                                      sector_definitions: Path) -> None:
    """The Demand Users of the Input Data split the exogenous electricity demand per region by
    their shares, under their rules' sectors and the sectors' totals; Final Energy|Electricity is
    unchanged. A user without a rule counts under no sector, and a region where the users don't
    add up to the results isn't split. Each gets a Conversion Note."""
    users = pd.DataFrame(
        user_rows("DENMARK", "DK1", "", "ELECTRICITY", 10, {"RESE": 4, "PII": 2, "OTHER": 3, "DATACENTER": 1})
        # Off by 0.05%: scaled to the results
        + user_rows("DENMARK", "DK2", "", "ELECTRICITY", 5, {"RESE": 3.5, "MYSTERY": 1.5025})
        # Off by 12.5%: not split
        + user_rows("GERMANY", "DE", "", "ELECTRICITY", 8, {"RESE": 3, "OTHER": 4}))
    data, notes = convert(electricity_long, "Balmorel", definitions=sector_definitions, input_data=users)

    residential = 4 + 3.5 * 5 / 5.0025
    expected = {
        "Final Energy|Residential|Electricity": residential, "Final Energy|Residential": residential,
        "Final Energy|Commercial|Electricity": 1, "Final Energy|Commercial": 1,
        # Industry's total with exogenous hydrogen
        "Final Energy|Industry|Electricity": 2, "Final Energy|Industry": 2 + 2,
        "Final Energy|Other Sector|Electricity": 3, "Final Energy|Other Sector": 3,
        # Their sum, with the heat pump in the individual area, and district heating's demand in the total
        "Final Energy|Residential and Commercial|Electricity": residential + 1 + 3,
        "Final Energy|Residential and Commercial": residential + 1 + 3 + 2,
        "Final Energy|Electricity": 15 + 2 + 3 + 1,
    }
    for variable, twh_value in expected.items():
        assert value(data, variable, 2030) == pytest.approx(twh_value * twh), variable
    for variable in ("Final Energy|Residential|Electricity", "Final Energy|Other Sector"):
        assert is_empty(data, variable, 2030, "Germany"), variable
    assert value(data, "Final Energy|Electricity", 2030, "Germany") == pytest.approx(8 * twh)

    text = " ".join(notes["Note"])
    rese = notes.loc[notes["Variable"] == "Final Energy|Residential|Electricity", "Note"]
    assert rese.str.startswith("Demand User RESE of the Input Data, assumed to be households' electricity").any()
    unruled = notes.loc[notes["Variable"] == "Final Energy|Electricity", "Note"]
    assert unruled.str.startswith("Demand User MYSTERY of the Input Data has no row in the 'demand_users' rules, so "
                                  "its ELECTRICITY demand counts under no Final Energy Sector: 2030: 1.502 TWh in "
                                  "Denmark.").any()
    assert ("The ELECTRICITY demand of the Demand Users in the Input Data is not within 0.1% of the results' "
            "EXOGENOUS demand in Balmorel regions DE of Germany: 2030: 7 TWh against 2030: 8 TWh. They aren't split "
            "by Demand User, as without Input Data.") in text
    # What no sector holds: the unruled user's part and Germany's demand
    sector = notes.loc[notes["Variable"] == "Final Energy|Residential", "Note"]
    assert sector.str.contains("ELECTRICITY 2030: 9.502 TWh in 2 regions: Denmark, Germany").any()


def test_input_data_splits_transport_demand_given_apart(electricity_long: pd.DataFrame,
                                                       sector_definitions: Path) -> None:
    """Where the results give the transport add-on's users apart (EXO_TRANS), the Demand Users
    split EXOGENOUS and EXO_TRANS together, and EXO_TRANS counts under Transportation only
    through its users, e.g. TRANS_EV under Road. A region whose users don't add up to both keeps
    EXO_TRANS under Transportation. EXO_TRANS's note, on its missing distribution losses, goes
    on Final Energy|Electricity where it is split."""
    variables = pd.read_csv(sector_definitions / "variables.csv")
    transport = [f"Final Energy|Transportation|{mode}{carrier}" for mode in ("Bus", "Rail", "Road")
                 for carrier in ("", "|Electricity")]
    pd.concat((variables, pd.DataFrame({"variable": transport, "unit": "EJ/yr"}))).to_csv(
        sector_definitions / "variables.csv", index=False)
    exogenous = (electricity_long["demand_category"] == "EXOGENOUS") & (electricity_long["commodity"] == "ELECTRICITY")
    long = electricity_long.assign(value=electricity_long["value"].where(
        ~exogenous, electricity_long["value"] - electricity_long["country"].map({"DENMARK": 3, "GERMANY": 2})))
    long = pd.concat((long, pd.DataFrame([demand_row(2030, "", "EXO_TRANS", 3, "ELECTRICITY"),
                                          demand_row(2030, "", "EXO_TRANS", 2, "ELECTRICITY", "GERMANY")])))
    users = pd.DataFrame(
        user_rows("DENMARK", "DK1", "", "ELECTRICITY", 10, {"RESE": 6, "TRANS_BUS": 1, "TRANS_TRAINS": 0.5,
                                                           "TRANS_EV": 1.5, "PII": 1}, apart=2)
        + user_rows("DENMARK", "DK2", "", "ELECTRICITY", 5, {"RESE": 4, "TRANS_EV": 1}, apart=1)
        # Off by 12.5%: not split
        + user_rows("GERMANY", "DE", "", "ELECTRICITY", 8, {"RESE": 5, "TRANS_EV": 2}, apart=2))
    data, notes = convert(long, "Balmorel", definitions=sector_definitions, input_data=users)

    expected = {
        "Final Energy|Transportation|Bus|Electricity": 1, "Final Energy|Transportation|Bus": 1,
        "Final Energy|Transportation|Rail|Electricity": 0.5, "Final Energy|Transportation|Rail": 0.5,
        "Final Energy|Transportation|Road|Electricity": 2.5, "Final Energy|Transportation|Road": 2.5,
        # With the electric vehicles' demand (ENDO_EV)
        "Final Energy|Transportation|Electricity": 4 + 2, "Final Energy|Transportation": 4 + 2,
        "Final Energy|Residential|Electricity": 10,
        "Final Energy|Electricity": 15 + 2 + 3 + 1,
    }
    for variable, twh_value in expected.items():
        assert value(data, variable, 2030) == pytest.approx(twh_value * twh), variable
    assert value(data, "Final Energy|Transportation|Electricity", 2030, "Germany") == pytest.approx(2 * twh)
    assert is_empty(data, "Final Energy|Transportation|Road", 2030, "Germany")
    assert value(data, "Final Energy|Electricity", 2030, "Germany") == pytest.approx(8 * twh)

    text = " ".join(notes["Note"])
    assert ("The ELECTRICITY demand of the Demand Users in the Input Data is not within 0.1% of the results' "
            "EXOGENOUS and EXO_TRANS demand in Balmorel regions DE of Germany: 2030: 7 TWh against 2030: 8 TWh."
            ) in text
    lost = "The exogenous electricity demand of the transport add-on's Demand Users, which some versions"
    for variable in ("Final Energy|Electricity", "Final Energy|Transportation|Electricity"):
        assert notes.loc[notes["Variable"] == variable, "Note"].str.startswith(lost).any(), variable
    assert "falls short of its supply by those losses" in text
    # What no sector holds: Germany's exogenous demand only, as Denmark's is all split
    sector = notes.loc[notes["Variable"] == "Final Energy|Residential", "Note"]
    assert sector.str.contains("ELECTRICITY 2030: 6 TWh in Germany").any()


def test_input_data_mismatch_where_split_changes_nothing(on_site_long: pd.DataFrame,
                                                         sector_definitions: Path) -> None:
    """An industry area whose users don't add up to the results gets no Conversion Note, as its
    users count under Industry, which its rows have already."""
    users = pd.DataFrame(user_rows("DENMARK", "DK1", "DK_IND-MT-DH", "HEAT", 5, {"IND-PHH": 2}))
    data, notes = convert(on_site_long, "Balmorel", definitions=sector_definitions, input_data=users)
    unsplit, unsplit_notes = convert(on_site_long, "Balmorel", definitions=sector_definitions)

    assert not notes["Note"].str.contains("is not within 0.1%").any()
    pd.testing.assert_frame_equal(data, unsplit)
    assert len(notes) == len(unsplit_notes)


def individual_users(demand: dict[str, float], results: float = 3) -> pd.DataFrame:
    """The heat Demand Users of the individual area of on_site_long, whose heat units make 3 TWh."""
    return pd.DataFrame(user_rows("DENMARK", "DK1", "DK_IDVU-SPACEHEAT", "HEAT", results, demand))


def test_input_data_splits_individual_areas(on_site_long: pd.DataFrame, sector_definitions: Path) -> None:
    """What an individual area uses with a sector, and its emissions, also count under its heat
    Demand Users' sectors and emissions by their shares of its heat demand; Residential and
    Commercial, which the area's rows have already, and Final Energy, are unchanged. A sector
    variable the snapshot lacks falls back to the sector's Other, as without Input Data."""
    individual = "DK_IDVU-SPACEHEAT"
    long = pd.concat((on_site_long, pd.DataFrame([
        carbon_row("IDVU_BO_WOODCHIPS", "BOILERS", "WOODCHIPS", "emissions", 10, area=individual)])))
    data, notes = convert(long, "Balmorel", definitions=sector_definitions,
                          input_data=individual_users({"RESIDENTIAL": 1.8, "TERTIARY": 1.2}))

    expected = {
        "Final Energy|Residential|Solids|Biomass": 1.5, "Final Energy|Residential|Solids": 1.5,
        "Final Energy|Residential|Other": 0.6, "Final Energy|Residential": 2.1,
        "Final Energy|Commercial|Solids|Biomass": 1, "Final Energy|Commercial|Solids": 1,
        "Final Energy|Commercial|Other": 0.4, "Final Energy|Commercial": 1.4,
        # With district heating's demand, which isn't split
        "Final Energy|Residential and Commercial|Solids|Biomass": 2.5,
        "Final Energy|Residential and Commercial": 3.5 + 6,
        "Final Energy": 2.5 + 1 + 6.25 + 0.75 + 6,
    }
    for variable, twh_value in expected.items():
        assert value(data, variable, 2030) == pytest.approx(twh_value * twh), variable
    for variable, kt in (("Residential", 6), ("Commercial", 4), ("Residential and Commercial", 10)):
        assert value(data, f"Emissions|CO2|Energy|Demand|{variable}", 2030) == pytest.approx(kt / 1e3), variable

    residential = notes.loc[notes["Variable"] == "Final Energy|Residential|Solids", "Note"]
    assert residential.str.startswith("The share of what Balmorel's individual areas use for heat that their Demand "
                                      "User RESIDENTIAL").any()
    other = notes.loc[notes["Variable"] == "Final Energy|Residential|Other", "Note"]
    assert (other == "Reported under Other, as the Definitions Snapshot has no 'Final Energy|Residential|Solar'.").any()


@pytest.mark.parametrize("case", ["unruled", "mismatch"])
def test_individual_areas_split_only_where_users_fit(on_site_long: pd.DataFrame, sector_definitions: Path,
                                                     case: str) -> None:
    """An individual area isn't split where a Demand User with demand has no rule, or where its
    users' demand isn't within 0.1% of the results'; a Conversion Note names it."""
    demand = {"RESIDENTIAL": 1.2, "TERTIARY": 0.8} | ({"GREENHOUSE": 1} if case == "unruled" else {})
    data, notes = convert(on_site_long, "Balmorel", definitions=sector_definitions,
                          input_data=individual_users(demand, 3 if case == "unruled" else 2.5))

    assert is_empty(data, "Final Energy|Residential", 2030)
    assert is_empty(data, "Final Energy|Commercial|Solids", 2030)
    assert value(data, "Final Energy|Residential and Commercial", 2030) == pytest.approx((3.5 + 6) * twh)
    text = " ".join(notes["Note"])
    if case == "unruled":
        assert ("Demand Users GREENHOUSE of HEAT in the Input Data have no row in the 'demand_users' rules, so "
                "Balmorel areas DK_IDVU-SPACEHEAT of Denmark, where they have demand, aren't split by Demand User."
                ) in text
    else:
        assert ("The HEAT demand of the Demand Users in the Input Data is not within 0.1% of the results' EXOGENOUS "
                "demand in Balmorel areas DK_IDVU-SPACEHEAT of Denmark: 2030: 2 TWh against 2030: 2.5 TWh.") in text


def test_carbon_totals(carbon_long: pd.DataFrame, flows: pd.DataFrame, optiflow_rules: pd.DataFrame,
                       fuel_rules: pd.DataFrame, fuel_flows: pd.DataFrame, total_definitions: Path) -> None:
    """Emissions|CO2 sums Balmorel's net emissions and what the OptiFlow Mapping reports under it:
    direct air capture's stored CO2 and the bunkers' fuels. Final Energy counts the bunkers'
    hydrogen too."""
    carried = pd.DataFrame([carbon_row("AROS3_ST_FUELOIL_EXT", "OPTIFLOW", "FUELOIL", "emissions", 1091.1)])
    data, notes = convert(pd.concat((carbon_long, flows, fuel_flows, carried)), "Balmorel",
                          definitions=total_definitions, rules={"optiflow": pd.concat((optiflow_rules, fuel_rules))})

    supply = (50 + 60 - 200 * 0.75) / 1e3
    removal = -80 * 0.5 / 1e3
    bunkers = 0.732 + 0.285 - 0.16
    assert value(data, "Emissions|CO2|Energy|Supply", 2030) == pytest.approx(supply)
    assert value(data, "Emissions|CO2|Energy|Demand|Bunkers", 2030) == pytest.approx(bunkers)
    assert value(data, "Emissions|CO2|Energy|Demand", 2030) == pytest.approx(bunkers)
    assert value(data, "Emissions|CO2|Energy", 2030) == pytest.approx(supply + bunkers)
    assert value(data, "Emissions|CO2", 2030) == pytest.approx(supply + bunkers + removal)
    assert value(data, "Final Energy|Bunkers", 2030) == pytest.approx(10 / 1e3)
    assert value(data, "Final Energy", 2030) == pytest.approx(5 * twh + 10 / 1e3)

    total = notes.loc[notes["Variable"] == "Emissions|CO2", "Note"]
    assert total.str.startswith("Counts only emissions of ELECTRICITY, HEAT in district heating, industry and individual "
                                "areas, HYDROGEN, as Balmorel's results give them, and what the OptiFlow Mapping "
                                "('optiflow' rules) reports under it.").any()


def test_reported_parent_takes_nothing_from_children(carbon_long: pd.DataFrame, flows: pd.DataFrame,
                                                     optiflow_rules: pd.DataFrame, total_definitions: Path) -> None:
    """Where the OptiFlow Mapping reports a variable and variables below it, e.g. all of the
    ships' fuel under Final Energy|Bunkers and each fuel under Final Energy|Bunkers|<fuel>, those
    below count towards the variables below the reported one only, so it and the totals above it
    count every flow once. Carbon Capture|Geological Storage likewise."""
    variables = pd.read_csv(total_definitions / "variables.csv")
    pd.concat((variables, pd.DataFrame({
        "variable": ["Final Energy|Bunkers|Liquids", "Final Energy|Bunkers|Liquids|Biomass"], "unit": "EJ/yr",
    }))).to_csv(total_definitions / "variables.csv", index=False)
    columns = ["from_process", "to_process", "flow", "role", "unit", "variable"]
    rules = pd.concat((optiflow_rules, pd.DataFrame([
        ["Liquid_Hydrogen|Bio_Oil", "Hydrogen_(FC_)?Eff|Oil_Eff", "", "report", "PJ", "Final Energy|Bunkers"],
        ["Bio_Oil", "Oil_Eff", "", "report", "PJ", "Final Energy|Bunkers|Liquids"],
        ["Bio_Oil", "Oil_Eff", "", "report", "PJ", "Final Energy|Bunkers|Liquids|Biomass"],
        ["CO2_Grid", "CO2_Seq", "", "report", "kt CO2", "Carbon Capture|Geological Storage"],
        ["CO2_Grid", "CO2_Seq", "CO2_FLOW_BIO", "report", "kt CO2", "Carbon Capture|Geological Storage|Biomass"],
    ], columns=columns))).fillna("")
    oil = pd.DataFrame([flow_row("Bio_Oil", "Oil_Eff", "BIOOIL_FLOW", 3)])
    data, notes = convert(pd.concat((carbon_long, flows, oil)), "Balmorel", definitions=total_definitions,
                          rules={"optiflow": rules})

    assert value(data, "Final Energy|Bunkers", 2030) == pytest.approx(13 / 1e3)
    assert value(data, "Final Energy|Bunkers|Hydrogen", 2030) == pytest.approx(10 / 1e3)
    assert value(data, "Final Energy|Bunkers|Liquids", 2030) == pytest.approx(3 / 1e3)
    assert value(data, "Final Energy|Bunkers|Liquids|Biomass", 2030) == pytest.approx(3 / 1e3)
    assert value(data, "Final Energy", 2030) == pytest.approx(5 * twh + 13 / 1e3)
    assert value(data, "Carbon Capture|Geological Storage", 2030) == pytest.approx(250 / 1e3)
    assert value(data, "Carbon Capture|Geological Storage|Biomass", 2030) == pytest.approx(150 / 1e3)

    bunkers = notes.loc[notes["Variable"] == "Final Energy|Bunkers", "Note"]
    assert bunkers.str.startswith("The OptiFlow Mapping reports this IAMC Variable itself, so what it reports below it "
                                  "(Final Energy|Bunkers|Hydrogen, Final Energy|Bunkers|Liquids").any()


def test_reported_primary_energy_counts_towards_aggregates(long: pd.DataFrame, flows: pd.DataFrame,
                                                           optiflow_rules: pd.DataFrame,
                                                           primary_definitions: Path) -> None:
    """What the OptiFlow Mapping reports under Primary Energy counts towards the Source's
    aggregates too, as Balmorel's primary energy does: biomass for liquid fuels towards
    Primary Energy|Biomass|Modern, gas for electricity with CCS towards Primary Energy|Fossil and
    its use and CCS levels."""
    variables = pd.read_csv(primary_definitions / "variables.csv")
    pd.concat((variables, pd.DataFrame({"variable": ["Primary Energy|Biomass|Liquids"], "unit": "EJ/yr"}))).to_csv(
        primary_definitions / "variables.csv", index=False)
    columns = ["from_process", "to_process", "flow", "role", "unit", "variable"]
    rules = pd.concat((optiflow_rules, pd.DataFrame([
        ["Wood_Source", "Pyrolysis", "", "report", "PJ", "Primary Energy|Biomass|Liquids"],
        ["Gas_Source", "Gas_CCS_Plant", "", "report", "PJ", "Primary Energy|Gas|Electricity|w/ CCS"],
    ], columns=columns))).fillna("")
    reported = pd.DataFrame([flow_row("Wood_Source", "Pyrolysis", "WOOD_FLOW", 4),
                             flow_row("Gas_Source", "Gas_CCS_Plant", "GAS_FLOW", 2)])
    data, _ = convert(pd.concat((long, flows, reported)), "Balmorel", definitions=primary_definitions,
                      rules={"optiflow": rules})
    without, _ = convert(pd.concat((long, flows)), "Balmorel", definitions=primary_definitions,
                         rules={"optiflow": optiflow_rules})

    def added(variable: str) -> float:
        return value(data, variable, 2030) - (0.0 if is_empty(without, variable, 2030) else value(without, variable, 2030))

    for variable in ["Primary Energy|Biomass|Liquids", "Primary Energy|Biomass", "Primary Energy|Biomass|Modern"]:
        assert added(variable) == pytest.approx(4 / 1e3), variable
    for variable in ["Primary Energy|Gas|Electricity|w/ CCS", "Primary Energy|Gas|Electricity",
                     "Primary Energy|Gas|w/ CCS", "Primary Energy|Gas", "Primary Energy|Fossil",
                     "Primary Energy|Fossil|w/ CCS", "Primary Energy|Fossil|Electricity",
                     "Primary Energy|Fossil|Electricity|w/ CCS"]:
        assert added(variable) == pytest.approx(2 / 1e3), variable
    assert added("Primary Energy") == pytest.approx(6 / 1e3)
    assert added("Primary Energy|Non-Biomass Renewables") == pytest.approx(0.0)


def test_base_optiflow_mapping_primary_energy(carbon_long: pd.DataFrame, flows: pd.DataFrame,
                                              primary_definitions: Path) -> None:
    """The base OptiFlow Mapping counts the biomass OptiFlow's plants take in as Primary Energy by
    what they make, and fossil ship and aircraft fuel where it is used. Reported by use and with
    w/o CCS, they count towards the Source's w/o CCS level and its aggregates too, e.g.
    'Primary Energy|Biomass|Liquids|w/o CCS' towards 'Primary Energy|Biomass|w/o CCS', though the
    stems have no use template for Liquids."""
    variables = pd.read_csv(primary_definitions / "variables.csv")
    pd.concat((variables, pd.DataFrame({"variable": [
        "Primary Energy|Biomass|Liquids", "Primary Energy|Biomass|Liquids|w/o CCS", "Primary Energy|Biomass|Gases",
        "Primary Energy|Biomass|Gases|w/o CCS", "Primary Energy|Oil", "Primary Energy|Oil|w/o CCS",
        "Primary Energy|Oil|Liquids", "Primary Energy|Oil|Liquids|w/o CCS", "Primary Energy|Fossil|Liquids",
        "Primary Energy|Fossil|Liquids|w/o CCS",
    ], "unit": "EJ/yr"}))).to_csv(primary_definitions / "variables.csv", index=False)
    fuels = pd.DataFrame([
        flow_row("Biomass_Solid", "BioFT_30", "BIOMASS_FLOW", 4),
        flow_row("Biomass_Wet", "Digestion_Tank_Manure_30", "BIOMASS_FLOW_MANURE", 1),
        flow_row("MDO_Source", "MDO_Eff", "MDO_FLOW", 2),
        flow_row("Jet_Source", "Aviation_Fuel", "JET_FLOW", 3),
    ])
    data, notes = convert(pd.concat((carbon_long, flows, fuels)), "Balmorel", definitions=primary_definitions)
    without, _ = convert(pd.concat((carbon_long, flows)), "Balmorel", definitions=primary_definitions)

    def added(variable: str) -> float:
        return value(data, variable, 2030) - (0.0 if is_empty(without, variable, 2030) else value(without, variable, 2030))

    for variable in ["Primary Energy|Biomass|Liquids|w/o CCS", "Primary Energy|Biomass|Liquids"]:
        assert added(variable) == pytest.approx(4 / 1e3), variable
    for variable in ["Primary Energy|Biomass|Gases|w/o CCS", "Primary Energy|Biomass|Gases"]:
        assert added(variable) == pytest.approx(1 / 1e3), variable
    for variable in ["Primary Energy|Biomass", "Primary Energy|Biomass|w/o CCS", "Primary Energy|Biomass|Modern",
                     "Primary Energy|Biomass|Modern|w/o CCS"]:
        assert added(variable) == pytest.approx(5 / 1e3), variable
    for variable in ["Primary Energy|Oil|Liquids|w/o CCS", "Primary Energy|Oil|Liquids", "Primary Energy|Oil",
                     "Primary Energy|Oil|w/o CCS", "Primary Energy|Fossil|Liquids",
                     "Primary Energy|Fossil|Liquids|w/o CCS", "Primary Energy|Fossil", "Primary Energy|Fossil|w/o CCS"]:
        assert added(variable) == pytest.approx(5 / 1e3), variable
    assert added("Primary Energy") == pytest.approx(10 / 1e3)
    liquids = notes.loc[notes["Variable"] == "Primary Energy|Biomass|Liquids|w/o CCS", "Note"]
    assert liquids.str.contains("biofuel plants take in").any()


def test_base_optiflow_mapping_secondary_energy(carbon_long: pd.DataFrame, flows: pd.DataFrame,
                                                definitions: Path) -> None:
    """The base OptiFlow Mapping counts the fuels OptiFlow's plants make as Secondary Energy where
    they leave the plants, before they move between countries: Fischer-Tropsch fuel from hydrogen
    where it leaves EFT_Sum, which loses part of what the EFT plants make. Each level is reported
    from its own rows."""
    variables = pd.read_csv(definitions / "variables.csv")
    pd.concat((variables, pd.DataFrame({"variable": [
        "Secondary Energy|Liquids", "Secondary Energy|Liquids|Biomass", "Secondary Energy|Liquids|Hydrogen",
        "Secondary Energy|Gases", "Secondary Energy|Gases|Biomass",
    ], "unit": "EJ/yr"}))).to_csv(definitions / "variables.csv", index=False)
    fuels = pd.DataFrame([
        flow_row("BioFT_H2_30", "BioDiesel_Sum", "BIODIESEL_FLOW", 4),
        flow_row("Methanol_synthesis_TG_30", "BioMethanol_Total", "METHANOL_FLOW_TG", 1),
        flow_row("Ammonia_Synthesis_30", "Ammonia_Buffer", "AMMONIA_FLOW", 2),
        flow_row("EFT_30", "EFT_Sum", "DROPIN_FLOW", 7),
        flow_row("EFT_Sum", "EFT_Diesel_Buffer", "EDIESEL_FLOW", 3),
        flow_row("EFT_Sum", "EFT_Jet_Buffer", "EJET_FLOW", 3),
        flow_row("Transport_Ship_Ammonia", "Ammonia_Buffer", "AMMONIA_FLOW", 5),
        flow_row("Biogas_Upgrading_30", "SNG_Total", "SNG_FLOW", 1.5),
    ])
    data, _ = convert(pd.concat((carbon_long, flows, fuels)), "Balmorel", definitions=definitions)
    without, _ = convert(pd.concat((carbon_long, flows)), "Balmorel", definitions=definitions)

    def added(variable: str) -> float:
        return value(data, variable, 2030) - (0.0 if is_empty(without, variable, 2030) else value(without, variable, 2030))

    assert added("Secondary Energy|Liquids|Biomass") == pytest.approx(5 / 1e3)
    assert added("Secondary Energy|Liquids|Hydrogen") == pytest.approx(8 / 1e3)
    assert added("Secondary Energy|Liquids") == pytest.approx(13 / 1e3)
    for variable in ["Secondary Energy|Gases", "Secondary Energy|Gases|Biomass"]:
        assert added(variable) == pytest.approx(1.5 / 1e3), variable


def test_prices_weighted_by_demand(long: pd.DataFrame, price_definitions: Path) -> None:
    """A country's price is its regions' mean weighted by demand, in the IAMC unit's currency. A
    country without demand has no price, as it would be an artifact of the LP. Years without
    prices stay empty."""
    prices = pd.DataFrame([
        price_row("ELECTRICITY", 50, 30), price_row("ELECTRICITY", 80, 10), price_row("ELECTRICITY", 900, 0),
        price_row("HYDROGEN", 40, 0), price_row("HYDROGEN", 60, 0),
    ])
    data, notes = convert(pd.concat((long, prices)), "Balmorel", definitions=price_definitions,
                          currency={"USD_2010": 2.0})

    assert value(data, "Price|Secondary Energy|Electricity", 2030) == pytest.approx((50 * 30 + 80 * 10) / 40 * 2 / 3.6)
    assert is_empty(data, "Price|Secondary Energy|Hydrogen", 2030)
    assert is_empty(data, "Price|Secondary Energy|Electricity", 2050)
    electricity = notes.loc[notes["Variable"] == "Price|Secondary Energy|Electricity", "Note"]
    assert electricity.str.contains("weighted by their annual electricity demand").any()
    hydrogen = notes.loc[notes["Variable"] == "Price|Secondary Energy|Hydrogen", "Note"]
    assert hydrogen.str.startswith("Not reported for Denmark in 2030: the results give no demand for it there").any()
    # The price of a region without demand is not warned about either
    assert not notes["Note"].str.contains("Average prices above").any()


def test_heat_price_in_district_heating(long: pd.DataFrame, price_definitions: Path) -> None:
    """Heat prices count in district heating areas only; those of other areas are left out
    without a note."""
    prices = pd.DataFrame([
        price_row("HEAT", 30, 10, "DENMARK_A"), price_row("HEAT", 60, 20, "DENMARK_B"),
        price_row("HEAT", 100, 50, "DK_IDVU-SPACEHEAT"),
    ])
    data, notes = convert(pd.concat((long, prices)), "Balmorel", definitions=price_definitions,
                          currency={"USD_2010": 1.0})

    assert value(data, "Price|Secondary Energy|Heat", 2030) == pytest.approx(50 / 3.6)
    assert not notes["Note"].str.contains("price of HEAT", regex=False).any()


def test_high_prices_noted(long: pd.DataFrame, price_definitions: Path) -> None:
    """Average prices beyond the bound in regions with demand are noted but still reported."""
    prices = pd.DataFrame([
        price_row("HEAT", 30, 10, "DENMARK_A"), price_row("HEAT", 2e7, 0, "DENMARK_B"),
        price_row("ELECTRICITY", 50, 30), price_row("ELECTRICITY", -2e4, 1e-3),
    ])
    data, notes = convert(pd.concat((long, prices)), "Balmorel", definitions=price_definitions,
                          currency={"USD_2010": 1.0})

    assert value(data, "Price|Secondary Energy|Heat", 2030) == pytest.approx(30 / 3.6)
    assert value(data, "Price|Secondary Energy|Electricity", 2030) == pytest.approx((50 * 30 - 2e4 * 1e-3) / 30.001 / 3.6)
    high = notes.loc[notes["Note"].str.contains("may be the penalty on an unmet balance"), ["Variable", "Note"]]
    assert list(high["Variable"]) == ["Price|Secondary Energy|Electricity"]
    assert high["Note"].iloc[0].startswith("Average prices above 500 EUR_2016/MWh in magnitude")
    assert "the price of Denmark in 2030" in high["Note"].iloc[0]


def set_price_currency(definitions: Path, currency: str) -> None:
    """Put the small Definitions Snapshot's prices in another currency."""
    variables = pd.read_csv(definitions / "variables.csv")
    prices = variables["variable"].str.startswith("Price|")
    variables.loc[prices, "unit"] = currency + "/" + variables.loc[prices, "unit"].str.split("/", n=1).str[1]
    variables.to_csv(definitions / "variables.csv", index=False)


def test_prices_need_currency(long: pd.DataFrame, price_definitions: Path) -> None:
    """Prices are only reported in currencies that `currency` or the price-level tables value
    Balmorel's money in; Balmorel's own, EUR_2016, needs neither."""
    long = pd.concat((long, pd.DataFrame([price_row("ELECTRICITY", 50, 30)])))
    for unit in ("GBP_2016", "USD_2050"):
        set_price_currency(price_definitions, unit)
        for currency in (None, {"EUR_2020": 1.0}):
            data, notes = convert(long, "Balmorel", definitions=price_definitions, currency=currency)
            assert is_empty(data, "Price|Secondary Energy|Electricity", 2030)
            assert notes["Note"].str.contains(
                f"Not reported, as neither currency nor pybalmorel's price-level tables give a worth in {unit}: "
                "Price|Secondary Energy|Electricity. Pass currency=", regex=False).any()

    set_price_currency(price_definitions, "EUR_2016")
    data, notes = convert(long, "Balmorel", definitions=price_definitions)
    assert value(data, "Price|Secondary Energy|Electricity", 2030) == pytest.approx(50 / 3.6)
    assert not notes["Note"].str.contains("price-level tables").any()


def test_prices_by_price_level_tables(long: pd.DataFrame, price_definitions: Path) -> None:
    """Without a worth from `currency`, prices in EUR or USD of a year pybalmorel's price-level
    tables cover are converted by them: by the euro-area HICP, and for USD by that year's mean
    EUR/USD rate. A worth in `currency` beats the tables."""
    long = pd.concat((long, pd.DataFrame([price_row("ELECTRICITY", 50, 30)])))
    hicp, usd_per_eur = pricelevel.hicp_euro_area, pricelevel.usd_per_eur
    # The common definitions' USD_2010 (docs/adr/0017)
    assert usd_per_eur[2010] * hicp[2010] / hicp[2016] == pytest.approx(1.2319, abs=1e-4)
    for unit, worth in (("USD_2016", usd_per_eur[2016]), ("EUR_2020", hicp[2020] / hicp[2016]),
                        ("USD_2020", usd_per_eur[2020] * hicp[2020] / hicp[2016]),
                        ("USD_2010", usd_per_eur[2010] * hicp[2010] / hicp[2016])):
        set_price_currency(price_definitions, unit)
        data, notes = convert(long, "Balmorel", definitions=price_definitions)
        assert value(data, "Price|Secondary Energy|Electricity", 2030) == pytest.approx(50 / 3.6 * worth)
        assert notes["Note"].str.contains(
            f"Converted from EUR_2016 (Balmorel's money) to {unit} by pybalmorel's price-level tables", regex=False).any()
        assert notes["Note"].str.contains(f"one EUR_2016 is worth {worth:.4g} {unit}", regex=False).any()

        data, notes = convert(long, "Balmorel", definitions=price_definitions, currency={unit: 2.0})
        assert value(data, "Price|Secondary Energy|Electricity", 2030) == pytest.approx(50 / 3.6 * 2.0)
        assert not notes["Note"].str.contains("price-level tables").any()


def test_money_factor() -> None:
    assert money_factor("money/MWh", "USD_2010/GJ", {"USD_2010": 1.1}) == pytest.approx(1.1 / 3.6)
    assert money_factor("money/t CO2", "USD_2010/t CO2", {"USD_2010": 1.1}) == pytest.approx(1.1)
    # A currency is matched as a whole name
    assert money_factor("money/MWh", "USD_2010/GJ", {"USD": 1.0}) is None
    assert money_factor("money/MWh", "USD_2010/GJ", None) is None


def test_carbon_price(carbon_long: pd.DataFrame, price_definitions: Path) -> None:
    """The carbon price is the CO2 tax over the emissions of the units that pay it, leaving out
    units with negative emissions and those that carry OptiFlow's results. A unit that emits
    without paying is noted, not counted."""
    taxes = pd.DataFrame([
        tax_row("GNR_CC_NGASCCS", "CONDENSING", "NATGAS", 50 * 75e-3),
        tax_row("GNR_BO_NGAS", "BOILERS", "NATGAS", 60 * 75e-3),
        tax_row("GNR_ST_WOODCHIPS_CCS", "CHP-EXTRACTION", "WOODCHIPS", 0.0),
        carbon_row("AROS3_ST_STRAW", "OPTIFLOW", "STRAW", "emissions", 10),
        tax_row("AROS3_ST_STRAW", "OPTIFLOW", "STRAW", 10 * 200e-3),
    ])
    data, notes = convert(pd.concat((carbon_long, taxes)), "Balmorel", definitions=price_definitions,
                          currency={"USD_2010": 1.2})
    assert value(data, "Price|Carbon", 2030) == pytest.approx(75 * 1.2)
    assert not notes["Note"].str.contains("different CO2 tax rates").any()

    untaxed = pd.DataFrame([carbon_row("GNR_ENG_NGAS", "ENGINE", "NATGAS", "emissions", 10),
                            tax_row("GNR_ENG_NGAS", "ENGINE", "NATGAS", 0.0)])
    data, notes = convert(pd.concat((carbon_long, taxes, untaxed)), "Balmorel", definitions=price_definitions,
                          currency={"USD_2010": 1.2})
    assert value(data, "Price|Carbon", 2030) == pytest.approx(75 * 1.2)
    assert notes["Note"].str.contains("Emitting units pay different CO2 tax rates (2030: 0 to 75 money/t CO2)",
                                      regex=False).any()


def test_carbon_price_without_tax(carbon_long: pd.DataFrame, price_definitions: Path) -> None:
    """Without CO2 tax there is no carbon price, in a scenario or in some of its years."""
    data, notes = convert(carbon_long, "Balmorel", definitions=price_definitions, currency={"USD_2010": 1.0})
    assert is_empty(data, "Price|Carbon", 2030)
    assert notes["Note"].str.startswith("Carbon price not reported: no unit pays CO2 tax in the results.").any()

    later = pd.DataFrame([
        tax_row("GNR_BO_NGAS", "BOILERS", "NATGAS", 60 * 75e-3),
        carbon_row("GNR_BO_NGAS", "BOILERS", "NATGAS", "emissions", 40, year=2050),
        tax_row("GNR_BO_NGAS", "BOILERS", "NATGAS", 0.0, year=2050),
    ] + unit_rows("S1", 2050, "DENMARK", "GNR_BO_NGAS", "BOILERS", "NATGAS", 1, 2, "HEAT"))
    data, notes = convert(pd.concat((carbon_long, later)), "Balmorel", definitions=price_definitions,
                          currency={"USD_2010": 1.0})
    assert value(data, "Price|Carbon", 2030) == pytest.approx(75)
    assert is_empty(data, "Price|Carbon", 2050)
    assert (notes["Note"] == "Carbon price not reported for 2050: no unit pays CO2 tax in 2050.").any()


additions_names = [
    "Capacity Additions|Electricity", "Capacity Additions|Electricity|Gas",
    "Capacity Additions|Electricity|Gas|w/o CCS", "Capacity Additions|Electricity|Wind",
    "Capacity Additions|Electricity|Wind|Onshore", "Capacity Additions|Electricity|Wind|Offshore",
    "Capacity Additions|Heat", "Capacity Additions|Heat|Gas", "Capacity Additions|Hydrogen",
    "Capacity Additions|Hydrogen|Electricity",
]


@pytest.fixture
def additions_definitions(definitions: Path) -> Path:
    """The small Definitions Snapshot with Capacity Additions (GW/yr)."""
    variables = pd.read_csv(definitions / "variables.csv")
    additions = pd.DataFrame({"variable": additions_names, "unit": "GW/yr"})
    pd.concat((variables, additions)).to_csv(definitions / "variables.csv", index=False)
    return definitions


def capacity_row(year: int, unit_name: str, tech_type: str, fuel: str, category: str, value: float,
                 commodity: str = "ELECTRICITY") -> dict:
    """A long-table row of one Danish unit's capacity (GW) of one G_CAP_YCRAF category in scenario S1."""
    return {"scenario": "S1", "year": year, "country": "DENMARK", "area": "DENMARK_A", "unit_name": unit_name,
            "tech_type": tech_type, "fuel": fuel, "commodity": commodity, "demand_category": category,
            "quantity": "capacity", "value_unit": "GW", "value": value}


@pytest.fixture
def capacity_long() -> pd.DataFrame:
    """Danish capacity by G_CAP_YCRAF category in 2030, 2040 and 2050:

    - Onshore wind: 3, 4 and 5 GW exogenous, and 2 GW invested in by 2040, 5 by 2050.
    - Offshore wind: 4 GW invested in by 2050.
    - Gas: 2 GW exogenous, 1 of it decommissioned by 2050, and 4 GW invested in by 2030, a 3 GW
      vintage of which reaches the end of its lifetime by 2040.
    - A gas boiler in district heating: 1 GW invested in by 2030 and 2040, 3 by 2050.
    - An electrolyser: 1 GW invested in throughout.
    - A backup unit and a hydrogen import unit, both invested in more and more.
    """
    invested = {
        ("GNR_WT_ON", "WIND-ON", "WIND", "ELECTRICITY"): {2040: 2, 2050: 5},
        ("GNR_WT_OFF", "WIND-OFF", "WIND", "ELECTRICITY"): {2050: 4},
        ("GNR_CC_NGAS", "CONDENSING", "NATGAS", "ELECTRICITY"): {2030: 4, 2040: 1, 2050: 1},
        ("GNR_BO_NGAS", "BOILERS", "NATGAS", "HEAT"): {2030: 1, 2040: 1, 2050: 3},
        ("GNR_ELYS", "ELECTROLYZER", "ELECTRIC", "HYDROGEN"): {2030: 1, 2040: 1, 2050: 1},
        ("GNR_BACKUP_ELECTRICITY", "CONDENSING", "NATGAS", "ELECTRICITY"): {2040: 50, 2050: 100},
        ("GNR_H2_IMPORT", "ELECTROLYZER", "IMPORT_H2", "HYDROGEN"): {2040: 5, 2050: 10},
    }
    rows = [capacity_row(year, unit_name, tech_type, fuel, "ENDOGENOUS", capacity, commodity)
            for (unit_name, tech_type, fuel, commodity), by_year in invested.items()
            for year, capacity in by_year.items()]
    for year, wind in ((2030, 3), (2040, 4), (2050, 5)):
        rows.append(capacity_row(year, "GNR_WT_ON", "WIND-ON", "WIND", "EXOGENOUS", wind))
        rows.append(capacity_row(year, "GNR_CC_NGAS", "CONDENSING", "NATGAS", "EXOGENOUS", 2))
    rows.append(capacity_row(2050, "GNR_CC_NGAS", "CONDENSING", "NATGAS", "DECOMMISSIONING", -1))
    return pd.DataFrame(rows)


def test_capacity_additions(capacity_long: pd.DataFrame, additions_definitions: Path) -> None:
    """Additions are the rises in invested capacity per year between model years. Falls, exogenous
    capacity, backup and import units add nothing, and the first model year is left empty."""
    data, notes = convert(capacity_long, "Balmorel", definitions=additions_definitions)

    # Capacity stays net of every category
    assert value(data, "Capacity|Electricity", 2050) == pytest.approx(5 + 5 + 4 + (2 - 1 + 1))
    assert is_empty(data, "Capacity Additions|Electricity", 2030)
    assert value(data, "Capacity Additions|Electricity", 2040) == pytest.approx(2 / 10)
    assert value(data, "Capacity Additions|Electricity", 2050) == pytest.approx((5 - 2) / 10 + 4 / 10)
    assert value(data, "Capacity Additions|Electricity|Wind|Onshore", 2050) == pytest.approx(3 / 10)
    # A model year without additions under a variable that has some is 0
    assert value(data, "Capacity Additions|Electricity|Wind|Offshore", 2040) == 0.0
    assert value(data, "Capacity Additions|Electricity|Wind|Offshore", 2050) == pytest.approx(4 / 10)
    assert value(data, "Capacity Additions|Electricity|Gas|w/o CCS", 2040) == 0.0
    assert value(data, "Capacity Additions|Heat|Gas", 2050) == pytest.approx(2 / 10)
    assert value(data, "Capacity Additions|Hydrogen", 2050) == 0.0
    assert set(data.loc[data["Variable"].str.startswith("Capacity Additions"), "Unit"]) == {"GW/yr"}

    assert (notes["Note"] == "Capacity Additions are left empty in 2030, the first model year, as there is no "
            "earlier model year to tell what was added by then.").any()
    stem_notes = notes[notes["Note"].str.startswith("New installations per year")]
    # Hydrogen adds nothing, so it gets no note
    assert sorted(stem_notes["Variable"]) == ["Capacity Additions|Electricity", "Capacity Additions|Heat"]


def test_capacity_additions_without_invested_capacity(long: pd.DataFrame, additions_definitions: Path) -> None:
    """Capacity without categories, or only exogenous capacity, gives no additions and no note."""
    data, notes = convert(long, "Balmorel", definitions=additions_definitions)
    assert not data["Variable"].str.startswith("Capacity Additions").any()
    assert not notes["Note"].str.contains("Capacity Additions").any()


def test_capacity_additions_of_combined_runs(capacity_long: pd.DataFrame, additions_definitions: Path) -> None:
    """Balmorel scenarios combined into one IAMC Scenario each leave their first model year empty,
    rather than taking what was added from the other."""
    later_run = capacity_long.assign(scenario="S2", year=capacity_long["year"] + 5)
    data, notes = convert(pd.concat((capacity_long, later_run)), "Balmorel", scenarios={"S1": "LTS", "S2": "LTS"},
                          definitions=additions_definitions)

    assert is_empty(data, "Capacity Additions|Electricity", 2030)
    assert is_empty(data, "Capacity Additions|Electricity", 2035)
    assert value(data, "Capacity Additions|Electricity", 2045) == pytest.approx(2 / 10)
    assert value(data, "Capacity Additions|Electricity", 2055) == pytest.approx(7 / 10)
    assert notes["Note"].str.startswith("Capacity Additions are left empty in 2030, 2035, the first model years of "
                                        "its Balmorel scenarios").any()


@pytest.fixture
def intensity_definitions(definitions: Path) -> Path:
    """The small Definitions Snapshot with the emission intensity of electricity."""
    variables = pd.read_csv(definitions / "variables.csv")
    intensity = pd.DataFrame({"variable": ["Emission Intensity|CO2|Energy|Supply|Electricity"], "unit": ["Mt CO2/EJ"]})
    pd.concat((variables, intensity)).to_csv(definitions / "variables.csv", index=False)
    return definitions


def test_emission_intensity(long: pd.DataFrame, intensity_definitions: Path) -> None:
    """The emissions of electricity per electricity made; 0 in a year without emissions."""
    emissions = pd.DataFrame([carbon_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", "emissions", 100)])
    data, notes = convert(pd.concat((long, emissions)), "Balmorel", definitions=intensity_definitions)

    intensity = "Emission Intensity|CO2|Energy|Supply|Electricity"
    assert value(data, intensity, 2030) == pytest.approx((100 / 1e3) / ((10 + 5 + 6 + 12 + 1 + 1) * twh))
    assert value(data, intensity, 2050) == 0.0
    assert data.loc[data["Variable"] == intensity, "Unit"].tolist() == ["Mt CO2/EJ"]
    assert notes.loc[notes["Variable"] == intensity, "Note"].str.startswith(
        "Emissions|CO2|Energy|Supply|Electricity per Secondary Energy|Electricity.").any()

    # Without emissions in the results, there is no intensity
    data, _ = convert(long, "Balmorel", definitions=intensity_definitions)
    assert intensity not in set(data["Variable"])


def test_ratios_where_parts_are_missing() -> None:
    """A ratio is empty where its denominator is 0 or either part is withheld, uses 0 for a
    numerator reported only in other regions or years, and is left out for a scenario without
    numerator."""
    variables = pd.DataFrame({"variable": ["A", "B", "A per B"], "unit": ["Mt CO2/yr", "EJ/yr", "Mt CO2/EJ"]})
    ratios = pd.DataFrame([{"variable": "A per B", "numerator": "A", "denominator": "B", "note": "Divided."}])
    data = pd.DataFrame([
        ("S1", "Denmark", "A", 2030, 2.0), ("S1", "Denmark", "B", 2030, 4.0),
        ("S1", "Germany", "B", 2030, 4.0),
        ("S1", "Denmark", "A", 2050, 1.0), ("S1", "Denmark", "B", 2050, 0.0),
        ("S1", "Germany", "A", 2050, np.nan), ("S1", "Germany", "B", 2050, 2.0),
        ("S2", "Denmark", "B", 2030, 4.0),
    ], columns=["Scenario", "Region", "Variable", "Year", "Value"]).assign(Unit="")
    notes = []
    ratio = derive_ratios(data, ratios, variables, notes)
    ratio = ratio[ratio["Variable"] == "A per B"].set_index(["Scenario", "Region", "Year"])["Value"]

    assert ratio[("S1", "Denmark", 2030)] == pytest.approx(0.5)
    assert ratio[("S1", "Germany", 2030)] == 0.0
    assert np.isnan(ratio[("S1", "Denmark", 2050)])
    assert np.isnan(ratio[("S1", "Germany", 2050)])
    assert "S2" not in ratio.index.get_level_values("Scenario")
    assert [(entry["Scenario"], entry["Variable"], entry["Note"]) for entry in notes] == [("S1", "A per B", "Divided.")]

    variables.loc[variables["variable"] == "A per B", "unit"] = "Mt CO2/yr"
    with pytest.raises(Exception, match="gives 'Mt CO2/EJ'"):
        derive_ratios(data, ratios, variables, [])


def test_ratio_rules_are_checked(intensity_definitions: Path) -> None:
    """Ratios whose names the snapshot lacks, or whose unit isn't the numerator's per the
    denominator's, are listed."""
    ratios = pd.DataFrame([
        {"variable": "Emission Intensity|CO2|Energy|Supply|Moonlight",
         "numerator": "Emissions|CO2|Energy|Supply|Electricity", "denominator": "Secondary Energy|Electricity"},
        {"variable": "Emission Intensity|CO2|Energy|Supply|Electricity",
         "numerator": "Emissions|CO2|Energy|Supply|Heat", "denominator": "Capacity|Electricity"},
    ])
    problems = check_rules(intensity_definitions, {"ratios": ratios})

    listed = problems[problems["table"] == "ratios"].set_index("value")["problem"]
    assert sorted(listed.index) == ["Emission Intensity|CO2|Energy|Supply|Electricity",
                                    "Emission Intensity|CO2|Energy|Supply|Moonlight"]
    assert "are not IAMC Variables" in listed["Emission Intensity|CO2|Energy|Supply|Moonlight"]
    assert "unit 'Mt CO2/EJ' is not that of" in listed["Emission Intensity|CO2|Energy|Supply|Electricity"]


#%% ------------------------------- ###
###   New Plants and Investment     ###
### ------------------------------- ###

plant_segments = ["", "|Gas", "|Gas|w/o CCS", "|Wind", "|Wind|Onshore", "|Wind|Offshore", "|Biomass",
                  "|Biomass|w/o CCS"]
plant_names = (
    [f"{stem}|Electricity{segment}" for stem in ("Capital Cost", "Efficiency", "Lifetime")
     for segment in plant_segments[1:]]
    + [f"{stem}|{commodity}{segment}" for stem in ("Capital Cost", "Efficiency", "Lifetime")
       for commodity, segment in (("Heat", ""), ("Heat", "|Gas"), ("Heat", "|Electricity"), ("Hydrogen", ""),
                                  ("Hydrogen", "|Electricity"))]
)
investment_names = (
    ["Investment|Energy Supply", "Investment|Energy Supply|Electricity|Storage",
     "Investment|Energy Supply|Electricity|Transmission and Distribution", "Investment|Energy Supply|Heat",
     "Investment|Energy Supply|Heat|Gas", "Investment|Energy Supply|Hydrogen",
     "Investment|Energy Supply|Hydrogen|Electricity"]
    + [f"Investment|Energy Supply|Electricity{segment}" for segment in plant_segments]
)
plant_units = {"Capital Cost": "USD_2010/kW", "Efficiency": "%", "Lifetime": "years",
               "Investment": "billion USD_2010/yr"}


@pytest.fixture
def plant_definitions(additions_definitions: Path) -> Path:
    """The small Definitions Snapshot with Capacity Additions and some New-Plant Parameters and
    Investment, without Capital Cost|Electricity (Efficiency, Lifetime) roots, as the common
    definitions have them."""
    variables = pd.read_csv(additions_definitions / "variables.csv")
    names = plant_names + investment_names
    plants = pd.DataFrame({"variable": names, "unit": [plant_units[name.split("|")[0]] for name in names]})
    pd.concat((variables, plants)).to_csv(additions_definitions / "variables.csv", index=False)
    return additions_definitions


@pytest.fixture
def plant_long(capacity_long: pd.DataFrame) -> pd.DataFrame:
    """capacity_long, with:

    - A back-pressure wood chip plant invested in by 2030, of 1 GW electric and 2 GW heat.
    - A heat pump in district heating, 0.5 GW invested in by 2030.
    - A gas boiler in an individual area, 1 GW invested in by 2050.
    - Electricity storage, 0.1 GW invested in by 2050.
    - Output and fuel input of the gas plant and onshore wind, for the efficiency check.
    """
    rows = [
        capacity_row(2030, "GNR_BP_WOOD", "CHP-BACK-PRESSURE", "WOODCHIPS", "ENDOGENOUS", 1),
        capacity_row(2030, "GNR_BP_WOOD", "CHP-BACK-PRESSURE", "WOODCHIPS", "ENDOGENOUS", 2, "HEAT"),
        capacity_row(2030, "GNR_HP_ELEC", "HEAT-PUMP", "ELECTRIC", "ENDOGENOUS", 0.5, "HEAT"),
        capacity_row(2050, "GNR_BO_NGAS_IDVU", "BOILERS", "NATGAS", "ENDOGENOUS", 1, "HEAT")
        | {"area": "DK_IDVU-SPACEHEAT"},
        capacity_row(2050, "GNR_ESTO", "INTRASEASONAL-ELECT-STORAGE", "ELECTRIC", "ENDOGENOUS", 0.1),
    ]
    rows += unit_rows("S1", 2030, "DENMARK", "GNR_CC_NGAS", "CONDENSING", "NATGAS", None, 6)
    rows += unit_rows("S1", 2050, "DENMARK", "GNR_WT_ON", "WIND-ON", "WIND", None, 6)
    rows += [input_row("GNR_CC_NGAS", "CONDENSING", "NATGAS", 10, area="DENMARK_A"),
             input_row("GNR_WT_ON", "WIND-ON", "WIND", 6, 2050, area="DENMARK_A")]
    return pd.concat((capacity_long, pd.DataFrame(rows)), ignore_index=True)


@pytest.fixture
def technology() -> dict[str, pd.DataFrame]:
    """The tables read_technology_data would give for plant_long, with costs in Mmoney/MW (per
    MWh of storage). Onshore wind costs 1.0 in DENMARK_A by GINVCOST, rather than GDATA's 1.2.
    The line from DK1 to DE4 rises from 1 to 2 GW by 2050, as does the one back; a line within
    Denmark rises without a cost."""
    units = pd.DataFrame([
        ("GNR_WT_ON", 1.2, 1.0, np.nan, 25, np.nan),
        ("GNR_WT_OFF", 2.0, 1.0, np.nan, 30, np.nan),
        ("GNR_CC_NGAS", 0.8, 0.6, np.nan, 25, np.nan),
        ("GNR_BO_NGAS", 0.1, 1.0, np.nan, 20, np.nan),
        ("GNR_BO_NGAS_IDVU", 0.2, 1.0, np.nan, 20, np.nan),
        ("GNR_ELYS", 0.7, 0.7, np.nan, 15, np.nan),
        ("GNR_BP_WOOD", 3.0, 0.9, 0.5, 30, np.nan),
        ("GNR_HP_ELEC", 0.9, 3.0, np.nan, 20, np.nan),
        ("GNR_ESTO", 0.2, 0.9, np.nan, 15, 4),
    ], columns=["unit_name", "investment_cost", "efficiency", "power_heat_ratio", "lifetime",
                "storage_hours"]).assign(scenario="S1")
    areas = pd.DataFrame([("DENMARK_A", "GNR_WT_ON", 1.0, np.nan)],
                         columns=["area", "unit_name", "investment_cost", "efficiency_rate"]).assign(scenario="S1")
    lines = pd.DataFrame([
        (year, country, sending, receiving, capacity, cost)
        for year, capacity in ((2030, 1), (2040, 1), (2050, 2))
        for country, sending, receiving, cost in (("DENMARK", "DK1", "DE4", 0.5), ("GERMANY", "DE4", "DK1", 0.5),
                                                  ("DENMARK", "DK1", "DK2", np.nan))
    ], columns=["year", "country", "balmorel_region", "to_balmorel_region", "value", "cost"]).assign(
        scenario="S1", demand_category="ENDOGENOUS", value_unit="GW")
    files = pd.DataFrame({"scenario": ["S1"], "file": ["S1_input_data.gdx"]})
    return {"units": units, "areas": areas, "lines": lines, "files": files}


def test_new_plant_parameters(plant_long: pd.DataFrame, plant_definitions: Path,
                              technology: dict[str, pd.DataFrame]) -> None:
    """Capital Cost, Efficiency and Lifetime are means over the units built, weighted by their
    capacity additions, or in the first model year by their invested capacity; parents are
    means too, and years without new plants stay empty."""
    data, notes = convert(plant_long, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0},
                          technology_data=technology)

    # First model year: invested capacity weighs; GDATA's cost in Mmoney/MW is 1000 money/kW
    assert value(data, "Capital Cost|Electricity|Gas", 2030) == pytest.approx(0.8 * 1e3 * 2)
    assert value(data, "Efficiency|Electricity|Gas", 2030) == pytest.approx(60)
    # Back-pressure CHP: per kW electric, its electrical efficiency, under Electricity only
    assert value(data, "Capital Cost|Electricity|Biomass", 2030) == pytest.approx(3.0 * 1e3 * 2)
    assert value(data, "Efficiency|Electricity|Biomass", 2030) == pytest.approx(90 * 0.5 / 1.5)
    # Heat pumps report their COP, and the CHP's heat counts under no Heat variable
    assert value(data, "Efficiency|Heat|Electricity", 2030) == pytest.approx(300)
    assert value(data, "Capital Cost|Heat", 2030) == pytest.approx((1 * 0.1 + 0.5 * 0.9) / 1.5 * 1e3 * 2)
    # Electrolysers: per kW of hydrogen
    assert value(data, "Capital Cost|Hydrogen|Electricity", 2030) == pytest.approx(0.7 / 0.7 * 1e3 * 2)
    assert value(data, "Efficiency|Hydrogen", 2030) == pytest.approx(70)

    # Later years: capacity additions weigh; GINVCOST beats GDATA
    assert value(data, "Capital Cost|Electricity|Wind|Onshore", 2040) == pytest.approx(1.0 * 1e3 * 2)
    assert value(data, "Capital Cost|Electricity|Wind", 2050) == pytest.approx((0.3 * 1.0 + 0.4 * 2.0) / 0.7 * 2e3)
    assert value(data, "Lifetime|Electricity|Wind", 2050) == pytest.approx((0.3 * 25 + 0.4 * 30) / 0.7)
    # Nothing built: empty, not 0
    assert is_empty(data, "Capital Cost|Electricity|Gas", 2040)
    assert is_empty(data, "Capital Cost|Hydrogen", 2050)
    # Wind has no efficiency; storage none of the three
    assert not data["Variable"].str.startswith("Efficiency|Electricity|Wind").any()
    assert value(data, "Capital Cost|Electricity|Wind", 2050) == pytest.approx(1100 / 0.7 * 2)
    # The individual area's boiler isn't district heating
    assert value(data, "Capital Cost|Heat|Gas", 2050) == pytest.approx(0.1 * 1e3 * 2)

    units = data.drop_duplicates("Variable").set_index("Variable")["Unit"]
    assert units["Capital Cost|Heat"] == "USD_2010/kW"
    assert units["Efficiency|Heat"] == "%"
    assert units["Lifetime|Heat"] == "years"
    assert notes["Note"].str.contains("The efficiencies of the 2 units that could be checked").any()
    assert notes["Note"].str.contains("come from the Input Data in 'S1_input_data.gdx'").any()


def test_investment(plant_long: pd.DataFrame, plant_definitions: Path, technology: dict[str, pd.DataFrame]) -> None:
    """Investment is capacity additions times cost, empty in the first model year; storage counts
    its hours, and a line half its cost to each end's country."""
    data, notes = convert(plant_long, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0},
                          technology_data=technology)
    billion = 1e-3 * 2

    assert is_empty(data, "Investment|Energy Supply", 2030)
    wind = 300 * 1.0 + 400 * 2.0
    assert value(data, "Investment|Energy Supply|Electricity|Wind", 2050) == pytest.approx(wind * billion)
    assert value(data, "Investment|Energy Supply|Electricity|Wind|Offshore", 2040) == 0.0
    storage = 10 * 4 * 0.2
    assert value(data, "Investment|Energy Supply|Electricity|Storage", 2050) == pytest.approx(storage * billion)
    line = 100 * 0.5 * 0.5
    transmission = "Investment|Energy Supply|Electricity|Transmission and Distribution"
    assert value(data, transmission, 2050) == pytest.approx(line * billion)
    assert value(data, transmission, 2050, "Germany") == pytest.approx(line * billion)
    assert value(data, transmission, 2040) == 0.0
    heat = 200 * 0.1
    assert value(data, "Investment|Energy Supply|Heat", 2050) == pytest.approx(heat * billion)
    assert value(data, "Investment|Energy Supply|Electricity", 2050) == pytest.approx(
        (wind + storage + line) * billion)
    assert value(data, "Investment|Energy Supply", 2050) == pytest.approx((wind + storage + line + heat) * billion)
    assert value(data, "Investment|Energy Supply", 2050, "Germany") == pytest.approx(line * billion)
    assert set(data.loc[data["Variable"].str.startswith("Investment"), "Unit"]) == {"billion USD_2010/yr"}

    texts = notes["Note"]
    assert texts.str.contains("give no XINVCOST for lines whose invested capacity rose: DK1-DK2").any()
    assert texts.str.contains("Not reported: investment of HEAT in individual areas (2050: 20 MEUR_2016/yr)",
                              regex=False).any()
    total = notes.loc[notes["Variable"] == "Investment|Energy Supply", "Note"]
    assert total.str.startswith("Counts only investment of ELECTRICITY, HEAT in district heating areas, HYDROGEN; "
                                "and investment in storage of ELECTRICITY; and investment in transmission of "
                                "ELECTRICITY, as Balmorel's results and Input Data give them.").any()


def test_no_new_plants_without_input_data(plant_long: pd.DataFrame, plant_definitions: Path) -> None:
    """Without Input Data, none of the four families is reported, and no note says so."""
    data, notes = convert(plant_long, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0})
    assert not data["Variable"].str.startswith(("Capital Cost", "Efficiency", "Lifetime", "Investment")).any()
    assert not notes["Note"].str.contains("Input Data").any()


def test_input_data_lacking_a_built_unit_are_withheld(plant_long: pd.DataFrame, plant_definitions: Path,
                                                      technology: dict[str, pd.DataFrame]) -> None:
    """Input Data that lack a unit Balmorel built are another run's, so none of the four families
    is reported for that Balmorel scenario, in any model year."""
    technology["units"] = technology["units"][technology["units"]["unit_name"] != "GNR_WT_OFF"]
    data, notes = convert(plant_long, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0},
                          technology_data=technology)

    assert not data["Variable"].str.startswith(("Capital Cost", "Efficiency", "Lifetime", "Investment")).any()
    assert data["Variable"].str.startswith("Capacity Additions").any()
    withheld = notes.loc[notes["Note"].str.contains("are not reported for Balmorel scenario S1"), "Note"]
    assert len(withheld) == 1
    assert "lacks units Balmorel built: GNR_WT_OFF" in withheld.iloc[0]
    assert not notes["Note"].str.contains("come from the Input Data").any()


def test_model_year_whose_efficiency_is_off_is_withheld(plant_long: pd.DataFrame, plant_definitions: Path,
                                                        technology: dict[str, pd.DataFrame]) -> None:
    """A model year whose results don't match the efficiencies in the Input Data leaves the four
    families empty there; the other model years are reported, still weighted by the capacity
    added since the year withheld."""
    units = technology["units"]
    units.loc[units["unit_name"] == "GNR_CC_NGAS", "efficiency"] = 0.5
    data, notes = convert(plant_long, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0},
                          technology_data=technology)

    for variable in ("Capital Cost|Electricity|Gas", "Capital Cost|Electricity|Biomass", "Efficiency|Heat|Electricity",
                     "Lifetime|Electricity", "Investment|Energy Supply"):
        assert is_empty(data, variable, 2030), variable
    assert value(data, "Capital Cost|Electricity|Wind|Onshore", 2040) == pytest.approx(1.0 * 1e3 * 2)
    assert value(data, "Capital Cost|Electricity|Wind", 2050) == pytest.approx((0.3 * 1.0 + 0.4 * 2.0) / 0.7 * 2e3)
    assert value(data, "Investment|Energy Supply|Electricity|Wind", 2050) == pytest.approx((300 + 800) * 1e-3 * 2)
    transmission = "Investment|Energy Supply|Electricity|Transmission and Distribution"
    assert value(data, transmission, 2050) == pytest.approx(100 * 0.5 * 0.5 * 1e-3 * 2)

    withheld = notes.loc[notes["Note"].str.contains("are not reported for Balmorel scenario S1"), "Note"]
    assert len(withheld) == 1
    assert "S1 in 2030, as its results there don't match" in withheld.iloc[0]
    assert "GNR_CC_NGAS in DENMARK_A, 2030: 1.2" in withheld.iloc[0]
    assert notes["Note"].str.contains("The efficiencies of the 1 units that could be checked in the other model "
                                      "years").any()


def test_withheld_run_leaves_its_years_empty(plant_long: pd.DataFrame, plant_definitions: Path,
                                             technology: dict[str, pd.DataFrame]) -> None:
    """Of Balmorel scenarios combined into one IAMC Scenario, a withheld one leaves its own model
    years empty."""
    later_run = plant_long.assign(scenario="S2", year=plant_long["year"] + 5)
    lacking = technology["units"].assign(scenario="S2")
    lacking = lacking[lacking["unit_name"] != "GNR_WT_OFF"]
    technology = technology | {"units": pd.concat((technology["units"], lacking)),
                               "files": pd.DataFrame({"scenario": ["S1", "S2"], "file": ["S1.gdx", "S2.gdx"]})}
    data, notes = convert(pd.concat((plant_long, later_run)), "Balmorel", scenarios={"S1": "LTS", "S2": "LTS"},
                          definitions=plant_definitions, currency={"USD_2010": 2.0}, technology_data=technology)

    assert value(data, "Capital Cost|Electricity|Gas", 2030) == pytest.approx(1600)
    assert is_empty(data, "Capital Cost|Electricity|Gas", 2035)
    assert value(data, "Investment|Energy Supply", 2050) > 0
    assert is_empty(data, "Investment|Energy Supply", 2055)
    assert notes["Note"].str.contains("are not reported for Balmorel scenario S2").any()


def test_costless_units_count_as_zero(plant_long: pd.DataFrame, plant_definitions: Path,
                                      technology: dict[str, pd.DataFrame]) -> None:
    """A unit without investment cost weighs in the means as costing 0, with a note; one without
    lifetime is left out of them, with a note."""
    units = technology["units"]
    units.loc[units["unit_name"] == "GNR_WT_OFF", "investment_cost"] = 0.0
    units.loc[units["unit_name"] == "GNR_WT_ON", "lifetime"] = np.nan
    data, notes = convert(plant_long, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0},
                          technology_data=technology)

    assert value(data, "Capital Cost|Electricity|Wind", 2050) == pytest.approx(0.3 * 1.0 / 0.7 * 2e3)
    assert value(data, "Lifetime|Electricity|Wind", 2050) == pytest.approx(30)
    assert notes["Note"].str.contains("Counted as costing nothing, as the Input Data give no investment cost").any()
    assert notes["Note"].str.contains("Left out of the means of Lifetime, as GDATA in the Input Data gives no "
                                      "GDLIFETIME for units Balmorel built: GNR_WT_ON").any()


def test_extraction_plants_report_condensing_efficiency(plant_long: pd.DataFrame, plant_definitions: Path,
                                                        technology: dict[str, pd.DataFrame]) -> None:
    """Only back-pressure plants report their electrical efficiency at Cb: an extraction plant's
    GDFE is already its electrical efficiency, in condensing mode."""
    extraction = plant_long.assign(tech_type=plant_long["tech_type"].replace("CHP-BACK-PRESSURE", "CHP-EXTRACTION"))
    data, _ = convert(extraction, "Balmorel", definitions=plant_definitions, currency={"USD_2010": 2.0},
                      technology_data=technology)
    assert value(data, "Efficiency|Electricity|Biomass", 2030) == pytest.approx(90)
