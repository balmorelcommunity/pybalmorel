# Hydro Step Costs Explained

A simple explanation of how `get_reservoir_hydro()` sets the cost (VOM) of reservoir hydro, using NO2 in 2023 as the example. For settings and output files, see [Reservoir Hydro](multi_weather_year_input.md#reservoir-hydro).

## The idea

A reservoir producer can save water for later. It runs a little when prices are low, and runs hard only when prices are high. With a single cost, all of an area's reservoir hydro would start at the same price.

Each area's reservoir hydro is therefore split into 10 equal **Reservoir Steps**, and each step costs more than the one before:

> **price a step asks for = water value + step cost**

| Part | What it says | Where it comes from |
|---|---|---|
| Water value | How valuable water is right now | Balmorel calculates it |
| Step cost | How much *more* hydro asks for when it runs harder | ENTSO-E data, written to `GOMVCOSTO` |

The ten step costs together are the **Hydro Bid Curve**.

## What a step cost is

> The cost of step 6 is how much higher the price typically is when hydro runs at 50–60% of capacity than when it runs at 0–10%, **in the same week**.

Two weeks in NO2 (nominal €/MWh):

| Week starting | Average price at 50–60% | Week's level (price at 0–10%) | Difference |
|---|---|---|---|
| 9 January | 123 | 36 | **87** |
| 25 September | 40 | −43 | **83** |

The prices are far apart, but the differences are almost the same. Over the whole year, a regression gives a typical difference of €79.4. Converted to €2016 (× 0.814), plus the €1 that step 1 is set to, step 6 costs **€65.6**.

All ten steps for NO2 (€2016/MWh):

| Step | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---|---|---|---|---|---|---|---|---|---|
| Cost | 1 | 25 | 42 | 52 | 59 | 66 | 71 | 77 | 93 | 111 |

## How it is calculated

For each ENTSO-E zone, from one year of hourly hydro output and day-ahead prices:

1. **Scale the output.** Divide it by the zone's highest output (the 99.9th percentile), so it runs from 0 to 1.
2. **Sort each week.** Sort the week's prices from low to high, sort its outputs from low to high *separately*, and put the two lists side by side. This ignores which price and output really occurred in the same hour ([why?](#why-sort-prices-and-outputs-separately)).
3. **Sort into bands.** Put every hour in one of 10 bands: 0–10%, 10–20%, and so on.
4. **Run a regression.** Explain every hour's price as *its week's level + its band's premium*. The premium is how much higher the price is in that band than in the lowest band ([why a regression?](#is-the-step-cost-an-average-or-a-regression-result)).
5. **Never let the cost fall.** If a band comes out cheaper than the one below it, the two are averaged.
6. **Convert.** Change to €2016 and add `lowest_vom` (€1 by default), which is the cost of step 1.

## Common questions

### Is the step cost the lowest price seen in that band?

No, it is a typical price, and it is measured relative to the week. The lowest price would depend on a few unusual hours: in NO2's 0–10% band it was −€62.

### Is the step cost an average or a regression result?

A regression result. It fits this to all hours of the year at once:

> price in an hour = level of its week + premium of its band

It is not a straight line through price and output. Each band gets its own premium, so the curve can have any shape.

Once the week levels are known, a band's premium is simply the average of *price − week level* over its hours. The regression is needed to find the week levels, because most weeks don't reach every band. In NO2 in 2023, only 19 of 53 weeks had hours at 0–10%, and only 2 had hours in all ten bands. Averaging the prices in each band directly would mix expensive and cheap weeks: step 10 would come out at €145 above step 1 instead of €135, because its hours come mostly from expensive winter weeks.

### Why subtract the week's price level?

It mostly reflects how scarce water and power were that week. That is the water value's job, so including it in the step cost would count it twice.

### How can a week's level be negative?

Many weeks never drop to 0–10% output. The regression then estimates what the price would have been there, from the bands the week did reach. The result can be negative.

### Why sort prices and outputs separately?

It does throw away real information: which price and output occurred together. The reason is how Balmorel works. Within a week, Balmorel's hydro follows one rising curve, so a higher price always means the same or more output. In reality this is only roughly true, because other things also affect hydro.

So the question is: *which curve makes Balmorel's hydro vary as much as real hydro did, given the real prices?* Sorting answers that. It matches the week's spread of prices to its spread of outputs. Using the real hours instead gives a flatter curve, and then hydro swings too much.

### Why does sorting work, and when doesn't it?

It works when the order is already real. A reservoir has limited water, so the producer saves it for the hours with the highest prices. The hours with the highest price are then mostly also the hours with the highest output, and sorting only tidies up the exceptions. Where that isn't true, sorting invents a relation: it *always* gives a rising curve, even from random data.

The real, unsorted hours show which case a zone is in. This was tested by predicting each zone's real hourly output from the real prices, the curve and each week's total output (2023, error in % of capacity, median of the 24 zones that pass):

| Test | Error with the curve | Error if output were constant all week |
|---|---|---|
| Real data | 12 | 16 |
| 2023 curves used on 2024 | 13 | 17 |
| Outputs shuffled at random within each week | 23 | 16 |

The curve beats a constant output in 23 of 24 zones (not NO1). With shuffled data, it loses in all of them. In theory, the curve only beats a constant output when the correlation is above about 0.5, which is the limit each zone has to pass.

Wind power gives an independent estimate of the slope, since it moves the price but has no direct reason to change reservoir output:

- **Nordics: supported.** The sorted curve agrees with the wind estimate in 7 of 9 zones (the real hours in 3). In NO2 and NO5 it is about 15% and 30% too steep.
- **Continent: less certain.** The sorted curve agrees in CH, but looks too flat in DE, FR and AT. Elsewhere, wind says too little to tell. Part of the match there may just be that price and hydro share the same daily rhythm.

### When is the median curve used instead?

When a zone's own data can't be trusted:

- price and hydro don't rise and fall together: the rank correlation (ρ) in a typical week is below 0.5,
- it has less than 200 MW of hydro,
- fewer than 3 bands have at least 50 hours, or
- there is no usable ENTSO-E data.

The median is taken across **zones**, not weeks: each step gets the middle value of all zones that passed. How much the differences vary from week to week is *not* checked.

### Does Balmorel use the hourly prices as a cost?

No. The prices are only used to estimate the ten step costs. Each step then has one fixed cost, the same in every hour of the year.

### So where does the water value come from?

It is a result, not an input. Balmorel gets the weekly inflow and the reservoir limits, and decides when to use the water. The water value is what one more MWh of water would be worth (the shadow price of `QHYRSSEQ`).

- **Full-year run:** water can be moved between weeks, so the water value only changes when a reservoir reaches a limit.
- **Rolling run with reservoir levels from a full-year run:** each week has a fixed amount of water, and so its own water value.

### Can water be left unused?

Yes. The water value can't go below zero. If the price doesn't cover the cost of the steps needed to use all the water, Balmorel spills the rest. This isn't necessarily an error, as the inflow input may be too high. In a Backcast, compare hydro generation with ENTSO-E to judge it.

## Limitations

- **The top steps are probably too high.** When hydro is already at full capacity, the price can rise above what hydro asked for.
- **The costs belong to one year.** They follow that year's water and prices (`curve_year`).

## See it for a region

```bash
python -m pybalmorel.weatheryear.reservoir_hydro_plot 2023 --entsoe-path ../entsoedata -r NO2
```

Run it from the weatheryear folder, after the `reservoir_hydro` step. The figure `hydro_bid_curve_hours_NO2_2023` has three panels:

- **Top:** how hard hydro ran in every hour of the year. Each row is a week, and each column is an hour of the week.
- **Bottom left:** the sorting of one week. Open circles are the real hours, and filled dots are the same prices with the sorted outputs.
- **Bottom right:** all weeks together, with each week's level removed. The large outlined dots are the band premiums from the regression, and the orange staircase is the step costs Balmorel gets.

The method in full is in the docstring of `pybalmorel.entsoe.hydro_bid_curve`, and the design choices are in [ADR 0020](../adr/0020-reservoir-hydro-as-a-weather-year-step.md).
