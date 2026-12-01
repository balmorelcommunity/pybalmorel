# New-Plant Parameters are means over what Balmorel built, from the Input Data

The common definitions describe `Capital Cost|…`, `Efficiency|…` and
`Lifetime|…` as properties "of a newly installed plant", one value per
region and year, and `Investment|Energy Supply|…` as the money spent per
year. The NMSF Template asks for 21 `Capital Cost|Electricity|…` and 33
`Investment|…` variables. MainResults holds investment costs only as
annuities spread over the years, so neither can be derived from it. The
Input Data (ADR 0020) holds each unit's own data: investment cost
(`GDINVCOST0`, or the area's `GINVCOST`), efficiency (`GDFE`, times the
area's `GEFFRATE`) and lifetime (`GDLIFETIME`).

Balmorel offers many units under one IAMC Variable: sizes, variants and
vintages. In DTU's data, `Capital Cost|Electricity|Gas|w/o CCS` covers
back-pressure gas turbines at 0.58 M€/MW up to small back-pressure CCGTs at
1.27 M€/MW. So a New-Plant Parameter is the mean over the units Balmorel
invested in, weighted by the capacity invested in since the previous model
year. In a Balmorel scenario's first model year, the weights are all it had
invested in by then. Parents are means with the same weights. Investment
is, per unit, its Capacity Additions times its investment cost, plus
electricity storage and transmission between regions. So the Reader now
takes technology data from the Input Data too, not only `DE` and `DH`.

## Considered options

- **Offered: the plain mean over every unit an area may invest in
  (`AGKN`).** It is always filled, but its value depends on how many sizes
  and variants the catalogue happens to hold, not on what the model chose.
  It also needs the technology type and fuel of units never built.
  `GDTYPE` and `GDFUEL` are GAMS acronyms, which the gdx reader gives as
  empty; only the `GDATA.csv` that `Balmorel.load_incfiles` writes next to
  the gdx names them, a second file to pass.
- **Built where possible, Offered elsewhere, with a note.** It fills the
  gaps, but one column then holds two meanings, and it still needs
  `GDATA.csv`.
- **Weighted by all invested capacity in place, not by what was added.**
  It describes the fleet, not new plants, and it moves slowly as old
  vintages stay in the mean.
- **Not reporting them, as before.** The NMSF Template asks for them, and
  the Input Data has them.

## Consequences

- Built units come from MainResults, which already gives their technology
  type and fuel, so the conversion needs no more than the gdx.
- A variable is empty where nothing under it was built. Investment is empty
  in a Balmorel scenario's first model year, as Capacity Additions are; the
  other three are not.
- A unit counts under one commodity. A CHP plant counts under Electricity,
  as Balmorel's capacity and investment cost for it are electric, and an
  electrolyser that also delivers heat counts under Hydrogen. So
  `Investment|Energy Supply|Heat` isn't Capital Cost times
  `Capacity Additions|Heat`, which includes CHP heat.
- Wind, solar, hydro and waste heat units get no Efficiency: Balmorel gives
  them a placeholder of 1. Heat pumps show their COP, above 100%.
- Capital cost can't be checked against the results. Efficiency can: in a
  model year where single-output units' output per fuel doesn't match
  their efficiency in the Input Data, none of these variables are
  reported, with a Conversion Note. GDATA is the same in every model year,
  so the wrong file fails wherever the units it differs in can be checked,
  while a year whose results don't add up fails alone. Withholding the
  whole Balmorel scenario, as first decided, let one unit in 2024_kountouris'
  2020, a model year that wasn't optimised, withhold 2025 to 2050 too,
  where its 200-odd checked units match exactly. Where GDATA lacks a unit
  Balmorel built, the file can't be the run's, so the whole Balmorel
  scenario is withheld.
- A cross-border line's investment counts half to each country, as
  Balmorel's objective charges each direction half. Balmorel has no
  distribution grid, and heat and hydrogen storage and hydrogen
  transmission have no IAMC Variable here, so they are not reported.
- Without Input Data none of these are reported, and no note says so.
- The NMSF Template asks for no Efficiency or Lifetime, so
  `limit_to_template` drops them there.
