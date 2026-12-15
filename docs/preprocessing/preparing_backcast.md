# Preparing a Backcast

A Backcast is a Balmorel scenario run for one historical Backcast Year,
so its results can be compared with what actually happened (see
[`CONTEXT.md`](https://github.com/Mathias157/pybalmorel/blob/master/CONTEXT.md)).
`pybalmorel.backcasting` covers the whole workflow:

1. **Prepare** the Backcast's inputs: download ENTSO-E data, derive the
   `XKFX` transmission override from ENTSO-E's Observed Flow Limit and its
   weekly [transmission availability](#transmission-availability), the
   [weekly flow cap](#weekly-flow-cap), the
   weekly [nuclear](#nuclear-availability) and
   [thermal availability](#thermal-availability), the
   [must-run floor](#must-run-floor), the [VRE level](#vre-level), the
   [electricity demand profiles](#demand-profiles) and
   [level](#demand-level), and write
   season- and hour-resolved historical [fuel prices](#fuel-prices) and a
   [CO2 tax](#co2-tax) for the Backcast Year. This page.
2. **Run** the Balmorel scenario as usual.
3. **Validate** the Backcast's results against ENTSO-E observations. See
   [Validating a Backcast](../postprocessing/validating_backcast.md).

The transmission override follows ADRs
[0005](../adr/0005-observed-max-flow-not-ntc-for-backcasting.md),
[0006](../adr/0006-xkfx-override-file-not-regeneration.md),
[0007](../adr/0007-split-entsoe-and-backcasting-packages.md),
[0010](../adr/0010-observed-flow-limit-percentile.md),
[0016](../adr/0016-transmission-availability-from-outage-reports.md) and
[0017](../adr/0017-weekly-flow-cap-from-observed-flows.md).
`pybalmorel.backcasting` depends on [`pybalmorel.entsoe`](entsoe.md) for raw
data access and on `pybalmorel.MainResults` for Balmorel results — never the
other way round.

## Installation

Backcasting needs the `entso-e` extra:

```bash
pip install pybalmorel[entso-e]
```

A GAMS installation is also needed for reading Balmorel results, i.e. for
`transmission-flow-limit` (which reads the scenario's `XKFX` borders) and for
[validating a Backcast](../postprocessing/validating_backcast.md).

## CLI

```bash
# Download ENTSO-E load, prices, generation and cross-border flows
python -m pybalmorel.backcasting download \
    <entsoe-data-path> \
    <year> \
    [--query load --query crossborder_flows]

# Write XKFX_ENTSOE.inc: transmission overrides from the ENTSO-E Observed Flow Limit
python -m pybalmorel.backcasting transmission-flow-limit \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--percentile 99]

# Write XKRATE_ENTSOE.inc: weekly transmission availability from ENTSO-E outage reports
python -m pybalmorel.backcasting transmission-availability \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--min-reported-share 0.5] [--max-exceeded-share 0.2] [--reload-input]

# Write XFLOWCAP_S.inc: weekly flow cap per direction from the observed weekly flow
python -m pybalmorel.backcasting weekly-flow-cap \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--min-hours-share 0.5] [--reload-input]

# Write GKRATE_ENTSOE.inc: weekly nuclear availability from ENTSO-E nuclear output
python -m pybalmorel.backcasting nuclear-availability \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--reload-input]

# Write GKRATE_THERMAL_ENTSOE.inc: weekly thermal availability from ENTSO-E capacity and outages
python -m pybalmorel.backcasting thermal-availability \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--reload-input]

# Write the MUSTRUN files: weekly must-run floors from ENTSO-E output in low-price weeks
python -m pybalmorel.backcasting must-run-floor \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--price-threshold 40] [--min-hours 4] [--every-week BIOMASS --every-week WASTE] [--reload-input]

# Write WNDFLH_ENTSOE.inc + SOLEFLH_ENTSOE.inc: VRE full-load hours scaled to ENTSO-E output
python -m pybalmorel.backcasting vre-flh \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--bounds 0.6 1.5] [--reload-input]

# Write DE_VAR_T_ENTSOE.inc: electricity demand profiles from ENTSO-E actual load
python -m pybalmorel.backcasting demand-profile \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--reload-input]

# Write DE_ENTSOE.inc: annual electricity demand from ENTSO-E load less the previous run's heating
python -m pybalmorel.backcasting demand-level \
    <balmorel-scenario-path> \
    <entsoe-data-path> \
    <year> \
    [--heat model|eurostat] [--scenario-name NAME | --load-results PATH] [--basis entsoe|eurostat] \
    [--coverage-bounds 0.8 1.3] [--eurostat-data-path PATH] [--reload-input]

# Split a saved Yahoo Finance TTF=F page into natural_gas_TTF_<year>.csv
python -m pybalmorel.backcasting ttf-csv <html-path> <historicalprices-path>

# Write FUELPRICE_SERIES.inc + FUELPRICE_CONSTANT.inc: historical NATGAS/COAL prices
python -m pybalmorel.backcasting fuelprices \
    <balmorel-scenario-path> \
    <historicalprices-path> \
    <year>

# Write TAX_CO2_ST.inc: historical EUA price as CO2 tax
python -m pybalmorel.backcasting co2-tax \
    <balmorel-scenario-path> \
    <historicalprices-path> \
    <year> \
    [--co2-override UNITED_KINGDOM=85 --co2-override SERBIA=0]
```

Run `python -m pybalmorel.backcasting <command> --help` for details on each
command.

## Downloading ENTSO-E data

`download` fetches the Backcast Year's ENTSO-E data into `<entsoe-data-path>`,
for every zone in `pybalmorel.entsoe.bidding_zones`:

| `--query` | Files | Used by |
|---|---|---|
| `load` | `<year>_<zone>_load.csv` | `format`, `demand-profile`, `demand-level`, `must-run-floor` |
| `day_ahead_prices` | `<year>_<zone>_day_ahead_prices.csv` | `format`, `must-run-floor` |
| `generation` | `<year>_<zone>_generation.csv` | `format`, `nuclear-availability`, `thermal-availability`, `must-run-floor`, `vre-flh` |
| `crossborder_flows` | `<year>_<from>-<to>_crossborder_flows.csv` | `transmission-flow-limit`, `transmission-availability`, `weekly-flow-cap`, `format` |
| `installed_generation_capacity` | `<year>_<zone>_installed_generation_capacity.csv` | `thermal-availability` |
| `unavailability_of_generation_units` | `<year>_<zone>_unavailability_of_generation_units.csv` | `thermal-availability` |
| `unavailability_of_transmission` | `<year>_<from>-<to>_unavailability_of_transmission.csv` | `transmission-availability` |

Without `--query`, the first four are downloaded. The capacity and outage
queries must be asked for. `--query` is repeatable.

Flows and transmission outage reports are fetched for every directed pair of
neighbouring zones. The transmission outage reports are fetched over the
Backcast Calendar's 52 weeks, not the calendar year, by pybalmorel's own
client (`pybalmorel.entsoe.outages`), because entsoe-py reads only the first
200 reports of a query; it waits up to 180 seconds for a response.

IE's load is fetched for Ireland's control area (`<year>_IE_load.csv`), not
the all-island `IE_SEM` bidding zone, because Balmorel has Northern Ireland in
UK (`pybalmorel.entsoe.load_zones`). Prices, generation and flows stay on
`IE_SEM`. An older `<year>_IE_SEM_load.csv` is not read. If it is the only IE
load file, the commands warn, and you should rerun `download --query load`.

The download can be stopped and rerun at any time. On a rerun:

- Files that already exist are skipped.
- Zones and pairs ENTSO-E answered "no matching data" for on an earlier
  run are skipped. They are listed in `<year>_<query>_nodata.txt` in
  `<entsoe-data-path>`, one zone per line (or, for flows, two EIC codes
  separated by a tab). Delete a line to query that zone or pair again, or
  the whole file to query them all again, e.g. if ENTSO-E has since
  published the data.
- Failed requests are retried. Timeouts, dropped connections and server
  errors are never written to the `_nodata.txt` files, and don't stop the
  download. Requests time out after 120 seconds, so a connection lost
  mid-request, e.g. when switching networks, doesn't hang the download.

## Key features

- **Backcast Calendar**: every timestamp ↔ (Season, Term) conversion goes
  through `pybalmorel.backcasting.calendar`. S01 T001 is 00:00 UTC on the
  first Monday of the year, and every day has 24 terms (see
  [ADR 0008](../adr/0008-backcast-calendar-utc.md)). Balmorel results are
  matched by label, never by position. Inputs not in UTC, such as a demand
  series in local time, must be converted before they are mapped onto it.
- **Bidding Zone Mapping**: uses `bidding_zone_codes`/`bidding_zone_translation`
  from `pybalmorel.entsoe` to bridge ENTSO-E bidding zones and Balmorel regions.
- **Transmission overrides**: `flows.py` computes the Observed Flow Limit
  per border and writes it to `XKFX_ENTSOE.inc` (see ADRs
  [0005](../adr/0005-observed-max-flow-not-ntc-for-backcasting.md),
  [0006](../adr/0006-xkfx-override-file-not-regeneration.md) and
  [0010](../adr/0010-observed-flow-limit-percentile.md)) — a
  non-destructive override file, never a rewrite of the base `XKFX.inc`.
  The limit is a percentile (`--percentile`, default 99) of the hourly flow
  in one direction, over the hours with flow in that direction, after
  summing every ENTSO-E zone pair of the border hour by hour. A direction
  without flow gets 0, and `--percentile 100` gives the maximum. The
  `transmission-flow-limit` command replaces `transmission-max-flow`, which
  took the yearly maximum; there is no alias for the old name.

## Nuclear availability

The `nuclear-availability` command writes `<scenario-path>/data/GKRATE_ENTSOE.inc`:
one `GKRATE` per nuclear (area, technology) and Backcast Calendar week. The
rating is the country's Nuclear Availability: the highest hourly nuclear
output ENTSO-E reports for that week, divided by the country's nuclear
`GKFX` in the Backcast Year, clipped at 1. It reads the generation files
`download --query generation` fetched; it does not fetch.

- Nuclear technologies are those whose `GDATA(G,'GDFUEL')` is
  `FDATA('NUCLEAR','FDACRONYM')`. `GKFX` is read through GAMS from the
  scenario's cached `<scenario>_input_data.gdx`, or by running ReadData if
  it isn't cached. The command warns if a file in `<scenario>/data` is newer
  than the cache, which then misses it; `--reload-input` runs ReadData again
  (more than 20 minutes on the backcast).
- Every nuclear technology in a country gets the same rating, since ENTSO-E
  only reports nuclear output per bidding zone. Areas are grouped by
  Canonical Region Name (`FIN` → `FI`, `DE4-*` → `DE`).
- A rating of 0 is written as `eps`, since Balmorel reads a literal 0 as
  "no rating" and uses full capacity.
- Weeks without data after a country's last week with data are a closure:
  ENTSO-E stops reporting a closed fleet instead of reporting zeros (Germany
  in 2023 after 15 April). They are written as `eps`, with a loud warning,
  since a feed that simply stops looks the same.
- Any other week without data gets no line and keeps the base rating. Countries with
  nuclear `GKFX` but no ENTSO-E nuclear output, or the other way round, are
  reported and left out.

The scenario's `data/GKRATE.inc` must include the file after the base
ratings (the command warns if it doesn't):

```gams
$if EXIST '../data/GKRATE_ENTSOE.inc' $INCLUDE '../data/GKRATE_ENTSOE.inc';
```

The nuclear availability is a Calibration Input: nuclear output that it
fixes by construction is not evidence in Backcast validation.

## Thermal availability

The `thermal-availability` command writes
`<scenario-path>/data/GKRATE_THERMAL_ENTSOE.inc`: one `GKRATE` per fossil,
biomass or waste (area, technology) and Backcast Calendar week. The rating
is the country's Thermal Availability for the technology's fuel group
(`COAL`, `GAS`, `OIL`, `OILSHALE_PEAT`, `BIOMASS`, `WASTE`): ENTSO-E's
installed capacity of the group as a share of its `GKFX` (at most 1), less
the share ENTSO-E reports out of service that week. It reads the files of
`download --query installed_generation_capacity --query
unavailability_of_generation_units`.

- Technologies are grouped by their `GDFUEL` acronym, read from the input
  GDX. An electricity-producing fuel that is neither in a group nor listed
  as ungrouped (nuclear, heat, ...) raises an error, so a new fuel can't
  silently keep full availability.
- Only the latest revision of each outage report counts, and cancelled or
  withdrawn reports are dropped. Rows that the download repeats exactly
  count once (10,495 of 69,492 in 2023). Planned and forced outages are
  averaged over the hours of each week.
- A group without ENTSO-E installed capacity keeps its base `GKRATE`, and a
  country without outage reports only has `GKFX` scaled to the installed
  capacity; both warn.
- The ratings are saved to `backcastoutput/thermal_availability.csv`, and
  `backcastoutput/thermal_capacity.csv` checks `GKFX` against ENTSO-E's
  installed capacity and observed output per country and group,
  including solar and wind (check only).

The scenario's `data/GKRATE.inc` must include the file after the base
ratings (the command warns if it doesn't):

```gams
$if EXIST '../data/GKRATE_THERMAL_ENTSOE.inc' $INCLUDE '../data/GKRATE_THERMAL_ENTSOE.inc';
```

Thermal Availability is taken from capacity and outage reports, never from
observed output, so the fossil mix stays a Validation Metric.

## Transmission availability

The `transmission-availability` command writes
`<scenario-path>/data/XKRATE_ENTSOE.inc`: one `XKRATE` per Balmorel line
(`IRRRE`, `IRRRI`) and Backcast Calendar week, for the directions whose
ENTSO-E transmission outage reports describe the whole border. The rating is
the direction's Transmission Availability: the capacity the reports leave in
service, capped at the Observed Flow Limit, as a share of that limit,
averaged over the minutes of the week. It reads the files of
`download --query unavailability_of_transmission --query crossborder_flows`
and the Observed Flow Limits (`XKFX`) from the input GDX, so run
`transmission-flow-limit` first.

- Only the latest revision of each report counts, cancelled reports are
  dropped, and rows the download repeats exactly count once. Planned and
  forced outages both count. Where reports overlap, the lowest remaining
  capacity holds.
- Reports on an "Operational Security" asset are dropped: Svenska kraftnät
  and Fingrid file year-long operational security limits on the Swedish and
  Finnish borders as planned maintenance, and a TSO limiting a border for
  its own grid is not an outage.
- A border made of several ENTSO-E zone pairs (e.g. one to Italy, whose
  bidding zones are one Canonical Region) sums the pairs' remaining
  capacities; a pair without a report at that time counts its largest
  reported capacity.
- A direction is rated only if all three hold. Every other direction keeps a
  rating of 1.
  - Its largest reported capacity is at least `--min-reported-share` (0.5)
    of its Observed Flow Limit. Smaller values report a single line of the
    border (0 then means one circuit is out, not the border).
  - It isn't a border of Core's flow-based market coupling (AT, BE, CZ, DE,
    FR, HR, HU, NL, PL, RO, SI, SK on both sides), whose reports give no
    border capacity.
  - Observed flow exceeded the reported capacity, by more than 10 MW or 2%
    of the largest report, in less than `--max-exceeded-share` (0.2) of the
    hours with a report. More often means the reports don't describe the
    border's capacity.
- Every Balmorel line between the two zones gets the direction's rating. A
  rating of 0 is written as `eps`, since Balmorel reads 0 as 1.
- The weekly ratings are saved to
  `backcastoutput/transmission_availability.csv`, and every direction's
  limit, report counts, filter values and the reason it was not rated to
  `backcastoutput/transmission_availability_borders.csv`.

The scenario's `data/XKRATE.inc` must include the file after the base
ratings (the command warns if it doesn't):

```gams
$if EXIST '../data/XKRATE_ENTSOE.inc' $INCLUDE '../data/XKRATE_ENTSOE.inc';
```

Transmission Availability is taken from outage reports, never from observed
flows, so cross-border flows stay a Validation Metric. Flows only decide,
once per direction and for the whole year, whether its reports are credible,
and can only remove a rating (see
[ADR 0016](../adr/0016-transmission-availability-from-outage-reports.md)).
The [weekly flow cap](#weekly-flow-cap) gives that up for weekly flow energy.

## Weekly flow cap

The `weekly-flow-cap` command writes `<scenario-path>/data/XFLOWCAP_S.inc`:
one `XFLOWCAP_S` per Balmorel line (`IRRRE`, `IRRRI`) and Backcast Calendar
week. The value is the direction's Weekly Flow Cap: ENTSO-E's mean observed
flow in that direction over the week's hours with data, as a share of the
direction's Observed Flow Limit. It reads the files of
`download --query crossborder_flows` and the Observed Flow Limits (`XKFX`)
from the input GDX, so run `transmission-flow-limit` first.

Balmorel's `xflowcap` addon turns the share into a cap on the week's energy
(a Backcast Calendar week is a Balmorel season):

```gams
SUM(T, IHOURSINST(S,T) * VX_T(Y,IRE,IRI,S,T))
  =L= XFLOWCAP_S(IRE,IRI,S) * SUM(T, IHOURSINST(S,T)) * (XKFX(Y,IRE,IRI) + VXKNACCUMNET(Y,IRE,IRI))
```

Within the week Balmorel places the energy in whichever hours it likes, up
to each hour's capacity (`XKFX` × `XKRATE`); over the week it moves no more
than was observed.

- Negative flow values count as 0.
- A week with flow data in fewer than `--min-hours-share` (0.5) of its hours
  is not capped, nor is a direction without flow data. Missing data is not
  zero flow.
- A share that rounds to 0 is written as `eps`, which closes the direction
  for the week.
- Every Balmorel line between the two zones gets the direction's share.
- The cap has no slack. Zero flow always meets it, so it can't make the
  model infeasible.
- `IHOURSINST` weights both sides, so a sampled run caps the sampled hours'
  weighted energy.
- The weekly shares, hours with data and mean flows are saved to
  `backcastoutput/weekly_flow_cap.csv`.

The backcast's option files switch the addon on as soon as the file exists
(the command warns if `model/balopt.opt` doesn't):

```gams
$if EXIST '../data/XFLOWCAP_S.inc' $Setglobal XFLOWCAP yes
```

Delete `XFLOWCAP_S.inc` to run without the cap.

The Weekly Flow Cap is the one Calibration Input taken from a Validation
Metric. It fixes the ceiling of each direction's weekly flow energy by
construction, so with the cap on, Flow Validation is evidence only for
weekly under-use and the shape of the flow within the week, and a run without
the cap is the test of trade (see
[ADR 0017](../adr/0017-weekly-flow-cap-from-observed-flows.md)). In 2023, 172
of the 179 directions with an Observed Flow Limit are capped, 565 TWh at a
limit-weighted mean share of 0.28.

## Must-run floor

The `must-run-floor` command writes the data of Balmorel's `MUSTRUN` addon
to `<scenario-path>/data/`: `MUSTRUN_ZONE.inc`, `MUSTRUN_ZONE_RRR.inc`,
`MUSTRUN_GROUP.inc`, `MUSTRUN_GROUP_FFF.inc` and, last,
`MUSTRUN_FLOOR.inc`, whose existence switches the addon on. The floor is
the lowest hourly output ENTSO-E reports for a country's fuel group in a
Backcast Calendar week in which the day-ahead price stayed at or below
`--price-threshold` (40 €/MWh, nominal) for at least `--min-hours` (4)
hours. `--every-week` groups (biomass and waste, paid regardless of the
price) are floored in every week.

- The country's price is the load-weighted mean of its zones' prices.
- Floors are capped at Balmorel's available capacity (`GKFX` × `GKRATE`),
  so run `thermal-availability` first; the command warns if
  `GKRATE_THERMAL_ENTSOE.inc` is missing.
- Without any floor, no files are written. A `MUSTRUN_FLOOR.inc` left from
  an earlier run is warned about, not deleted.
- The floors are saved to `backcastoutput/must_run_floor.csv`.

The floor fixes only the bottom of the fossil mix; the rest of it stays a
Validation Metric.

## VRE level

The `vre-flh` command scales the weather year's wind and solar full-load
hours per country and kind (solar, onshore, offshore), so that the output
Balmorel can produce in the Backcast Year (`GKFX` × FLH × the mean weekly
`GKRATE`) equals ENTSO-E's reported output (see
[ADR 0012](../adr/0012-vre-level-from-observed-output.md)). Every area of a
country and kind gets the same factor, so the hourly profiles and the spread
between areas stay as the weather year wrote them.

- Wind is every technology with fuel `WIND`; solar is `GSOLE` technologies
  with fuel `SUN`, so solar heat isn't counted. Offshore areas are named
  `*_OFF_Existing_RG<n>` or `*_VRE-OFF_*` by the weather year.
- Where ENTSO-E reports no offshore output for a country with Balmorel
  offshore capacity (SE4, FI, IE), onshore and offshore share one factor,
  since ENTSO-E books small offshore farms as onshore.
- A factor outside `--bounds` (0.6-1.5) is not written and warns: such a
  gap is a capacity or reporting problem. So does a country without a
  generation file (UK), and an area with `GKFX` but no full-load hours.
- Both files are always written, even without lines, and the command
  appends their `$include` to the scenario's `WNDFLH.inc` and
  `SOLEFLH.inc`. The weather year overwrites those, so rerun `vre-flh`
  after every weather-year run. Rerunning is safe: on scaled input data
  the factors are 1 and the files don't change.
- The factors are saved to `backcastoutput/vre_flh.csv`.

A country's annual wind and solar output is then a Calibration Input; the
hourly timing still comes from the weather year and stays a check.

## Demand profiles

The `demand-profile` command writes `<scenario-path>/data/DE_VAR_T_ENTSOE.inc`:
the hourly ENTSO-E actual load of the Backcast Year on the Backcast
Calendar, as `DE_VAR_T` of the electricity users `OTHER` and `RESE` (set
equal to `OTHER`) in every region with electricity demand. `PII` keeps its
profile. Balmorel scales `DE_VAR_T` to the annual `DE`, which still comes
from the scenario's input data, so only the shape is replaced. It reads the
load files `download --query load` fetched; it does not fetch.

It exists because the weather-year electricity demand profiles
(`classic_demand.csv`) are corrupt from 2022 onwards: negative hours down to
-1e13 in LV and LT, spikes of 20-60 times the median in NL and EE, and
copies of one profile in sub-areas. In the 2023 backcast, NL's demand
peaked at 136 GW (observed: about 19 GW). The weather-year demand step now
[checks the profiles](multi_weather_year_input.md#demand-plausibility-check),
but the backcast should use the observed load anyway.

- Regions and the current profiles are read through GAMS from the
  scenario's cached `<scenario>_input_data.gdx`, as for
  [nuclear availability](#nuclear-availability), with the same staleness
  warning and `--reload-input`.
- Bidding zones are summed to their Canonical Region Name (`IT-*` → `IT`);
  an hour missing in one zone is missing for the region. Balmorel regions
  take the load of their Canonical Region Name, so all `DE4-*` take `DE`'s
  and `FIN` takes `FI`'s.
- Hours outside 0.2-3 times the profile's median, or missing, are
  interpolated. A region with more than 2% such hours takes its current
  profile from the input data instead, with the same cleaning, and if that
  fails too it keeps its current profile unchanged, with a warning. Regions
  without ENTSO-E load (the UK, and CY, LU, MT, TR in 2023) also take the
  input data. The file's header lists the source and number of
  interpolated hours of every region; check it.
- The command appends this line to the scenario's `data/DE_VAR_T.inc` if it
  isn't there, creating the file to include base's first if needed:

  ```gams
  $if EXIST '../data/DE_VAR_T_ENTSOE.inc' $INCLUDE '../data/DE_VAR_T_ENTSOE.inc';
  ```

  Writing new weather-year data (`run_weatheryear`, `write_scenario_data`)
  overwrites `DE_VAR_T.inc`, so run `demand-profile` again afterwards.

Caveats:

- ENTSO-E actual load is total load. It includes demand that Balmorel
  models endogenously: heat pumps, electric boilers, EV charging and
  electrolysis. Using its shape for the exogenous users counts part of
  their temperature and time-of-day variation twice: in
  `backcast_PABFHMTP_R2023`, +42.5 TWh too much load in December–February
  and −27.1 TWh too little in June–August. From the second run of a year
  on, `demand-level` replaces the profile with the netted demand profile,
  which subtracts the previous run's own heating hour by hour (see
  [Netted demand profile](#netted-demand-profile)).
- The demand profile is a Calibration Input: the load-shape correlation in
  [Backcast validation](../postprocessing/validating_backcast.md) is no
  longer independent evidence. Only the annual level and the endogenous
  demand remain to be validated.

## Demand level

The `demand-level` command writes `<scenario-path>/data/DE_ENTSOE.inc`: the
annual `DE` of the Backcast Year per region and user. Per zone k, the
Demand Level is

X_k = (L_k − T_k − E_k − O_k)(1 − d_k)

- L_k is ENTSO-E's load over the Backcast Calendar.
- T_k is the previous backcast run's transmission losses (`TRANS_LOSSES`).
  ENTSO-E's load contains them, but Balmorel adds them on top of `DE`.
- E_k is the electricity the previous run used for heat
  (`ENDOGENOUS_ELECT2HEAT`), which Balmorel adds back endogenously.
- O_k is the previous run's distribution losses on anything but exogenous
  demand: `DIST_LOSSES` less `EXOGENOUS` × d/(1 − d), per Balmorel region.
  That is the losses on its electric heating, and the 1-2% of wind and
  solar output that Balmorel books as distribution loss (`DISLOSS_E_AG`;
  6.7 TWh in the compared countries in `backcast_R2023` of 2026-11-10).
- d_k is Balmorel's distribution loss (`DISLOSS_E`), weighted by the input
  data's `DE`.

Balmorel's load as `format` compares it (`EXOGENOUS`,
`ENDOGENOUS_ELECT2HEAT`, `DIST_LOSSES` and `TRANS_LOSSES`) is then
ENTSO-E's, if the run's heating and losses stay as they were. They respond to prices, and so to the level: E2H falls by about
0.3 TWh per TWh of `DE`. The level is therefore iterated over runs (see
[ADR 0015](../adr/0015-demand-level-net-of-the-models-own-heating.md)):

1. **Iteration 0**: a solved full-year backcast. For a new Backcast Year,
   generate the level with `--heat eurostat` first (below), and solve.
2. Run `format` on the solved run (`--scenario-name` if it isn't
   `<folder>_R<year>`). It writes `backcastoutput/balmorel_load.csv`,
   which `demand-level` reads by default, so `demand-level` takes the run
   formatted last. To take another run without formatting it, give
   `demand-level --scenario-name <name>` (the run as in
   `model/MainResults_<name>.gdx`, read from there unless it is the
   formatted run; the cache is left as it is), or `--load-results PATH`
   for a `balmorel_load.csv` elsewhere.
3. Run `demand-level` (`--heat model` is the default) and solve again.
4. Repeat 2-3 for as long as you like. The command prints the previous
   run's residual, X_k less that run's exogenous load, summed over Europe
   and summed in absolute terms over countries. It is what that run's load
   missed ENTSO-E's by, net of distribution losses. Around 10 TWh summed
   over countries is as close as the other errors allow; nothing stops the
   iteration for you.

The previous run must be the one that solved with the scenario's current
`DE_ENTSOE.inc`. The command warns where that run's exogenous load is more
than 1% off the file's level, and it stops if `balmorel_load.csv` holds
more than one scenario, another year, or not every hour of the calendar (a
sampled run).

- ENTSO-E's load is its mean over the Backcast Calendar times 8760 hours.
  Balmorel spreads `DE` over 8760 hours whatever its time steps cover, so
  the calendar's 8736 hours get back the observed load. The previous run's
  losses and heating, summed over the calendar's 8736 hours, are scaled to
  8760 the same way.
- ENTSO-E's `DE_LU` load is split between DE and LU by Eurostat final
  consumption, and each takes its own heating and losses. IE's load is
  Ireland's control area, without Northern Ireland (see
  [Downloading ENTSO-E data](#downloading-entso-e-data)). A zone covering
  several Balmorel regions (DE4-*) sums their heating and losses, and its
  level is split by the input data's `DE`, as it is over the users.
- Missing load hours are filled with the zone's mean; more than 2% missing
  warns.
- A country keeps its input `DE`, with a warning, without ENTSO-E load
  (UK, TR), if one of its zones is not in the previous run, if a level is
  not positive, or if its load net of losses over Eurostat final
  consumption is outside `--coverage-bounds` (0.8-1.3; AL in 2023). A
  country without Eurostat data (CH) is written, with its coverage
  unchecked.
- Eurostat data is fetched from the public dissemination API (no key) and
  cached in `--eurostat-data-path` (default `<scenario-path>/eurostatdata`),
  one JSON file per dataset and year. With `--heat model` it is only used
  for the coverage check, the DE_LU split and the summary.
- The summary is saved to `backcastoutput/demand_level.csv`. Next to the
  level (`NewTWh`) and the input data's `DE` (`InputTWh`, the previous
  level after the first run), it reports the previous run's heating
  (`E2H_TWh`), transmission losses (`TransLossTWh`), other distribution
  losses (`OtherDistLossTWh`), exogenous load (`PrevExoTWh`) and
  `ResidualTWh`, and Balmorel's electric heating less Eurostat's
  (`E2H_minus_H_TWh`).

### Netted demand profile

With `--heat model`, `demand-level` does the netting above hour by hour,
and rewrites `DE_VAR_T_ENTSOE.inc` as well
([ADR 0019](../adr/0019-demand-profile-iterated-net-of-the-models-own-heating.md)):

X_{k,t} = (L_{k,t} − T_{k,t} − E_{k,t} − O_{k,t})(1 − d_k)

with the previous run's terms taken per hour from `balmorel_load.csv`.

- ENTSO-E's load is cleaned first, as for the observed demand profile:
  hours outside 0.2–3 times the median are interpolated, and a zone with
  more than 2% of them is not netted. X itself is not cleaned.
- X, floored at 0, becomes the `DE_VAR_T` of every user the region has `DE`
  for (`OTHER`, `RESE` and `PII`). The shape of its whole exogenous demand
  is therefore X.
- The level is X's mean times 8760, so the level and the profile are one
  series. Balmorel's load is then ENTSO-E's in every hour, as long as the
  run's heating and losses stay as they were. Both are iterated together.
- DE4-* share DE's netted profile. LU takes its share of DE_LU's load hour
  by hour, as its level does.
- Regions whose level isn't written, or whose ENTSO-E load fails the check
  (AL, BA in 2023), keep the observed demand profile, which is written into
  the same file. The command also adds the file's `$include` to
  `DE_VAR_T.inc` if a weather-year run removed it.
- `--no-net-profile` writes the level only.

The summary adds, per country:

- `HourlyResidualTWh`: X less the previous run's exogenous load, summed in
  absolute terms over hours and zones.
- `FlooredHours` and `FlooredTWh`: the hours where X was below 0 and their
  energy (2 hours in IT, about 0 TWh, in the 2023 dry run).
- `WinterSummerLoad` and `WinterSummerNetted`: the December–February mean
  over the June–August mean, of ENTSO-E's load and of X.

Where Balmorel's electric heating is wrong, X carries the error. IT's
netted profile is 0.56 times as high in winter as in summer, against 0.98
for its load, so the ratio gap is part of the electric-heating finding.
The command prints the hourly residual summed over countries. The first
netted step from `backcast_PABFHMTP_R2023` starts from 192 TWh, against
8.1 TWh annual.

`--heat eurostat` leaves out the electricity Eurostat reports for heating
instead of E_k, with no T_k or O_k: households' space and water
heating (`nrg_d_hhq`) and electric boilers and heat pumps in district
heating (`nrg_bal_c`). It needs no previous run, so it is how the first
run of a new Backcast Year gets its level. Its load misses ENTSO-E's by
the model's electric heating less Eurostat's and by the transmission
losses and O_k. Electric heating in services has no Eurostat split, so with it
that heating stays in `DE` and is counted again by Balmorel's tertiary
heating. `--basis eurostat` (only with `--heat eurostat`) takes Eurostat
final consumption less heating instead of ENTSO-E's load.

The scenario's `data/DE.inc` must include the file after base's `DE.inc`
(the command warns if it doesn't):

```gams
$include '../../base/data/DE.inc';
$if EXIST '../data/DE_ENTSOE.inc' $INCLUDE '../data/DE_ENTSOE.inc';
```

The INDUSTRY and INDIVUSERS addons adjust `DE` again after `DE.inc`, so the
scenario's own `INDUSTRY_DE.inc` and `INDIVUSERS_DE.inc` must include
base's and then `DE_ENTSOE.inc` again (the command warns if one doesn't).

A country's total load is a Calibration Input; its electric heating
(`E2H_minus_H_TWh`) stays a Validation Metric. Read it knowing the scopes
differ: Balmorel's E2H also covers industry and services.

## Price Year

All generated prices are in €2016. Nominal prices are converted from USD
at the Eurostat annual-average EUR/USD rate of the Backcast Year and
deflated with the annual euro-area HICP. Both tables are bundled in
`pybalmorel.backcasting.pricelevel` (see
[ADR 0009](../adr/0009-price-year-bundled-deflator-table.md)), with the
Eurostat dataset codes next to them; extend them when a new year is needed.

## Fuel prices

The `fuelprices` command converts historical daily fuel prices into Balmorel's
season- and hour-resolved `FUELPRICE(YYY,AAA,FFF,SSS,TTT)` input, so a
Backcast sees the fuel prices of the actual year. It reads two CSV files
from `<historicalprices-path>`:

| Fuel | File | Unit |
|---|---|---|
| `NATGAS` | `natural_gas_TTF_<year>.csv` (TTF futures, see [below](#getting-the-ttf-price-files)) | €/MWh, converted to €/GJ |
| `COAL` | `Rotterdam Coal Futures Historical Data.csv` (must cover the year) | USD/t, converted to €/GJ with 30.2 GJ/t |

### Getting the TTF price files

Yahoo Finance only lets paying users download its history as CSV. Instead,
open <https://finance.yahoo.com/quote/TTF%3DF/history/>, choose a date range
(it can span several years), and save the page from the browser as HTML.
Then run `ttf-csv` on it:

```bash
python -m pybalmorel.backcasting ttf-csv \
    "2020-2025 Dutch TTF Natural Gas Calendar (TTF=F) Stock Historical Prices & Data - Yahoo Finance.html" \
    <historicalprices-path>
```

This writes one `natural_gas_TTF_<year>.csv` per calendar year on the page,
overwriting any that already exist. Each file has the columns
`Date,Open,High,Low,Close,Adj Close,Volume`. `Date` has no year (`Dec 30`),
and `Volume` has no thousands separators, so the file is valid CSV. The
`fuelprices` command uses `Adj Close`.

Daily prices apply to the UTC calendar day on the Backcast Calendar,
carrying the last price forward over weekends and holidays. Two files are
written to `<scenario-path>/data/`:

- `FUELPRICE_SERIES.inc` — the (S,T)-resolved NATGAS and COAL prices.
- `FUELPRICE_CONSTANT.inc` — flags every other fuel as constant over the year.

The scenario's own `FUELPRICE.inc` replaces base's, so it is what provides
the annual prices of every other fuel. pybalmorel leaves its contents alone
and only appends an `$if EXIST` include of `FUELPRICE_SERIES.inc` at its
end; a scenario without one gets one that includes base's `FUELPRICE.inc`
first. A `FUELPRICE.inc` that still holds the series tables (written by an
earlier pybalmorel) is refused: delete the tables from it and run again.

Only natural gas and coal are covered; oil is not covered yet. For annual
averages instead, see the
[average fuel prices CLI](economics.md#average-fuel-prices-cli).

## CO2 tax

The `co2-tax` command converts the EEX EUA primary-auction results into
Balmorel's `TAX_CO2_ST(YYY,CCC,SSS,TTT)` input (see ADR 0002 in the
Balmorel repo) and writes `<scenario-path>/data/TAX_CO2_ST.inc`. It reads
`emission-spot-primary-market-auction-report-<year>-data.xlsx`, found
anywhere under `<historicalprices-path>`, downloaded from
[EEX](https://www.eex.com/en/market-data/market-data-hub/environmentals/eex-eua-primary-auction-spot-download).

Only successful auctions are used. Days with several auctions (EU, DE, PL)
get the mean clearing price, and days without one carry the last price
forward.

Every country gets the EUA price. Use `--co2-override COUNTRY=VALUE`
(repeatable, Balmorel `CCC` names, nominal €/tCO2 of the Backcast Year) for
countries with a different carbon price, such as the UK, or `0` for
countries without one.

:::{note}
`fuelprices` and `co2-tax` never edit the scenario's options, but they warn
when Balmorel would ignore what they wrote:

- `balopt.opt` (the scenario's own, else `base/model/balopt.opt`) must set
  `FUELPRICE_DOL=YYY_AAA_FFF_SSS_TTT` and `TAX_CO2_DOL=YYY_CCC_SSS_TTT`.
- `HYDROGEN_FUELPRICE.inc` must not assign COAL or NATGAS prices, since
  `FUELPRICE_HYDROGEN` overrides `IFUELPRICE` wherever it is nonzero.
:::

## Configuration

- **API Key**: set `ENTSOE_API_KEY` in `.env`, or provide it when prompted.
- **GAMS Path**: set `GAMS_SYSTEM_DIR` in `.env` for Balmorel result processing.
- **Output**: raw ENTSO-E data in `<entsoe-data-path>`; Eurostat data in
  `<scenario-path>/eurostatdata/`; XKFX, XKRATE, GKRATE, MUSTRUN, WNDFLH, SOLEFLH, DE,
  DE_VAR_T, fuel price and CO2 tax overrides written to `<scenario-path>/data/`;
  summaries and validation data in `<scenario-path>/backcastoutput/`.

## Data flow

1. Raw ENTSO-E data fetched via `pybalmorel.entsoe` (`download`) and saved
   as CSV.
2. The XKFX override is computed from the ENTSO-E flows
   (`transmission-flow-limit`), the XKRATE overrides from the transmission
   outage reports (`transmission-availability`), the XFLOWCAP_S caps from the
   observed weekly flows (`weekly-flow-cap`), the GKRATE overrides from the ENTSO-E
   nuclear output (`nuclear-availability`) and from installed capacity and
   outages (`thermal-availability`), the MUSTRUN files from output and
   prices (`must-run-floor`), the WNDFLH and SOLEFLH overrides from wind
   and solar output (`vre-flh`), and the DE_VAR_T and DE overrides from the
   ENTSO-E load and the previous run's heating, or Eurostat's for the
   first run (`demand-profile`, `demand-level`).
3. Historical prices are mapped onto the UTC Backcast Calendar and written
   (`fuelprices`, `co2-tax`).

The Backcast is then run in Balmorel and
[validated](../postprocessing/validating_backcast.md).
