# 6 · Following the moromi

[Manual](README.md) · [Rice and koji](05-rice-and-koji.md) · next: [Pressing to bottle](07-pressing-to-bottle.md)

[Measuring](#measuring) · [Table](#table-of-measurements) · [Course and forecast](#course-and-forecast) ·
[Reference courses](#reference-courses) · [Analysis charts](#analysis-charts) · [Adding water](#adding-water) ·
[Warnings and limits](#warnings-and-limits)

## Measuring

Two readings of the same sample are enough: **density** and **Brix**. Everything else follows from them.

| Density by | You enter | Good to know |
|---|---|---|
| **SG** | specific gravity | electronic density meters, most brewing hydrometers |
| **Baumé, SMV** | scale of a Japanese hydrometer | made for 15 °C; bring the sample to this temperature |
| **Pycnometer** | flask with sample, in g | most exact with a scale to 0.001 g; needs only 10 ml. The flask's own weights come from *Instruments → Pycnometer flasks*. |

| ABV | You enter | Good to know |
|---|---|---|
| **From Brix + SG** | nothing more | estimate; good for the course, less so for a label |
| **Measured** | reading of an ebulliometer, a distillation or a laboratory | *Dilution factor* if the sample was diluted: 1:1 = 2 |

- A new measurement starts with the ways of the last one.
- **+ ABV measured as a comparison** keeps both values. From several pairs, *Settings* proposes an ABV offset.
- *Acids* takes acidity and amino acidity; **Titrate …** leads through a complete [titration](11-laboratory.md#titration).
- *Exclude from ΔBé and forecast* for a sample that went wrong. The value stays in the table.

**For comparable values:** same time of day, stirred first, filtered, free of carbon dioxide, sample at the instrument's temperature.
Drops in the refractometer evaporate; read quickly.

## Table of measurements

![Measurements: entered values on the left, computed values on the right of the line](img/moromi_table.png)

Left of the line stands what was entered, right of it what was computed. **Columns** chooses what is shown. The most useful ones:

| Column | Read it like this |
|---|---|
| **Baumé** | the main value. Yellow or red: off the reference. |
| **ΔBé** | drop per day. Guide values for sake (Hiroshima): 0.4–0.6 early, 0.5–0.7 at the peak, 0.2–0.5 at the end. |
| **vs ref** | +1.0 = the batch is where the reference is a day later |
| **Temp** | mean of the tracker since the last measurement, otherwise the value entered |
| **Orig. ext., Dissol.** | how much of the rice has dissolved. If both hardly rise, the rice is dissolving slowly. |
| **Molality** | load on the yeast by sugar and alcohol |

A tracker is chosen under **⋯ → Batch settings → From tracker**.

## Course and forecast

The [course chart](02-first-batch.md#7-read-the-course) in chapter 2 shows the lines. In detail:

- **Forecast (dashed):** a curve through your measurements that flattens out, as fermentations do. The straight dotted line continues the
  mean drop; it usually promises the end too early.
- **Shaded range at the target:** 90 % confidence interval. It gets narrower with more measurements.
- **Target reached:** *not at this pace* means Baumé levels out above the target.
- **Final Baumé:** where it would end if the moromi was left alone.
- **ABV at the target:** from the line of Baumé over ABV of this batch.

**Too dry, too sweet?** Compare *Final Baumé* with the target:

| Final Baumé | Meaning |
|---|---|
| clearly below the target | there is room: press on the day the target is reached |
| near the target | the last days get slow; small changes in temperature move the end a lot |
| above the target | the sake stays sweeter than planned unless something changes |

## Reference courses

A reference is Baumé and ABV per moromi day, with the spread that still counts as normal (± SD).

![Reference course with bands for Baumé and ABV](img/moromi_reference.png)

- **Choose it** at the top right of the *Course* card, or in the template for all new batches.
- **Bands:** dark = ± 1 SD, light = ± 2 SD. In the table, values beyond 1 SD turn yellow, beyond 2 SD red.
- **Where from:**
  - a good batch: **⋯ → Save as reference …**
  - several batches: *Analysis → Save as reference …* computes mean and spread per day
  - by hand: *References → + New reference*, points from a book or a brewery
- With a reference, the *very fast* warning is off: the bands say it better.

Only compare what is comparable: same type of moto, similar koji share, water and temperature.

## Analysis charts

![A/B line, BMD, dissolution and molality](img/moromi_charts.png)

| Chart | What it shows |
|---|---|
| **A/B line** | Baumé over ABV, nearly straight. Where it meets the target Baumé, you read the ABV at pressing. A steeper line = less alcohol for the same Baumé. |
| **BMD** | Baumé × moromi day. Rises, peaks, falls. A high, late peak tends to mean that sugar piles up, a low, early one that the yeast uses it up quickly. |
| **Dissolution** | dissolved rice per kg. A flat line: hardly any more rice is dissolving. |
| **Molality** | near *caution* the yeast tires, at the *limit* it stops |

Dotted: the reference course.

## Adding water

Water added during the fermentation (*oimizu*): *Stages → + Addition*, *Stage = other …* with a name, only water filled in. If it belongs
to a planned stage, choose that.

Water lowers Baumé at once without anything having fermented. The dashboard takes that into account:

- **ΔBé** shows the part of the fermentation only; a drop marks the row.
- **Forecast:** earlier measurements are converted to the water that is in the batch now (light dots in the chart).

## Warnings and limits

![Settings of the measurements: calibration, limits, end of the fermentation](img/moromi_settings.png)

*Moromi → Measurements → Settings*, for this batch only. **Template values** brings back the limits of the recipe.

| Setting | Default | Meaning |
|---|---|---|
| **Stall below** | 0.2 °Bé/day | *possible stall* when the drop is smaller twice in a row |
| **… only while Baumé above** | 1 °Bé | no such warning near the end, when a slow drop is normal |
| **Very fast above** | 0.7 °Bé/day | off with a reference |
| **Caution above, yeast's limit** | 4.5 and 5.0 mol/kg | molality; sake yeast stops at about 5 |
| **Brix offset, ABV offset** | 0 | calibration of your instruments, act on *Brix + SG* only |
| **Ends when** | target Baumé | or *Fermentation done*: the drop falls below *Done below* |

Warnings also reach the [phone](15-connections.md#messages-on-the-phone) and Home Assistant.
