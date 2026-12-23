# 9 · Water

[Manual](README.md) · [Tasting and analysis](08-tasting-and-analysis.md) · next: [Inventory, costs and trace](10-inventory-costs-trace.md)

[What matters](#what-matters-in-brewing-water) · [Your waters](#your-waters) · [Calculator](#the-calculator) · [Result](#reading-the-result) ·
[Target profiles](#target-profiles) · [Salts](#salts)

Page *Water*. It blends the waters you have and adds salts so that the values fit a target. You can brew without it: a soft drinking water
without iron is a good start.

## What matters in brewing water

| Value | Why it matters |
|---|---|
| **Iron, manganese** | the most important ones: they colour the sake and spoil the taste. At most 0.02 mg/L each. |
| **Potassium, magnesium** | food for koji and yeast; more of them makes the fermentation livelier |
| **Calcium** | helps the enzymes of the koji |
| **Chloride, sulfate** | come with the salts; sulfate tends to lower the amino acids |
| **Hydrogen carbonate** | buffers acid; much of it works against the lactic acid of the Moto |
| **Total hardness** | from calcium and magnesium. Soft: slow, mild fermentation. Hard: fast, drier sake. |

Tap water that smells of chlorine: use an activated carbon filter or let it stand open over night.

## Your waters

A water is an item of the inventory, category *Water*: **+ Water** on the page leads there.

- **Values in mg/L** from the label of the bottle or the report of the water works.
- **Empty means unknown, not 0.** If the report says *below 0.01*, enter 0.01 or 0.
- **Type:** *Tap water* needs no stock. *Bottled* has a bottle size, so the calculator can say how many bottles you need.
- **Distilled / RO water** is there from the beginning. It thins out everything there is too much of.

## The calculator

![Water calculator: amount, target profile, waters and salts](img/water_input.png)

Open it from a recipe or a planned batch: *Brewing water → Water calculator*. The amount is then the total water of the plan. Opened from the
menu it calculates for any amount.

1. **Profile:** the target, see [below](#target-profiles).
2. **Waters:** tick those you can get.
3. **Salts:** tick those you have, or none.
4. **Priority:** how strongly the order of the values counts. *Balanced* is a good start.

## Reading the result

![Suggestions: amounts, resulting values against the targets, costs](img/water_result.png)

| Column | Meaning |
|---|---|
| **Best values** | as close to the target as your waters and salts allow; among equal results the cheapest |
| **Cheapest** | keeps the *must* limits, then only the price counts |
| **By hand** | after **Adjust by hand**: your own amounts, judged at once |

| Mark | Meaning |
|---|---|
| ✓ | within the limits |
| ~ | a *should* limit is missed, within what is tolerated |
| ✕ | a *must* limit is broken |
| ? | not known for one of the waters used |

- **↑ ↓** changes the order. What stands on top is met first.
- In the example hardness and sulfate pull in opposite directions: sulfate comes with magnesium or calcium, and both make the water harder.
  Hardness stands above, so sulfate stays below its target. Put sulfate on top, and it almost reaches
  its target, while the hardness goes up into its tolerance.
- **One ~ is no fault.** The targets are what is usual, not what is necessary.
- **Apply to …** writes the blend into the recipe or the planned batch, with the salts as additions and a task to weigh them.

## Target profiles

![Limits of a profile in words](img/water_profile.png)

The built-in profile shows the range of 11 Japanese brewing waters (Okuda et al., *J. Brew. Soc. Japan* 117(8), 2022) and the usual limit
for iron and manganese. Its sulfate target suits less polished rice, which brings more protein. It cannot be changed: open it and
**Duplicate**, then set your own limits.

| Priority | Meaning |
|---|---|
| **Must** | has to be kept |
| **Should** | would be good; *Tolerance* says how far it may be missed at most |
| **Ignore** | is shown but does not count |

Example: hardness *should* ≤ 4.5 °dH with 30 % tolerance = ideally up to 4.5, never above 5.85.

**1 °dH** = 17.8 mg/L CaCO₃. Conversion in chapter 12: [Water](12-how-values-are-computed.md#water).

## Salts

- Only **food grade**. The names stand for the form with water of crystallisation, as it is usually sold (Epsom salt = MgSO₄·7H₂O). Dry forms
  are stronger: check the label.
- The amounts are small, often a tenth of a gram. Use a scale to 0.01 g, or make a stock solution: 10 g in 1 L, then 10 ml hold 0.1 g.
- Gypsum dissolves slowly. Stir it into the cold water the day before.
- **+ to the inventory** creates the salt as an item. Its price then counts in the comparison and in the costs.
