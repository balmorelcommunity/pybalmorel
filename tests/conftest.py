"""
Shared fixtures of the tests. Fixtures that need GAMS import it when used, so that the GAMS-free
tests CI runs load this file without it.

Created on 30.11.2026
@author: Claude, Anthropic
         Mathias Berg Rosendal, PostDoc at DTU Wind and Energy Systems
"""
import os
from pathlib import Path
import pandas as pd
import pytest


@pytest.fixture(scope="session")
def demand_user_shares() -> dict[tuple[str, str], dict[str, float]]:
    """The share of each Demand User in the Input Data of example3_input_data, per commodity and
    Area Kind ('' for demand per region)."""
    return {("ELECTRICITY", ""): {"RESE": 0.4, "OTHER": 0.3, "PII": 0.2, "DATACENTER": 0.1},
            ("HEAT", "individual"): {"RESIDENTIAL": 0.7, "TERTIARY": 0.3},
            ("HEAT", "industry"): {"IND-PHL": 0.6, "IND-SH": 0.4},
            ("HEAT", "district heating"): {"RESH": 1.0}}


@pytest.fixture(scope="session")
def example3_input_data(demand_user_shares: dict[tuple[str, str], dict[str, float]],
                        tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An Input Data GDX for the example results MainResults_Example3.gdx, in MWh as Balmorel's:
    DE splits the exogenous electricity demand of each region, DH that of heat in each area, by
    demand_user_shares, as DTU's data have users in every area. The users of region DK1 have 1%
    more than its results, so it isn't split. Needs GAMS."""
    import gams.transfer as gt
    from pybalmorel import MainResults
    from pybalmorel.iamc import load_rules
    from pybalmorel.iamc.rules import match_area_kinds

    system_directory = os.environ.get("GAMS_SYSTEM_DIR", None)
    results = MainResults(files=["MainResults_Example3.gdx"], paths="examples/files", scenario_names=["Example3"],
                          system_directory=system_directory)
    container = gt.Container(system_directory=system_directory)
    for symbol, result, place, commodity in (("DE", "EL_DEMAND_YCR", "Region", "ELECTRICITY"),
                                             ("DH", "H_DEMAND_YCRA", "Area", "HEAT")):
        demand = results.get_result(result).astype({"Year": str, place: str, "Category": str})
        demand = demand[demand["Category"] == "EXOGENOUS"].groupby(["Year", place], as_index=False)["Value"].sum()
        kinds = match_area_kinds(demand["Area"], load_rules()["areas"]) if place == "Area" else ""
        demand = demand.assign(kind=kinds)
        records = pd.concat([demand[demand["kind"] == kind].assign(user=user, share=share)
                             for (shared, kind), shares in demand_user_shares.items() if shared == commodity
                             for user, share in shares.items()], ignore_index=True)
        records["value"] = records["Value"] * records["share"] * 1e6
        records.loc[records[place] == "DK1", "value"] *= 1.01
        gt.Parameter(container, symbol, domain=["*", "*", "*"], records=records[["Year", place, "user", "value"]])
    path = tmp_path_factory.mktemp("input_data") / "Input_Example3.gdx"
    container.write(str(path))
    return path
