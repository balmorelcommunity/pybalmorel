"""Typed and validated configuration models for the weatheryear module."""

from __future__ import annotations

import glob
import os
import re
from dataclasses import dataclass
from typing import Any

class ConfigValidationError(ValueError):
    """Raised when a weather-year configuration is missing required fields."""


_MODULE_KEYS = {
    "CapDev_timesteps_to_keep",
    "spaceHeat_to_hotWater_ratio",
    "ann_corr_fac_ref_year",
    "demand_model_results",
    "hydro_model_results",
    "hydro_flh",
    "reservoir_hydro",
    "cop_model_results",
    "corres_results",
    "weatheryear_inputs_folder",
    "Regions_to_keep",
    "RGs_to_keep",
    "turbine_to_keep",
    "tech_to_keep",
    "ANNUITYCG_calculation",
    "VRE_potentials",
    "VRE_tech_costs",
    "Existing_wind_cap",
    "Existing_solar_cap",
}

_WEATHERYEAR_INPUTS_KEY = "weatheryear_inputs_folder"


def _default_demand_folder(weatheryear_root: str, multiweather_folder: str) -> str:
    """Return the preferred default folder for demand-model CSV inputs."""
    demand_data_folder = os.path.join(weatheryear_root, "demand_data")
    if os.path.isdir(demand_data_folder):
        return demand_data_folder

    default_name = os.path.join(multiweather_folder, "Demand_model_Bal_ready_csv")
    if os.path.isdir(default_name):
        return default_name

    candidates = sorted(glob.glob(os.path.join(multiweather_folder, "Demand_model_Bal_ready_csv*")))
    if candidates:
        return candidates[0]

    return default_name


def _resolve_root_and_multiweather_folder(raw: dict[str, Any]) -> tuple[str, str] | None:
    """Resolve the weather-year root and shared multiweather input folder."""
    root_value = raw.get(_WEATHERYEAR_INPUTS_KEY)
    if root_value is None:
        return None
    if not isinstance(root_value, str):
        raise ConfigValidationError(f"{_WEATHERYEAR_INPUTS_KEY} must be a string")

    normalized_root = os.path.normpath(root_value)
    if os.path.basename(normalized_root) == "multiweather_other_inputs":
        return os.path.dirname(normalized_root), normalized_root
    return normalized_root, os.path.join(normalized_root, "multiweather_other_inputs")


def _default_corres_root(weatheryear_root: str) -> str:
    """Return default CorRES runs folder under the weather-year inputs root."""
    preferred = os.path.join(weatheryear_root, "Corres_runs")
    if os.path.isdir(preferred):
        return preferred
    alternative = os.path.join(weatheryear_root, "CorRES_runs")
    if os.path.isdir(alternative):
        return alternative
    return preferred


def _build_default_corres_results(corres_root: str) -> dict[str, list[str]]:
    """Build default CorRES run folders from the CorRES root folder."""
    timeseries_root = os.path.normpath(corres_root)
    wind_folders = [
        "Future_Onshore",
        "Future_Offshore_floating",
        "Future_Offshore_bottom_fixed",
        "Existing_ERA5_GWA2",
    ]
    solar_folders = [
        "PV_Rooftop",
        "PV_Utility_scale_no_tracking",
        "PV_Utility_scale_tracking",
    ]
    return {
        "wind": [os.path.join(timeseries_root, folder) for folder in wind_folders],
        "solar": [os.path.join(timeseries_root, folder) for folder in solar_folders],
    }


def _apply_multiweather_defaults(raw: dict[str, Any]) -> dict[str, Any]:
    """Apply optional path defaults derived from a shared multiweather input folder."""
    resolved = _resolve_root_and_multiweather_folder(raw)
    if resolved is None:
        return raw

    weatheryear_root, multiweather_folder = resolved
    enriched = dict(raw)

    default_files = {
        "VRE_tech_costs": "VRE_Tech_Costs_EUR2015.xlsx",
        "Existing_wind_cap": "Existing_wind_capacities.xlsx",
        "Existing_solar_cap": "Existing_solar_capacities.xlsx",
        "VRE_potentials": "VRE_Potentials.xlsx",
    }
    for key, file_name in default_files.items():
        if key not in enriched:
            enriched[key] = os.path.join(multiweather_folder, file_name)

    if "demand_model_results" not in enriched:
        enriched["demand_model_results"] = _default_demand_folder(weatheryear_root, multiweather_folder)

    if "hydro_model_results" not in enriched:
        enriched["hydro_model_results"] = os.path.join(weatheryear_root, "hydro_data")

    if "cop_model_results" not in enriched:
        enriched["cop_model_results"] = os.path.join(weatheryear_root, "cop_data")

    if "corres_results" not in enriched:
        enriched["corres_results"] = _build_default_corres_results(_default_corres_root(weatheryear_root))

    return enriched


def _expect_dict(raw: Any, context: str) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"{context} must be a mapping, got {type(raw).__name__}")
    return raw


def _require(raw: dict[str, Any], key: str, context: str) -> Any:
    if key not in raw:
        raise ConfigValidationError(f"Missing required key '{key}' in {context}")
    return raw[key]


def _expect_list_of_str(value: Any, context: str) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ConfigValidationError(f"{context} must be a list[str]")
    return value


def _expect_dict_of_list_str(value: Any, context: str) -> dict[str, list[str]]:
    value = _expect_dict(value, context)
    out: dict[str, list[str]] = {}
    for k, v in value.items():
        if not isinstance(k, str):
            raise ConfigValidationError(f"{context} keys must be strings")
        out[k] = _expect_list_of_str(v, f"{context}['{k}']")
    return out


def _load_yaml_file(config_fn: str) -> dict[str, Any]:
    try:
        import yaml
    except ImportError:
        raise ImportError(
            "pyyaml is required to use the weatheryear module. "
            "Install it with: pip install pybalmorel[weatheryear]"
        )
    with open(config_fn) as file:
        raw = yaml.safe_load(file)
    return _expect_dict(raw, "root config")


def load_weatheryear_config(config_fn: str, required_keys: set[str] | None = None) -> dict[str, Any]:
    """Load weatheryear YAML once and normalize known fields in a central utility.

    Args:
        config_fn: Path to YAML config.
        required_keys: Optional top-level keys that must exist for the caller.

    Returns:
        Normalized config mapping for all known top-level keys present in the file.
    """
    raw = _apply_multiweather_defaults(_load_yaml_file(config_fn))

    normalized: dict[str, Any] = {}
    for key in _MODULE_KEYS:
        if key not in raw:
            continue

        value = raw[key]

        if key == "CapDev_timesteps_to_keep":
            normalized[key] = CapDevTimestepsConfig.from_raw(value)
        elif key == "Regions_to_keep":
            normalized[key] = RegionsConfig.from_raw(value)
        elif key == "ANNUITYCG_calculation":
            normalized[key] = AnnuityCalculationConfig.from_raw(value)
        elif key == "hydro_flh":
            normalized[key] = HydroFlhConfig.from_raw(value, os.path.dirname(config_fn))
        elif key == "reservoir_hydro":
            normalized[key] = ReservoirHydroConfig.from_raw(value, os.path.dirname(config_fn))
        elif key in {"RGs_to_keep", "corres_results"}:
            normalized[key] = _expect_dict_of_list_str(value, key)
        elif key in {"turbine_to_keep", "tech_to_keep"}:
            normalized[key] = _expect_list_of_str(value, key)
        elif key == "spaceHeat_to_hotWater_ratio":
            try:
                normalized[key] = float(value)
            except (TypeError, ValueError) as exc:
                raise ConfigValidationError(
                    "spaceHeat_to_hotWater_ratio must be numeric"
                ) from exc
        elif key == "ann_corr_fac_ref_year":
            try:
                normalized[key] = int(value)
            except (TypeError, ValueError) as exc:
                raise ConfigValidationError(
                    "ann_corr_fac_ref_year must be an integer"
                ) from exc
        else:
            if not isinstance(value, str):
                raise ConfigValidationError(f"{key} must be a string")
            normalized[key] = value

    if "corres_results" in normalized:
        required_sources = {"wind", "solar"}
        missing_sources = required_sources - set(normalized["corres_results"].keys())
        if missing_sources:
            raise ConfigValidationError(
                f"corres_results is missing required source keys: {sorted(missing_sources)}"
            )

    if required_keys:
        missing = sorted(required_keys - set(normalized.keys()))
        if missing:
            raise ConfigValidationError(
                f"Missing required top-level keys in root config: {missing}"
            )

    return normalized


@dataclass(frozen=True)
class CapDevTimestepsConfig:
    s: list[str]
    t: list[str]

    @classmethod
    def from_raw(cls, raw: Any) -> "CapDevTimestepsConfig":
        raw = _expect_dict(raw, "CapDev_timesteps_to_keep")
        s = _require(raw, "S", "CapDev_timesteps_to_keep")
        t = _require(raw, "T", "CapDev_timesteps_to_keep")
        return cls(
            s=_expect_list_of_str(s, "CapDev_timesteps_to_keep['S']"),
            t=_expect_list_of_str(t, "CapDev_timesteps_to_keep['T']"),
        )

    def as_legacy_dict(self) -> dict[str, Any]:
        return {"CapDev_timesteps_to_keep": {"S": self.s, "T": self.t}}


@dataclass(frozen=True)
class RegionsConfig:
    onshore: list[str]
    offshore: list[str]

    @classmethod
    def from_raw(cls, raw: Any) -> "RegionsConfig":
        raw = _expect_dict(raw, "Regions_to_keep")
        onshore = _expect_list_of_str(_require(raw, "onshore", "Regions_to_keep"), "Regions_to_keep['onshore']")
        offshore = _expect_list_of_str(_require(raw, "offshore", "Regions_to_keep"), "Regions_to_keep['offshore']")
        return cls(onshore=onshore, offshore=offshore)


@dataclass(frozen=True)
class AnnuityCalculationConfig:
    debt_share: float
    discount_rate: float
    interest_rate: float

    @classmethod
    def from_raw(cls, raw: Any) -> "AnnuityCalculationConfig":
        raw = _expect_dict(raw, "ANNUITYCG_calculation")
        debt = _require(raw, "DEBT_SHARE", "ANNUITYCG_calculation")
        discount = _require(raw, "DISCOUNTRATE", "ANNUITYCG_calculation")
        interest = _require(raw, "INTEREST_RATE", "ANNUITYCG_calculation")
        try:
            return cls(float(debt), float(discount), float(interest))
        except (TypeError, ValueError) as exc:
            raise ConfigValidationError("ANNUITYCG_calculation values must be numeric") from exc


@dataclass(frozen=True)
class DemandModuleConfig:
    spaceheat_to_hotwater_ratio: float
    ann_corr_fac_ref_year: int
    demand_model_results: str
    capdev_timesteps_to_keep: CapDevTimestepsConfig

    @classmethod
    def from_file(cls, config_fn: str) -> "DemandModuleConfig":
        raw = load_weatheryear_config(
            config_fn,
            required_keys={
                "spaceHeat_to_hotWater_ratio",
                "ann_corr_fac_ref_year",
                "demand_model_results",
                "CapDev_timesteps_to_keep",
            },
        )
        return cls(
            spaceheat_to_hotwater_ratio=raw["spaceHeat_to_hotWater_ratio"],
            ann_corr_fac_ref_year=raw["ann_corr_fac_ref_year"],
            demand_model_results=raw["demand_model_results"],
            capdev_timesteps_to_keep=raw["CapDev_timesteps_to_keep"],
        )


@dataclass(frozen=True)
class HydroFlhConfig:
    """How hydro full-load hours are written (see CONTEXT.md, Absolute Hydro FLH).

    'relative' (default) writes a factor on Balmorel's base FLH; 'absolute'
    writes CorRES inflow energy / the GKFX of `scenario` in `capacity_year`,
    read from the Balmorel model at `balmorel_path`.
    """

    mode: str = "relative"
    balmorel_path: str | None = None
    scenario: str | None = None
    capacity_year: int | None = None

    @classmethod
    def from_raw(cls, raw: Any, config_dir: str = "") -> "HydroFlhConfig":
        raw = _expect_dict(raw, "hydro_flh")
        mode = raw.get("mode", "relative")
        if mode not in ("relative", "absolute"):
            raise ConfigValidationError(f"hydro_flh['mode'] must be 'relative' or 'absolute', got {mode!r}")
        if mode == "relative":
            return cls()

        balmorel_path = _require(raw, "balmorel_path", "hydro_flh (mode: absolute)")
        scenario = _require(raw, "scenario", "hydro_flh (mode: absolute)")
        capacity_year = _require(raw, "capacity_year", "hydro_flh (mode: absolute)")
        if not isinstance(balmorel_path, str) or not isinstance(scenario, str):
            raise ConfigValidationError("hydro_flh['balmorel_path'] and hydro_flh['scenario'] must be strings")
        try:
            capacity_year = int(capacity_year)
        except (TypeError, ValueError) as exc:
            raise ConfigValidationError("hydro_flh['capacity_year'] must be an integer") from exc

        return cls(
            mode=mode,
            balmorel_path=os.path.normpath(os.path.join(config_dir, balmorel_path)),
            scenario=scenario,
            capacity_year=capacity_year,
        )


@dataclass(frozen=True)
class ReservoirHydroConfig:
    """The reservoir_hydro block: Reservoir Steps, their Hydro Bid Curve, the
    Reservoir Volume and (for `fit_band`) the Level Band of the weather year,
    written as overrides into the data of `scenario` (see ADR 0020 and
    pybalmorel.weatheryear.reservoir_hydro).

    `curve_year` defaults to the weather year and `capacity_year` to
    `curve_year`. `volume_years` is a list of years or 'FROM-TO'; by default
    every year ENTSO-E has published (2015 to the last complete year).
    """

    balmorel_path: str
    scenario: str
    entsoe_path: str
    curve_year: int | None = None
    capacity_year: int | None = None
    volume_years: tuple[int, ...] = ()
    steps: int = 10
    fit_band: tuple[str, ...] = ()
    keep_capacities: tuple[str, ...] = ()
    lowest_vom: float = 1.0
    min_hours: int = 50
    min_capacity: float = 200.0
    min_rank_corr: float = 0.5
    download: bool = True

    def resolved_volume_years(self) -> list[int]:
        """`volume_years`, or 2015 to the last complete year if not given."""
        if self.volume_years:
            return list(self.volume_years)
        from datetime import date

        from ..entsoe.hydro_bid_curve import FIRST_FILLING_YEAR

        return list(range(FIRST_FILLING_YEAR, date.today().year))

    @staticmethod
    def _years(value: Any) -> tuple[int, ...]:
        if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{4}", value.strip()):
            first, last = (int(v) for v in value.strip().split("-"))
            if first > last:
                raise ConfigValidationError(f"reservoir_hydro['volume_years'] {value!r} runs backwards")
            return tuple(range(first, last + 1))
        if isinstance(value, int):
            return (value,)
        if isinstance(value, list) and all(isinstance(v, int) for v in value) and value:
            return tuple(sorted(value))
        raise ConfigValidationError("reservoir_hydro['volume_years'] must be a year, a list of years or 'FROM-TO'")

    @classmethod
    def from_raw(cls, raw: Any, config_dir: str = "") -> "ReservoirHydroConfig":
        raw = _expect_dict(raw, "reservoir_hydro")
        known = set(cls.__dataclass_fields__)
        if unknown := sorted(set(raw) - known):
            raise ConfigValidationError(f"Unknown key(s) in reservoir_hydro: {', '.join(unknown)}")
        paths = {}
        for key in ("balmorel_path", "scenario", "entsoe_path"):
            value = _require(raw, key, "reservoir_hydro")
            if not isinstance(value, str):
                raise ConfigValidationError(f"reservoir_hydro['{key}'] must be a string")
            paths[key] = value if key == "scenario" else os.path.normpath(os.path.join(config_dir, value))
        kwargs: dict[str, Any] = dict(paths)
        try:
            for key in ("curve_year", "capacity_year", "steps", "min_hours"):
                if raw.get(key) is not None:
                    kwargs[key] = int(raw[key])
            for key in ("lowest_vom", "min_capacity", "min_rank_corr"):
                if raw.get(key) is not None:
                    kwargs[key] = float(raw[key])
        except (TypeError, ValueError) as exc:
            raise ConfigValidationError(f"reservoir_hydro: {exc}") from exc
        if raw.get("volume_years") is not None:
            kwargs["volume_years"] = cls._years(raw["volume_years"])
        for key in ("fit_band", "keep_capacities"):
            if raw.get(key) is not None:
                kwargs[key] = tuple(_expect_list_of_str(raw[key], f"reservoir_hydro['{key}']"))
        if "download" in raw:
            if not isinstance(raw["download"], bool):
                raise ConfigValidationError("reservoir_hydro['download'] must be true or false")
            kwargs["download"] = raw["download"]
        if kwargs.get("steps", 10) < 1:
            raise ConfigValidationError("reservoir_hydro['steps'] must be at least 1")
        return cls(**kwargs)

    @classmethod
    def from_file(cls, config_fn: str) -> "ReservoirHydroConfig":
        raw = load_weatheryear_config(config_fn, required_keys={"reservoir_hydro"})
        return raw["reservoir_hydro"]


@dataclass(frozen=True)
class HydroModuleConfig:
    hydro_model_results: str
    capdev_timesteps_to_keep: CapDevTimestepsConfig
    hydro_flh: HydroFlhConfig = HydroFlhConfig()

    @classmethod
    def from_file(cls, config_fn: str) -> "HydroModuleConfig":
        raw = load_weatheryear_config(
            config_fn,
            required_keys={"hydro_model_results", "CapDev_timesteps_to_keep"},
        )
        return cls(
            hydro_model_results=raw["hydro_model_results"],
            capdev_timesteps_to_keep=raw["CapDev_timesteps_to_keep"],
            hydro_flh=raw.get("hydro_flh", HydroFlhConfig()),
        )


@dataclass(frozen=True)
class CopModuleConfig:
    cop_model_results: str
    capdev_timesteps_to_keep: CapDevTimestepsConfig

    @classmethod
    def from_file(cls, config_fn: str) -> "CopModuleConfig":
        raw = load_weatheryear_config(
            config_fn,
            required_keys={"cop_model_results", "CapDev_timesteps_to_keep"},
        )
        return cls(
            cop_model_results=raw["cop_model_results"],
            capdev_timesteps_to_keep=raw["CapDev_timesteps_to_keep"],
        )


@dataclass(frozen=True)
class ToBalmorelConfig:
    capdev_timesteps_to_keep: CapDevTimestepsConfig

    @classmethod
    def from_file(cls, config_fn: str) -> "ToBalmorelConfig":
        raw = load_weatheryear_config(config_fn, required_keys={"CapDev_timesteps_to_keep"})
        return cls(
            capdev_timesteps_to_keep=raw["CapDev_timesteps_to_keep"]
        )


@dataclass(frozen=True)
class WeatherYearConfig:
    corres_results: dict[str, list[str]]
    regions_to_keep: RegionsConfig
    rg_to_keep: dict[str, list[str]]
    turbine_to_keep: list[str]
    tech_to_keep: list[str]

    @classmethod
    def from_file(cls, config_fn: str) -> "WeatherYearConfig":
        raw = load_weatheryear_config(
            config_fn,
            required_keys={
                "weatheryear_inputs_folder",
                "Regions_to_keep",
                "RGs_to_keep",
                "turbine_to_keep",
                "tech_to_keep",
            },
        )

        return cls(
            corres_results=raw["corres_results"],
            regions_to_keep=raw["Regions_to_keep"],
            rg_to_keep=raw["RGs_to_keep"],
            turbine_to_keep=raw["turbine_to_keep"],
            tech_to_keep=raw["tech_to_keep"],
        )

    def regions_for_source(self, source: str) -> list[str]:
        if source == "offshore":
            return self.regions_to_keep.offshore
        if source == "onshore":
            return self.regions_to_keep.onshore
        if source == "all":
            return self.regions_to_keep.onshore + self.regions_to_keep.offshore
        raise ConfigValidationError(f"Unsupported region source: {source}")


@dataclass(frozen=True)
class AdditionalIncConfig:
    regions_to_keep: RegionsConfig
    rg_to_keep: dict[str, list[str]]
    turbine_to_keep: list[str]
    tech_to_keep: list[str]
    annuitycg_calculation: AnnuityCalculationConfig
    vre_potentials: str
    vre_tech_costs: str
    existing_wind_cap: str
    existing_solar_cap: str

    @classmethod
    def from_file(cls, config_fn: str) -> "AdditionalIncConfig":
        raw = load_weatheryear_config(
            config_fn,
            required_keys={
                "Regions_to_keep",
                "RGs_to_keep",
                "turbine_to_keep",
                "tech_to_keep",
                "ANNUITYCG_calculation",
                "VRE_potentials",
                "VRE_tech_costs",
                "Existing_wind_cap",
                "Existing_solar_cap",
            },
        )

        return cls(
            regions_to_keep=raw["Regions_to_keep"],
            rg_to_keep=raw["RGs_to_keep"],
            turbine_to_keep=raw["turbine_to_keep"],
            tech_to_keep=raw["tech_to_keep"],
            annuitycg_calculation=raw["ANNUITYCG_calculation"],
            vre_potentials=raw["VRE_potentials"],
            vre_tech_costs=raw["VRE_tech_costs"],
            existing_wind_cap=raw["Existing_wind_cap"],
            existing_solar_cap=raw["Existing_solar_cap"],
        )

    def rgs_for(self, tech: str) -> list[str]:
        if tech not in self.rg_to_keep:
            raise ConfigValidationError(f"Missing RGs_to_keep entry for technology: {tech}")
        return self.rg_to_keep[tech]

    def as_legacy_dict(self) -> dict[str, Any]:
        return {
            "Regions_to_keep": {
                "onshore": self.regions_to_keep.onshore,
                "offshore": self.regions_to_keep.offshore,
            },
            "RGs_to_keep": self.rg_to_keep,
            "turbine_to_keep": self.turbine_to_keep,
            "ANNUITYCG_calculation": {
                "DEBT_SHARE": self.annuitycg_calculation.debt_share,
                "DISCOUNTRATE": self.annuitycg_calculation.discount_rate,
                "INTEREST_RATE": self.annuitycg_calculation.interest_rate,
            },
            "VRE_potentials": self.vre_potentials,
            "VRE_tech_costs": self.vre_tech_costs,
            "Existing_wind_cap": self.existing_wind_cap,
            "Existing_solar_cap": self.existing_solar_cap,
        }
