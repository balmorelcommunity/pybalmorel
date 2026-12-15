# Reservoir hydro as one weather-year step, written as absolute overrides

Two Balmorel analysis scripts shaped the backcast's reservoir hydro:

- `analysis/hydro_mc_curves.py` estimated each country's Hydro Bid Curve
  from the 2023 ENTSO-E hours. It wrote the curve into base's `GOMVCOSTO.inc`
  and split base's reservoir capacity into the ten
  `GNR_RES_WTR_NOPMP_MC-01..10` steps by hand (Balmorel_data `67783d9`).
- `analysis/hydro_reservoir_volumes.py` scaled the backcast's
  `HYRSMAXVOL_G` with factors on its current value, and fitted the Level
  Band of five regions (ADR 0018).

Neither could be rerun safely. The factors compounded on a rerun, and the
split was frozen into base by hand, so a change to base's capacities was
silently lost. Both are now one step of the weather year in
`pybalmorel.weatheryear.reservoir_hydro`. It is configured by a
`reservoir_hydro` block in the weatheryear config and run by
`WEATHERYEAR.get_reservoir_hydro()`. The curve, the volume and the band
all belong to the weather year, like its inflow, so every scenario that
aligns with a weather year (base included) runs it.

## What the step does

- **Reservoir Steps**: every area's reservoir hydro becomes `steps` (10)
  equal Reservoir Steps of its total. Nordic areas and NO2_A1, whose
  existing steps were unequal, are re-split, and `GNR_RES_WTR_PMP_MC-01` is
  merged into step 1. Areas listed in `keep_capacities` keep their own
  steps. The split is a GAMS assignment in `GKFX_RESERVOIR.inc`: it gathers
  every reservoir technology into step 1, then spreads it. The step
  therefore follows base's capacities at every run, including future
  years, and gives the same result when applied to its own output.
- **Hydro Bid Curve**: each step's VOM is its band of the curve of its
  region's zone, from the `curve_year` hours. A zone failing the quality
  gate takes the median of the passing zones. The VOM is written to
  `GOMVCOSTO_RESERVOIR.inc` in the Price Year, with zero written as `EPS`.
- **Reservoir Volume**: in regions with a flat Level Band and ENTSO-E data,
  `HYRSMAXVOL_G` is set so that the highest reachable level equals the
  highest Reservoir Filling over `volume_years`, raised or cut. Regions
  with a seasonal envelope (the Nordics) keep their volume. The default is
  every year ENTSO-E publishes (2015 to last year), which a prospective
  run can know. The backcast uses `[2023]`, as before.
- **Level Band**: only for `fit_band` regions, empty by default. These get
  ADR 0018's flat band. The backcast lists BG, ME, PT, RO and SE4.

## Overrides, never edits

Every value is written to `<SYMBOL>_RESERVOIR.inc` in the target
scenario's data folder. `GKFX.inc`, `HYRSMAXVOL_G.inc`, `GOMVCOSTO.inc` and
`HYRSDATA.inc` each get one `$if EXIST` include of it, appended at the end.
A scenario without its own copy of one of these files gets a two-line
wrapper that includes base's first. Every value is absolute (capacity
shares, volumes from the observed filling, VOMs from the curve), never a
factor on the current value. A rerun on a GDX that already contains the
overrides therefore writes the same files.

The inputs are the target scenario's own ReadData GDX
(`Balmorel.load_incfiles`), not parsed `.inc` text. What the step sees is
what GAMS sees, whatever chain of includes produced it.

## Considered options

- **Two steps (curve and steps; volume and band)**: rejected. The volume
  depends on the steps' storage per MW, and both depend on the weather
  year, so they would have to run in a fixed order anyway.
- **Keeping the hand-made unequal split as data**: rejected. The user sees
  the tool as the way to define the hydro units: capacities and costs come
  together, so the split belongs to the step. A user who needs Norway's own
  steps lists it in `keep_capacities`, or deletes its lines from the
  override.
- **Rewriting base's tables**: rejected. The base tables are shared, and a
  regenerated table loses hand edits silently. An appended override can be
  seen, and removed, in one line.
- **The backcast year's extremes as the default volume**: rejected for the
  default (ADR 0018's reasons). A prospective run cannot know them.

## Dependencies

`pybalmorel.entsoe.hydro_bid_curve` returns nominal curves, because `entsoe`
never depends on `backcasting` (ADR 0007). The step deflates them with
`backcasting.pricelevel`, which makes `weatheryear` depend on
`backcasting`. That is acceptable: the Price Year is the house currency of
every cost the step writes. For the same reason the diagnostic plot
(`weatheryear.reservoir_hydro_plot`) lives with the step, not with the
estimator: it uses `backcasting`'s plot style and deflator, and it reads
the step's tables.

## Effect on the backcast

Checked on 2026-12-15 by building the backcast's input GDX before the move
(the old scripts' files, with base's hand split) and after it (the step's
overrides, with `67783d9` reverted), and diffing every symbol:

- Every symbol is identical except `GKFX`, `GKRATE`, `GOMVCOSTO` and
  `HYRSMAXVOL_G`.
- Total reservoir capacity per area is identical in every year, 2012–2050,
  as is the volume of every area. `HYRSDATA` and every step VOM are
  identical.
- The only real change is in NO2_A1, NO3_A1, NO5_A1 and SE2A: their
  `GNR_RES_WTR_PMP_MC-01` (520, 60, 444 and 108 MW) moves into step 1, so
  the ten steps are equal. The old split already counted it in step 1. It
  had the same VOM (1), the same `GDATA` and the same rating, so dispatch
  is unaffected. The `GKRATE` and `GOMVCOSTO` differences are the zero
  capacity tech's dropped keys.
- `HYRSMAXVOL_G` of the steps differs by at most 8·10⁻⁷ relative, in the
  13 cut or fitted areas. The old factors were rounded to 6 decimals, while
  the volumes now hit the observed maximum exactly. The unsplit
  `GNR_RES_WTR_NOPMP` keeps base's unscaled value, but it has no capacity
  left. A first version wrote 6 significant digits and drifted in the 7th;
  it now writes 10.
- Rerunning the step on the GDX built from its own output writes all four
  override files byte for byte the same.

## Consequences

- Balmorel_data `67783d9` (the hand split of base) is reverted. Base gets
  its steps from its own run of the step, which needs the multi-year
  16.1.D files (an ENTSO-E API key). Until then, base's reservoir hydro is
  unsplit with no step VOMs.
- ADR 0018 is amended: the band fit is now the `fit_band` key, and there is
  no script to rerun by hand. Rerunning the weatheryear step after base's
  `GKFX.inc`, `HYRSMAXVOL_G.inc` or `HYRSDATA.inc` change is still
  necessary.
- The scenario needs the step technologies `GNR_RES_WTR_NOPMP_MC-01..N` in
  `GGG` and `GDATA`. The step refuses to run without them, rather than
  write a split that GAMS cannot compile. Balmorel_data master has them.
