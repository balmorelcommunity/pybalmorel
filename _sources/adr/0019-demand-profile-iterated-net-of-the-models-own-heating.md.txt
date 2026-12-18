# Iterate the demand profile net of the model's own electric heating, hour by hour

ADR 0015 takes the Demand Level net of the electric heating (E2H) and the
losses the previous run added on top of `DE`, so that Balmorel's annual
load is ENTSO-E's. The profile stayed the Observed Demand Profile:
ENTSO-E's total load, which already contains the real electric heating,
scaled to that level. Balmorel's own E2H then came on top of a shape that
already had heating in it, so heating's seasonal and hourly variation was
counted twice. In `backcast_PABFHMTP_R2023` Balmorel's load was +42.5 TWh
off ENTSO-E's in December–February and −27.1 TWh in June–August, against
+11.0 TWh over the year. IT was +16.9/−11.5 with an hourly correlation of
0.6, and FR +13.6/−7.8. The annual iteration can't see this.

The netting of ADR 0015 is now done per hour. For canonical region k and
hour t:

    X_{k,t} = (L_{k,t} − T_{k,t} − E_{k,t} − O_{k,t})(1 − d_k)

with the same terms as ADR 0015, taken hour by hour from the previous
run's `balmorel_load.csv`. ENTSO-E's load is cleaned first, with the
Observed Demand Profile's rule. Hours below 0.2 or above 3 times the median
are interpolated. A region with more than 2% such hours is not netted. X
itself is not cleaned. X floored at 0 is the `DE_VAR_T` of every user the
region has `DE` for (`OTHER`, `RESE` and `PII`), so the shape of its whole
exogenous demand is X. The level is X's mean times 8760, which is ADR
0015's level of the same load, so profile and level are one series.
`demand-level --heat model` writes both `DE_ENTSOE.inc` and
`DE_VAR_T_ENTSOE.inc`. `--no-net-profile` writes the level alone, as
before. Regions not netted keep the Observed Demand Profile. In 2023 these
are the countries the level doesn't write, AL and BA, whose ENTSO-E load
fails the check, and the UK, CY, MT and TR, which have none. LU takes its
share of DE_LU's load hour by hour, as its level already did.

As with the level, E2H responds to the new profile, so the profile is
iterated with it, with no damping and no enforced stop. Each run prints
the previous run's hourly residual: X less that run's exogenous load,
summed in absolute terms over hours and countries. `demand_level.csv` adds
`HourlyResidualTWh`, `FlooredHours`, `FlooredTWh`, `WinterSummerLoad` and
`WinterSummerNetted`. Add damping only if a country's residual oscillates
between runs.

## Consequences

- When the iteration converges, Balmorel's load equals ENTSO-E's in every hour. The
  load shape becomes a Calibration Input by construction, as the level
  already was. It was no longer evidence anyway, since the Observed Demand
  Profile is an input.
- Balmorel's heating error moves into the exogenous profile. On
  `backcast_PABFHMTP_R2023`, IT's netted profile is 0.56 times as high in
  winter as in summer (ENTSO-E's load: 0.98). Most of IT's 56 TWh of E2H
  (Eurostat: 10) has a winter peak. HR (0.71 against 1.03) and GR (0.76
  against 0.86) show the same. The winter/summer ratio of the netted
  profile against the load is reported as part of the heat-sector
  finding, next to E2H − H. Italy's distorted profile says more about its heating
  than the annual gap does.
- In 2023, 2 hours fell below zero (IT), about 0 TWh. The floor raises the
  rest of the profile by that energy over the year.

## Considered options

- **An observed-load backcast as a diagnostic variant.** This was proposed and
  dropped. Every hour's load would be ENTSO-E's, exogenous, with the heat
  side fixed at the standard run's dispatch and E2H taken out of the
  electricity balance. The standard run minus the variant would isolate the heat sector's
  effect on the backcast error. It needs new GAMS work to fix the heat
  side, and it doesn't fix the standard run.
- **Subtract heating along a heat-demand shape.** Take the previous run's
  annual E2H per area times that area's weather-year heat demand profile
  out of ENTSO-E's load. The shape would be knowable rather than taken from the
  model's dispatch, and E2H's own timing error would stay visible in the
  load. It was rejected as less simple: it assumes electric heating follows heat
  demand, which electric boilers and heat storage do not, and it leaves
  part of the double counting in the load.
- **Net only `OTHER` and `RESE`**, as the Observed Demand Profile does.
  Rejected: `PII` (about 30% of `DE` in AT) keeps base's own hourly
  profile, so the total would never reach X.
