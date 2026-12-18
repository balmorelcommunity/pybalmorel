"""
Fuel Price Series Include Tests

The Series Fuels' (S,T) prices go to FUELPRICE_SERIES.inc; the scenario's
own FUELPRICE.inc keeps providing the annual prices and only gets an include
of the series at its end (see docs/preprocessing/preparing_backcast.md).

Created on 15.12.2026
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""

import pandas as pd
import pytest

from pybalmorel.backcasting.fuelprices import (
    SERIES_HOOK,
    ensure_series_include,
    write_fuelprice_override,
)


def test_scenario_without_fuelprice_includes_base_then_series(tmp_path):
    assert ensure_series_include(tmp_path)
    lines = (tmp_path / "FUELPRICE.inc").read_text().splitlines()
    assert lines[0] == "$include '../../base/data/FUELPRICE.inc';"
    assert lines[-1] == SERIES_HOOK


def test_own_fuelprice_keeps_its_contents_and_gets_the_include_once(tmp_path):
    own = "$if EXIST '../data/FUELPRICE_%SCNAME%.inc' $INCLUDE '../data/FUELPRICE_%SCNAME%.inc';\n"
    (tmp_path / "FUELPRICE.inc").write_text(own)
    assert ensure_series_include(tmp_path)
    assert not ensure_series_include(tmp_path)
    text = (tmp_path / "FUELPRICE.inc").read_text()
    assert text.startswith(own) and text.count(SERIES_HOOK) == 1
    assert "%SCNAME%" not in text.replace(own, "")


def test_old_fuelprice_with_series_tables_is_refused(tmp_path):
    (tmp_path / "FUELPRICE.inc").write_text("TABLE FUELPRICE_ST_NATGAS(SSS,TTT)\n;\n")
    with pytest.raises(ValueError, match="still holds the series tables"):
        ensure_series_include(tmp_path)


def test_series_are_written_to_their_own_file(tmp_path):
    grid = pd.DataFrame([[1.0, 2.0]], index=["S01"], columns=["T001", "T002"])
    write_fuelprice_override({"NATGAS": grid}, 2023, tmp_path)
    text = (tmp_path / "FUELPRICE_SERIES.inc").read_text()
    assert "TABLE FUELPRICE_ST_NATGAS(SSS,TTT)" in text
    assert "FUELPRICE('2023',AAA,'NATGAS',SSS,TTT) = FUELPRICE_ST_NATGAS(SSS,TTT);" in text
    assert not (tmp_path / "FUELPRICE.inc").exists()
