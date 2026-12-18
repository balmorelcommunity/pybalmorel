# Fit five regions' reservoir volume and level band to the year's observed filling

> Amended by [ADR 0020](0020-reservoir-hydro-as-a-weather-year-step.md):
> the fit is now the `fit_band` key of the weatheryear `reservoir_hydro`
> step, which writes absolute overrides instead of the factors in
> `backcast/data/HYRSMAXVOL_G.inc` and `HYRSDATA.inc` described below.

The hydro-storage comparison of 2026-12-03 (`hydro-storage`, runs
`PABFHMTP` and `PABFHMTPXM`, 2023) rebuilt each region's Reservoir
Trajectory and set it against its Reservoir Filling (ENTSO-E 16.1.D). The
user accepted every region except five:

| Region | Reachable top in Balmorel | Observed filling | Problem |
| ------ | ------------------------- | ---------------- | ------- |
| BG     | 1.13 TWh                  | 1.35–1.94 TWh    | Volume below the observed level all year |
| ME     | 0.18 TWh                  | 0.23–0.51 TWh    | Volume below the observed level all year |
| PT     | 1.00 TWh                  | 2.10–2.62 TWh    | Volume below the observed level all year |
| SE4    | 0.12 TWh                  | 0.10–0.19 TWh    | Volume too small; Level Band copied from Norway |
| RO     | 2.75 TWh                  | 2.14–2.75 TWh    | The F run drains it in winter (Jan–Feb release 2.05 vs 0.81 TWh); it swings 2.2 TWh against 0.6 observed |

`analysis/hydro_reservoir_volumes.py` (Balmorel) already cut nine regions'
volumes so that the highest level Balmorel can reach equals the year's
observed maximum. It only cut, and left every Level Band as base has it:
flat 0.05–0.95 on the continent, a seasonal envelope in the Nordics.

For the five regions, `--fit-band BG,ME,PT,RO,SE4` now fits both:

- **Reservoir Volume**: scaled up or down so that the reachable top equals
  the year's observed maximum. RO's is unchanged, since it was already cut.
- **Level Band**: flat. Its floor is the year's observed minimum, and its
  top stays the region's highest base share (0.95, SE4 0.96). For SE4 this
  replaces the seasonal envelope that was copied from Norway.

Both are written to the backcast's own data
(`backcast/data/HYRSMAXVOL_G.inc`, `backcast/data/HYRSDATA.inc`); base is
untouched. The regions are listed explicitly, so nothing is fitted
automatically.

| Region | Volume (GWh) | Band (share of volume) | Observed min–max (GWh) |
| ------ | ------------ | ---------------------- | ---------------------- |
| BG     | 1191 → 2040  | 0.661–0.95             | 1349–1938              |
| ME     | 188 → 532    | 0.437–0.95             | 233–505                |
| PT     | 1048 → 2753  | 0.762–0.95             | 2098–2616              |
| RO     | 2900         | 0.738–0.95             | 2141–2755              |
| SE4    | 123 → 196    | 0.526–0.96             | 103–188                |

Neither can make the model infeasible. `QHYRSSEQ` spills inflow that
doesn't fit, and the level can always stay above the floor by not
releasing.

## Calibrating on a Validation Metric, again

This is the second Calibration Input taken from a Validation Metric, after
the Weekly Flow Cap (ADR 0017). The Reservoir Filling's annual extremes
become a Calibration Input; its weekly course stays a Validation Metric
(CONTEXT.md). The user chose this on 2026-12-03 and asked why the backcast
year itself shouldn't be used. Nothing rules it out for the top: the
earlier cut already uses the observed maximum. For the floor, there are
costs:

- **The bottom and top of these five trajectories are no evidence.** By
  construction they can't leave the observed range. What remains to
  validate is the timing within the band, and which weeks reach its edges.
- **The floor is an operating choice, not a physical limit.** It is where
  operators chose to stop in 2023. That is tighter than the physical or
  regulatory minimum, so Balmorel may be kept from a drawdown another year
  would have allowed.
- **A prospective run can't be given it.** It would need multi-year
  extremes (see below).
- **Pumped storage may be counted twice.** Some countries include
  pumped-storage basins in their filling. PT and BG also have Balmorel
  pumped storage (GNR_ES_WTR_PMP, 2.95 and 0.86 GW), whose storage is
  modelled separately. The user chose not to scale the observed maximum for
  this.

## Considered options

- **Multi-year extremes (2015–2022)**: they would be knowable before the
  backcast year, and give a looser floor. Not chosen for now: the data
  isn't downloaded, and the backcast is of 2023. They are the candidate for
  a prospective run.
- **A weekly envelope from the backcast year**: rejected. It would be the
  observed trajectory itself, leaving nothing to validate.
- **The volume alone, without a floor**: rejected. It doesn't stop RO's
  winter drain, since RO's volume already matched.
- **Fitting every region whose observed maximum exceeds its reachable
  top**: rejected. The other regions' trajectories were accepted as they
  are.

## Consequences

- `hydro_reservoir_volumes.py` must be rerun with the same `--fit-band`
  whenever base's `GKFX.inc`, `HYRSMAXVOL_G.inc` or `HYRSDATA.inc` change.
  Without `--fit-band`, it leaves `HYRSDATA.inc` in place and warns.
- Base's `RELAX_HYDROSTORAGE` rule (fewer than 26 seasons) runs before the
  override, so it no longer applies to the five regions. The backcast's 52
  seasons never trigger it.
- At the same time, the Hydro Inflow Fallback changed from SE4A's profile
  to the nearest region's (ME now borrows HR's). The first run with both
  changes can't tell their effects on ME apart.
