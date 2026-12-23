# 8 · Tasting and analysis

[Manual](README.md) · [Pressing to bottle](07-pressing-to-bottle.md) · next: [Water](09-water.md)

[Analyses](#analyses-of-the-sake) · [Tasting](#tasting) · [Reading the result](#reading-the-result) ·
[Other sakes](#other-sakes) · [Batches side by side](#batches-side-by-side) · [What goes with what](#what-goes-with-what)

## Analyses of the sake

*Product analysis → + Analysis*

![Analyses with ABV, SMV, acidity and the map of sweetness and acidity](img/taste_analyses.png)

- Same ways of measuring as in the moromi. They are separate, so they do not change course or forecast.
- **Sample** says what was measured: genshu, diluted, stored, bottled.
- **Acidity, amino acidity:** enter the values, or **Titrate …** for a complete [titration](11-laboratory.md#titration).
- **\*** = computed, for example SMV from the density.

The **map** shows sweetness and acidity together: left sweet, right dry, top rich, bottom light. The cross at SMV 0 and acidity 1.4 is only
for orientation.

## Tasting

*Product analysis → + Tasting*

![Tasting form: circumstances, appearance and nose with the groups of aromas](img/taste_form.png)

| Step | What to enter |
|---|---|
| **1 New tasting** | date, taster, sample, serving temperature, for a bottle the days since it was opened |
| **2 Appearance** | clear or cloudy, colour, sediment |
| **3 Nose** | intensity and aromas. One click: noted. Two: a fault. Three: off again. |
| **4 Palate** | sliders from 0 to 5. Untouched ones stay empty and do not count. |
| **5 Conclusion** | quality, mark from 0 to 10, food |

**Everything is optional.** Five sliders and one sentence are better than no tasting.

**For comparable tastings:** same glass, same temperature, not more than five or six sakes, and first write down, then talk. Several people
can enter their own tasting of the same sake.

## Reading the result

![Tasting result with palate, aromas, type, protocol and development](img/taste_result.png)

| Part | Shows |
|---|---|
| **Palate** | profile of the chosen tasting; dotted: mean of all |
| **Aromas** | noted aromas in eight groups; faults in red |
| **SSI type** | aromatic or restrained, light or rich; gives Kunshu, Sōshu, Junshu or Jukushu. Needs nose intensity and body. |
| **Protocol** | the tasting in words |
| **Over time** | from the second tasting on: how each value develops |

A click on a row in the list shows that tasting. Good moments: after pressing, after pasteurisation, then every few months.

## Other sakes

*Sensory → Sakes & tastings* lists your batches with a tasting together with sakes you bought or were given.

![List of sakes with tastings, mark, type and aromas](img/taste_sakes.png)

- **+ Sake:** what the label says. Only the name is required.
- **+ Bottles bought:** cellar with price and *drink by*. *Drink one* books a bottle.
- **Compare:** tick two or three sakes, for example your own beside a model:

![Three sakes compared: profile, type and figures](img/taste_compare.png)

## Batches side by side

*Brewing → Analysis:* tick the batches, **Analyse**.

![Courses of four batches with mean and spread, two highlighted](img/taste_courses.png)

- Choose the value at the top: Baumé, ABV, SMV, BMD, drop per day, temperature.
- **Highlight** up to three batches. The others stay in the background.
- **Mean ± SD** shows the usual range. **Save as reference …** makes a [reference course](06-following-the-moromi.md#reference-courses) of it.

![Key figures of the batches with mean and range](img/taste_figures.png)

*Key figures* puts plan, rice, course, sake and tastings in one table, with **Export** for a spreadsheet. Batches of others can be taken in
with *Batches → Import …*.

## What goes with what

The *Correlation* card looks for relations between the figures: does more koji go with more acidity? Does a warmer moromi go with less
fruit?

| View | Question |
|---|---|
| **Over batches** | how do two quantities, X and Y, go together? With scatter plot and matrix. |
| **What goes with …** | which quantities go along most clearly with one value? |
| **Days within batches** | does a warm day go with a faster drop the day after? |

How to read it:

- **ρ and r** run from −1 to +1. Near 0: no relation. ρ is the more robust one with few batches.
- **95 % interval:** if it contains 0, the direction is open.
- **p and q:** how likely this is by chance. The more pairs you look at, the more look good by chance; **q** corrects for that. Rather
  trust q.
- Below five batches nothing is computed. Up to about ten, one batch can change the picture.

A relation is a hint, **not a cause**. To find out, change one thing in the next batch and mark it as an
[experiment](04-recipes-and-planning.md#before-the-start).
