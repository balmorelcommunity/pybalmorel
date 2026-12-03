# Cap each direction's weekly flow at the observed weekly flow

The Observed Flow Limit (ADRs 0005, 0010) and the Transmission Availability
(ADR 0016) bound a direction's flow hour by hour, but nothing bounds how much
of the week Balmorel uses it. The last backcast run before this decision
(R2023, `backcastoutput/flows.csv` as of 2026-12-01, 168 directions) moves
about the right total across borders, 573 TWh against 562 TWh observed, but
in the wrong weeks and on the wrong borders:

- Balmorel's weekly flow exceeds the observed one in 46% of direction-weeks.
- Balmorel runs a direction above 90% of its limit for a whole week in 6% of
  direction-weeks; observed flow does so in 1%.
- The weekly gap, Σ |Balmorel − observed| over direction-weeks, is 308 TWh.

The **Weekly Flow Cap** of a direction in a week is ENTSO-E's mean observed
flow in that direction over the week's hours with data, as a share of the
direction's Observed Flow Limit. A Backcast Calendar week is a Balmorel
season, so Balmorel's `xflowcap` addon caps the season's energy on every line:

```
SUM(T, IHOURSINST(S,T) * VX_T(Y,IRE,IRI,S,T))
  =L= XFLOWCAP_S(IRE,IRI,S) * SUM(T, IHOURSINST(S,T)) * (XKFX(Y,IRE,IRI) + VXKNACCUMNET(Y,IRE,IRI))
```

Within the week Balmorel may place the energy in whichever hours it likes,
up to each hour's capacity (`XKFX` × `XKRATE`). Over the week it may move no
more than was observed. `weekly-flow-cap` writes the shares to
`XFLOWCAP_S.inc`; the backcast's option files switch the addon on
(`XFLOWCAP=yes`) as soon as the file exists, like the must-run floor.

- Negative flow values count as 0, since each direction's flow is its own
  gross flow.
- A week with flow data in fewer than half its hours (`--min-hours-share
  0.5`) is not capped, nor is a direction without data. Missing data is not
  zero flow.
- A share that rounds to 0 at four decimals is written as `eps`, which
  closes the direction for the week. Balmorel's `$` conditions read eps as
  nonzero, so the equation is generated.
- Every Balmorel line of a direction gets the direction's share, so the
  lines' caps add up to the observed weekly energy.
- The cap has no slack: zero flow always meets it, so it can't make the
  model infeasible.
- The cap is a share of capacity, not an energy, so the addon also works for
  a prospective scenario given weekly shares from elsewhere, and scales
  with invested capacity.
- `IHOURSINST` weights both sides, so in a sampled run (the F run's 7-hour
  sampling) the cap holds on the sampled hours' weighted energy.

## Calibrating on a Validation Metric

This is the first Calibration Input taken from a Validation Metric. Every
other one says what was available that year, from data other than the
results it calibrates (CONTEXT.md), and ADR 0016 rejected a ceiling from
observed flows for exactly that reason. The user chose it knowingly on
2026-12-01: outage-based ratings alone leave the flows misplaced across
weeks and borders, and the backcast's purpose now is to test dispatch and
prices given the observed trade volume.

What that costs:

- **Weekly over-use is no evidence.** A direction's weekly flow can't
  exceed the observed one by construction. Flow Validation still shows
  weekly under-use (the cap can't push flow up) and the hourly shape within
  the week.
- **The gap moves to prices.** Where Balmorel would have traded more, the
  price spread between the two zones widens instead. Prices, the fossil mix
  and hydro timing stay Validation Metrics and are now the main evidence on
  trade.
- **A prospective run can't be given it.** A 2030–2050 study has no
  observed weekly flow. It would need weekly shares from elsewhere, e.g. a
  statistic of observed shares across years and borders. This backcast
  can't say whether such a statistic works, since it is calibrated on the
  year's own shares.
- A backcast with the cap shows how well Balmorel dispatches given the
  observed weekly trade, not whether it predicts trade. A run without the
  cap (delete `XFLOWCAP_S.inc`) is the test of trade.

## Considered options

The caps below were applied to the same run's flows without re-dispatching,
so they bound the effect rather than forecast it:

| Weekly cap per direction                        | Binds in       | Cuts    | Weekly gap      |
| ----------------------------------------------- | -------------- | ------- | --------------- |
| Observed weekly share (chosen)                  | 46% of weeks   | 160 TWh | 308 → 149 TWh   |
| 90th percentile of its observed weekly shares   | 23%            | 73 TWh  | 308 → 249 TWh   |
| 75th percentile of its observed weekly shares   | 33%            | 120 TWh | 308 → 240 TWh   |
| Its observed annual share, every week           | 42%            | 185 TWh | 308 → 252 TWh   |
| Europe-wide 90th percentile of weekly shares    | 19%            | 66 TWh  | 308 → 284 TWh   |

- **A percentile or the annual share per direction**: rejected. They come
  from the same observed flows, so they are no more knowable, and they
  close a fifth of the gap at most. The remaining gap after the chosen cap
  (149 TWh) is all under-use, which no cap can close.
- **A Europe-wide share**: the only knowable option. Rejected for now
  because it closes 8% of the gap. It stays the candidate for a
  prospective scenario.
- **An hourly cap at the observed flow**: rejected. It would fix the flows
  entirely and leave nothing about trade to validate.
- **A penalised slack**, as the must-run floor has: rejected. The cap can't
  make the model infeasible, and a penalty would be one more price to tune.

## Consequences

In 2023, 172 of the 179 directions with an Observed Flow Limit are capped.
The capped energy is 565 TWh, the limit-weighted mean share 0.28, and 681
direction-weeks are closed (`eps`, on 693 Balmorel line-weeks).

- Seven directions have a limit but no observed flow data, and stay
  uncapped: AL↔MK, AL↔RS, DE↔LU and FR→LU.
- 152 direction-weeks are uncapped for too little data. IE↔UK has flow
  data in only 4,217 of 8,736 hours, so 26 weeks each way are uncapped.
  DK1↔UK (Viking Link) has data only from 19 December 2023, when it opened,
  so 50 weeks each way are uncapped. Its Observed Flow Limit nevertheless
  gives it about 1.4 GW for the whole year. That is a flaw in the Observed
  Flow Limit (a link that opened during the year), not in the cap.
- Parallel Balmorel lines of one direction can't trade energy between them
  beyond their own share, since each has its own cap.
- Cross-border flows are no longer a clean Validation Metric
  ([`CONTEXT.md`](../../CONTEXT.md)): their weekly energy is a ceiling set
  from them.
