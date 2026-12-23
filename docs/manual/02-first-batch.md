# 2 · Your first batch

[Manual](README.md) · [Quick tour](01-quick-tour.md) · next: [Glossary](03-glossary.md)

One batch from the recipe to the tasting: 3.5 kg of rice with the recipe that comes with the dashboard, a sake with
[sokujo moto](03-glossary.md#process) and three additions. This chapter shows what to enter and when. It does not teach brewing;
the recipe's schedule names every step with its temperature.

**You need:** scale, thermometer, and for the measurements a refractometer (Brix) and a hydrometer or pycnometer (density).

**Trying it out first:** start a batch with a *day 0* some weeks ago, enter what you like and delete it afterwards
(**⋯ → Delete …**).

| When | What | Where |
|---|---|---|
| before | [recipe](#1-check-the-recipe), [create the batch](#2-create-and-start-the-batch) | Templates |
| day 0 | [start](#2-create-and-start-the-batch), [log the Moto](#3-log-the-moto) | Stages |
| day 2–11 | [yeast and three additions](#5-follow-the-schedule) | Stages |
| each time rice is steamed | [rice lot](#4-rice-lots-optional), optional | Rice & Koji |
| from day 11 | [measure](#6-measure), [read the course](#7-read-the-course) | Moromi |
| around day 33 | [press](#8-press), [dilute, pasteurise, bottle](#9-after-pressing) | Stages |
| afterwards | [taste, finish](#10-taste-and-finish) | Product analysis |

## 1. Check the recipe

*Templates → Sokujo standard*

![Size & ratios: vessel volume, rice, koji and water in percent, and the amounts computed from them](img/first_size.png)

- **From the vessel** computes the rice from the size of the fermenter. **Fixed rice amount** takes the amount of rice.
- Change only the size at first. All other amounts follow.

![Stages: day, shares and amounts of Moto, the three additions and the steps after them](img/first_template.png)

- One row per stage. Left the shares you can change, right the amounts that follow from them.
- The rows after *Tomezoe* have no rice and water: they are the later steps with their planned day.

Below: additions such as lactic acid and yeast, targets, process and schedule. Leave them as they are for the first batch.
**Save** if you changed something. All fields: [chapter 4](04-recipes-and-planning.md).

## 2. Create and start the batch

1. **+ New batch** in the template. The batch gets the date as its name; click on it to change it, then **Save**.
2. Look through the *Schedule* and buy what is missing. *Costs → Inventory check* lists all amounts.
3. On the day of the Moto: **Start …**, check *Day 0 (start)*, **Start batch**.

![Planned batch with the start form](img/first_start.png)

> The start freezes the recipe, and the start time stays as well. Later deviations are logged, so plan and reality stay side by
> side. Until the start everything can be changed.

## 3. Log the Moto

After the start the schedule shows real dates.

![Schedule with dates, tasks, amounts and temperatures; Log at tasks that make an entry](img/first_schedule.png)

- **Log** at a task: opens a form filled with the planned amounts. When it is saved, the task is done.
- **Checkbox:** a task without an entry, just tick it off.

Press **Log** at the first task:

![Form for an addition with the planned water, kakemai, koji and extras](img/first_addition.png)

1. Correct *Date & time* and the amounts to what really went in.
2. *Extras:* tick what was added with it. The yeast follows on day 2 and is not ticked yet.
3. **Save**. If the time differs from the plan, all later dates move along.

Amounts of kakemai and koji are **dry rice**. If you weigh the steamed rice, create a rice lot before the addition ([step 4](#4-rice-lots-optional)).

## 4. Rice lots (optional)

*Rice & Koji → + Rice lot*, when the rice is weighed for washing

![Form for a rice lot: dry input, soaking and steaming with gross weights and tares](img/first_rice.png)

- Enter the dry input first. Add the weights after soaking and steaming later: a click on the row opens the lot again.
- The weight gain shows whether the rice took up as much water as planned.
- In the addition, choose the lot under *From lot*: then you enter the steamed weight and the dashboard computes the dry rice.

Skip this step if you do not weigh the rice after soaking and steaming. More: [chapter 5](05-rice-and-koji.md).

## 5. Follow the schedule

*Home* shows every day what is next.

| Day (plan) | Stage | What to do |
|---|---|---|
| 2 | yeast | **Log** at the task with the dry yeast |
| 8 | Hatsuzoe, first addition | **Log** |
| 9 | Odori, rest | tick off |
| 10 | Nakazoe, second addition | **Log** |
| 11 | Tomezoe, third addition | **Log**: moromi day 1 |

Something remarkable? *Moromi → + Note*, with the date.

## 6. Measure

From Tomezoe on, once a day if possible, at the same time. **+ Log measurement**, on the phone the **+**:

<img alt="Form for a measurement with density, Brix and temperature; Baumé, SMV and ABV are computed below" src="img/first_measurement.png" width="420">

1. Filter the sample, shake out the carbon dioxide, let it reach the temperature your instruments are made for.
2. **Density:** pick what you read: SG, Baumé, SMV or the weights of a pycnometer. The others follow from it.
3. **Brix** from the refractometer, **Temperature** of the moromi.
4. Baumé, SMV and ABV appear at the bottom at once. Compare them with the day before, then **Save**.

- ABV from Brix and SG is an estimate. If you measure it directly: *Alcohol → Measured*.
- Stay with one way of measuring during a batch. The dashboard points out a change.
- Offsets of your instruments: *Instruments*, before the start of the batch, or *Moromi → Measurements → Settings*.

## 7. Read the course

![Course: Baumé falls, ABV rises, with target, forecast and reference as bands](img/first_course.png)

- **Baumé** (blue) falls as the sugar ferments, **ABV** (green) rises.
- **Dashed orange:** target Baumé. **Dashed blue:** forecast. Where they meet, the sake is ready to press.
- **Bars (ΔBé):** drop per day. Red: slower than the limit.
- **Bands:** a [reference course](03-glossary.md#words-of-the-dashboard), if one is chosen at the top right. The dashboard comes
  without any; your first finished batch can become one.

![Forecast: moromi day, distance to the reference, day the target is reached, ABV then](img/first_forecast.png)

The forecast needs at least three measurements and a fermentation that is slowing down. It gets better every day; small numbers
below a value are its uncertainty.

| Warning | Meaning | Look at |
|---|---|---|
| *Possible stall* | Baumé hardly fell twice in a row | temperature, stirring, measurement |
| *Very fast* | more than the limit per day | temperature too high |
| *Molality … close to the yeast's limit* | much sugar and alcohol dissolved, the yeast has a hard time | adding water |
| *Baumé levels out above the target* | at this pace the target is not reached | temperature, target |

The dashboard only points these out. What to do is your decision. More: [chapter 6](06-following-the-moromi.md).

## 8. Press

When the target is reached, or when it tastes right: *Stages → Pressing & after → + Pressing*.

![Form for the pressing: litres, ABV and kasu](img/first_pressing.png)

Enter the pressed litres, the ABV and the weight of the kasu. If you press in portions, log each; they add up. The warnings of the
fermentation end here.

## 9. After pressing

Same card, in the order you do it:

![Table of the steps after pressing with the volume left in the tank](img/first_after.png)

- **+ Dilution:** water down to the bottling strength. The form shows how much it takes in total.
- **+ Step:** racking, filtration, pasteurisation, maturation, bottling, each with the volume left. More: [chapter 7](07-pressing-to-bottle.md).

## 10. Taste and finish

*Product analysis*

![Yield: litres, ABV, kasu and the diluted sake](img/first_yield.png)

**+ Tasting:** fill in what you notice, everything may stay empty. Taste again after weeks and months; the card shows how the sake
develops. More: [chapter 8](08-tasting-and-analysis.md).

![Tastings with taste profile and aroma wheel](img/first_tasting.png)

Nothing more to do with the batch: **⋯ → Finish the batch**. It can still be tasted, corrected and reopened.

## 11. The next batch

- **⋯ → Save as template …** if the recipe should become a new template. Change **one** thing for the next batch.
- **⋯ → Save as reference …** if the course was good: the next batch is compared with it day by day.
- *Analysis* shows both batches side by side.
