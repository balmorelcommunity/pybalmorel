"""
Hydro Inflow Fallback Profile Tests

Tests pybalmorel.weatheryear.hydro_fallback, which gives areas without a
CorRES hydro profile the nearest region's, and reservoir weeks without inflow
the nearest area's. Uses pybalmorel's region coordinates; GAMS-free.

Created on 03.12.2026
@author: Mathias Berg Rosendal
         PostDoc at DTU Management (Energy Economics & Modelling)
"""

import pytest

from pybalmorel.weatheryear.hydro_fallback import profile_fallback, read_area_regions, read_profile


def reservoir(values: dict[str, list[float]]) -> str:
    return "".join(
        f"WTRRSVAR_S('{area}', 'S{week:02d}') = {value};\n"
        for area, weekly in values.items() for week, value in enumerate(weekly, start=1)
    )


def test_area_without_a_profile_borrows_the_nearest_regions():
    text = reservoir({"HR_A": [1.0, 2.0], "SE4A": [3.0, 4.0]})
    lines = profile_fallback(text, "WTRRSVAR_S.inc", {"HR_A": "HR", "SE4A": "SE4", "ME_A": "ME"})

    # ME is 404 km from HR's centre: not SE4's profile, as base's catch-all had it
    assert ("WTRRSVAR_S(AAA,SSS)$(RRRAAA('ME',AAA) AND (WTRRSFLH(AAA) GE 1))"
            " = WTRRSVAR_S('HR_A',SSS);") in lines
    # Regions whose every area has a profile get no line
    assert "RRRAAA('HR'" not in lines and "RRRAAA('SE4'" not in lines


def test_other_areas_of_a_region_with_a_profile_borrow_it():
    text = reservoir({"LV_Other_DH": [1.0, 2.0], "SE4A": [3.0, 4.0]})
    lines = profile_fallback(text, "WTRRSVAR_S.inc", {"LV_Other_DH": "LV", "LV_A": "LV", "SE4A": "SE4"})

    assert ("WTRRSVAR_S(AAA,SSS)$(RRRAAA('LV',AAA) AND NOT SAMEAS(AAA,'LV_Other_DH') AND (WTRRSFLH(AAA) GE 1))"
            " = WTRRSVAR_S('LV_Other_DH',SSS);") in lines
    assert "* LV -> LV_Other_DH (same region)" in lines


def test_weeks_without_inflow_take_the_nearest_areas_scaled_to_the_areas_level():
    # NO3's centre is 210 km from NO1's, NO5's 221 km. S04 has no NO1 row at all
    text = reservoir({"NO1_A1": [0.0, 2.0, 4.0], "NO3_A1": [1.0, 1.0, 3.0, 2.0], "NO5_A1": [9.0, 9.0, 9.0, 9.0]})
    lines = profile_fallback(text, "WTRRSVAR_S.inc", {"NO1_A1": "NO1", "NO3_A1": "NO3", "NO5_A1": "NO5"})

    # NO1 has 6 where NO3 has 4 in S02-S03, so NO3's weeks are scaled by 1.5
    assert "WTRRSVAR_S('NO1_A1','S01') = 1.5;" in lines
    assert "WTRRSVAR_S('NO1_A1','S04') = 3;" in lines
    assert "NO3_A1','S" not in lines and "NO5_A1','S" not in lines


def test_run_of_river_borrows_whole_profiles_only():
    text = ("WTRRRVAR_T('NO2_A1', 'S01', 'T001') = 0.0;\n"
            "WTRRRVAR_T('NO2_A1', 'S01', 'T002') = 5.0;\n")
    lines = profile_fallback(text, "WTRRRVAR_T.inc", {"NO2_A1": "NO2", "DK1_A": "DK1"})

    assert ("WTRRRVAR_T(AAA,SSS,TTT)$(RRRAAA('DK1',AAA) AND WTRRRFLH(AAA))"
            " = WTRRRVAR_T('NO2_A1',SSS,TTT);") in lines
    assert "WTRRRVAR_T('NO2_A1','S01'" not in lines  # its empty hour stays empty


def test_no_profile_gives_no_lines():
    assert profile_fallback("* nothing\n", "WTRRSVAR_S.inc", {"ME_A": "ME"}) == ""


def test_profile_without_a_known_region_warns():
    with pytest.warns(UserWarning, match="XX_A"):
        lines = profile_fallback(reservoir({"XX_A": [1.0], "HR_A": [1.0]}), "WTRRSVAR_S.inc",
                                 {"HR_A": "HR", "ME_A": "ME"})
    assert "= WTRRSVAR_S('HR_A',SSS);" in lines


def test_read_profile_skips_assignments_over_sets():
    text = reservoir({"HR_A": [1.0, 2.0]}) + "WTRRSVAR_S(AAA,SSS)$(RRRAAA('ME',AAA)) = WTRRSVAR_S('HR_A',SSS);\n"
    profile = read_profile(text, "WTRRSVAR_S")

    assert profile.columns.tolist() == ["Area", "Season", "Value"]
    assert profile.Value.tolist() == [1.0, 2.0]


def test_read_area_regions_skips_header_and_comments():
    text = "SET RRRAAA(RRR,AAA) 'Areas in regions'\n/\n* NO1 . NO1_X\nNO1 . NO1_A1\n  ME . ME_A\n/;\n"
    assert read_area_regions(text) == {"NO1_A1": "NO1", "ME_A": "ME"}
