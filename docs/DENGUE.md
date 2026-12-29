# Dengue: counts as first published, and a forecast to score

How far ahead could a city have seen an increase in reported dengue cases using data available at the time? The [discussion](https://github.com/orgs/Tokens4Humanity/discussions/16) could not test this on the past, because we found no archive of the weekly counts as first published. This experiment starts one.

## What is kept

Once a day, [dengue.py](../scripts/dengue.py) reads the [InfoDengue API](https://info.dengue.mat.br/services/api) for six capitals: Rio de Janeiro, São Paulo, Belo Horizonte, Brasília, Fortaleza and Manaus. When a new week has been published, it writes one file to the [observations branch](https://github.com/Tokens4Humanity/geowatch/tree/observations), `dengue/` and the first day of that week, such as `dengue/2026-12-13.json`.

- **The last 60 weeks of each city, as published that day.** For each week, the cases notified so far (`cases`) and InfoDengue's own estimate of the final count (`estimate`).
- **Three forecasts for the week four weeks after the latest reported week**, made that day. `same_as_now` repeats the latest estimate. `cases_and_season` comes from a small model that knows the last four weeks and the time of year. `without_newest_week` is the same kind of model, fitted to forecast the same week from one week further back, so it never sees the newest week.
- **A file is never changed.** If the same week is read again on a later day, the first copy stays.
- **Nothing is written when an answer looks wrong:** fewer than 500 weeks, a missing week, a week without a count, a latest week more than 28 days old, or cities that end in different weeks. The run fails, so it shows in the workflow list.

The map does not read these files. Nothing here changes an alert or an email.

## How a forecast is scored

`dengue/scores.json` is rebuilt on every run. A forecast enters it when a later copy has the week it was made for. The four-week horizon starts at the latest reported week. The actual lead is shorter because reports arrive late. For example, a December 29 snapshot of the December 13 week targets January 10, only 12 calendar days ahead. `lead_days` measures UTC calendar days from the snapshot to the start of the target week. Scores include the original timestamp in `issued`.

A target week that has already started is ineligible. Predictions have a floor of zero cases. Invalid historical predictions are skipped with a warning and the original snapshots remain unchanged.

- **Until the week is settled, the forecasts are compared with InfoDengue's estimate for it.** The count itself is still incomplete then, and would favour whichever forecast is lower. A week is settled when the newest copy is 12 weeks past it.
- **After that, they are compared with the count.** Each row says which one was used (`settled`, `compared_with`).
- **Each row keeps the first and the latest reading of the week apart**, with the count and the estimate of each. This shows how much a week grew after it was first published.

The miss is the distance between the logarithm of the forecast plus one and of the number it is compared with, plus one. A miss of 0.69 is a factor of two.

The first copy was made by hand on 29 December 2026, from the week of 13 December, with forecasts for the week of 10 January 2027. It is [kept here](https://gist.github.com/PAMF2/9597698bdce23d512180e34404db0db8#file-dengue-2026-12-13-json) until the workflow runs, and can be added to the branch as `dengue/2026-12-13.json`. A first score needs a copy that has the forecast week, about two weeks after that week ends.

## Why the latest weeks cannot be trusted

On 29 December 2026, the newest week in the API was the one that started on 13 December.

| City | Cases notified so far | InfoDengue's estimate of the final count |
| --- | --- | --- |
| Rio de Janeiro | 215 | 546 |
| São Paulo | 471 | 2,141 |
| Belo Horizonte | 80 | 1,014 |
| Brasília | 295 | 620 |
| Fortaleza | 6 | 120 |
| Manaus | 30 | 86 |

A forecast that starts from the first column would start from less than half of the number InfoDengue expects. So the forecasts start from the estimate, which is also public.

## What a test on past years showed

Before starting the copies, we tested forecasts on 2018 to 2026 with the counts as they stand today. That is kinder to every method than real use, for the reason above. The miss is on the same scale as the score. The test has 2,556 forecasts.

| Forecast of the week four weeks ahead | Average miss | When cases at least doubled |
| --- | --- | --- |
| Same week one year before | 0.942 | 1.399 |
| Same as this week | 0.415 | 1.073 |
| A model with the last four weeks of cases | 0.386 | 1.022 |
| The same with temperature, humidity and rain | 0.380 | 0.875 |
| Cases and season (the model frozen here) | 0.348 | 0.743 |
| Cases and season, with temperature and humidity | 0.351 | 0.751 |
| Cases and season, with temperature, humidity and rain | 0.352 | 0.748 |

- **The frozen model beat "same as this week"** in 38 of 52 city-years.
- **Weather helps a little when the model does not know the time of year.** The miss went from 0.386 to 0.380, and the model with weather was better in 34 of 52 city-years. The gain is mostly in the weeks when cases rose or fell fast.
- **The time of year alone helps more, and weather adds nothing on top of it that we could measure.** With the season in, the model with temperature and humidity was better in 24 of 52 city-years, which is what chance gives. The same held eight and twelve weeks ahead, and with boosted trees in place of the straight-line model.
- **The rises are mostly missed.** Cases at least doubled in four weeks, to 50 or more, 241 times. The frozen model said so 54 times and was right 9 times. Boosted trees with more of the past were right 43 times in 108, of 236 rises. "Same week one year before" was right 70 times and wrong 492 times.

So the model frozen here uses cases and season only, with a season of its own for each city. The [test script and its output](https://gist.github.com/PAMF2/9597698bdce23d512180e34404db0db8#file-dengue_forecast-py) have the details.

## Why a third forecast

[@Eduardo-Ferraz](https://github.com/Eduardo-Ferraz) rebuilt part of the past from the Ministry of Health's case file, which has the day each case was typed in. He ran the model frozen here on 2022 to 2025, starting each week from the cases typed by then, corrected for the usual delay. [His result](https://github.com/orgs/Tokens4Humanity/discussions/16#discussioncomment-20877522): the average miss went from 0.431 with final numbers to 0.780, and to 0.557 when the newest week was left out.

He tried the last version after seeing the results, so it is a lead and not a finding. His correction is also not InfoDengue's estimate, whose past values nobody kept. The copies can test it on weeks nobody has seen, which is why the third forecast is frozen too.

## Limits

- **Six cities, all capitals.** Notification may be slower in small towns, and we did not test them.
- **The model learned from final counts and is used on estimates.** If InfoDengue's estimate is off, the forecast starts off. Until a week is settled, its score also rests on that estimate.
- **One reading a day.** A count that changes twice in a day is seen once. The archive workflows queue behind each other when they overlap. A missed run can still delay the first observation.
- **The copies start in December 2026.** Nothing here can be scored before late January 2027, and one season says little.
- **Terms.** We found no license statement on the API page. Each file names InfoDengue and its address. Ask InfoDengue before wider reuse.

Run `python3 scripts/dengue.py --output DIRECTORY` to make a copy by hand. It needs only the Python standard library.
