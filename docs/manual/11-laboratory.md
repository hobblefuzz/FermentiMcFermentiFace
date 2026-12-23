# 11 · Laboratory

[Manual](README.md) · [Inventory, costs and trace](10-inventory-costs-trace.md) · next: [How the values are computed](12-how-values-are-computed.md)

[Instruments](#instruments) · [Quick analysis](#quick-analysis) · [Blending](#blending) · [Pasteurisation](#pasteurisation) ·
[Titration](#titration)

Everything here works without a batch: for bought sake, a test or a sample of a friend.

## Instruments

Page *Instruments*. What you enter once is offered everywhere.

| Section | What for |
|---|---|
| **Calibration for new batches** | offsets for Brix and ABV |
| **Ways of measuring** | what the first measurement of a batch starts with |
| **Pycnometer flasks** | weight empty and with water; when measuring, only the flask with the sample is weighed |
| **Tares for weighing rice** | bowls, cloths, trays |

**Weigh a pycnometer with water:** distilled water, the same temperature as later the sample, no bubble, dry outside. Repeat it three times and take
the mean.

**Check a refractometer:** distilled water has to show 0.0.

## Quick analysis

![Quick analysis: Brix and pycnometer give density, Baumé, SMV, ABV and extract](img/lab_quick.png)

Page *Calculators*. Brix and density of a sample give Baumé, SMV, ABV and extract. Nothing is stored.

A label only shows the SMV? *SMV known* also gives the density. *Acids by titration* converts ml of NaOH to acidity.

## Blending

![Blending: water to bring a genshu to 15.5 %](img/lab_blend.png)

Mix sakes from several batches or dilute them. Leave **up to two volumes empty** and enter as many targets; the calculator finds the volumes.

| Question | Leave empty | Target |
|---|---|---|
| How much water for 15.5 %? | water | ABV 15.5 |
| How much of a drier sake for SMV +2? | the drier sake | SMV 2 |
| 10 L at 15.5 % from genshu and water | both | ABV 15.5 and volume 10 |

**+ From a batch …** takes over volume and last analysis. *Not reachable* means that a volume would have to be negative: both sakes lie on the
same side of the target.

**Try it in a glass first**, 100 ml with the same shares. Numbers do not taste.

## Pasteurisation

Heat works with **temperature and time**. Pasteurisation units put both into one number: 1 PU = 1 minute at 60 °C. Each 7 °C more work ten times
as fast.

| Core temperature | Minutes for 25 PU |
|---|---|
| 55 °C | 130 |
| 60 °C | 25 |
| 63 °C | 9 |
| 65 °C | 5 |
| 68 °C | 2 |

![Plan of a pasteurisation: heating, holding, cooling and the PU](img/lab_pasteur.png)

- **Plan (phases):** heating, holding and cooling with their rates. Heating up and cooling down count as well.
- **Measured:** real temperatures of the core. **Paste …** from a list, or **From a tracker …**; set its interval to 60 s beforehand.
- **Hold at the peak:** how long must the peak be held for the target? At 65 °C with slow warming the ramps can be enough.
- **Save run …** keeps it. From a batch: *Pasteurisation → Calculate PU …*, **Apply to the step** brings the result back.

![Hold at the peak](img/lab_hold.png)

**How many PU?** The dashboard proposes 25, the value of [brewsake.org](https://www.brewsake.org). It is a guide, not a guarantee: how well a sake
keeps also depends on hygiene, alcohol and storage. More heat costs aroma. Change it under *Model*.

**Measure in the bottle:** a thermometer in one more bottle of the same size, filled with water, in the coldest place of the bath. Bath and
bottle are far apart at first.

## Titration

Acidity (*san-do*) and amino acidity (*amino-san-do*) with sodium hydroxide 0.1 mol/L.

![Titration of a genshu with two runs each](img/lab_titration.png)

| Step | How often | Why |
|---|---|---|
| **+ NaOH factor** | every new bottle, then monthly | the solution gets weaker with time; the factor corrects it |
| **+ Ethanol blank** | every new bottle of ethanol | ethanol itself uses up a little NaOH |
| **+ Titration** | every sample, two runs each | the mean counts; the runs should agree within 0.10 ml |

Without factor and blank the page calculates with 1 and 0 and says so. For comparing your own batches that is often enough.

**Two ways for the amino acidity:**

| | Ethanol | Formol |
|---|---|---|
| Added | 25 ml ethanol, about 96 % | 5 ml neutral formalin |
| Method of | the Japanese research institute NRIB; without formaldehyde | the National Tax Agency of Japan, the official one |
| Mind | end concentration 65–75 %, shown by the page | **formaldehyde is toxic and can cause cancer:** only with a fume hood, gloves and goggles |

What to do step by step is on the page itself: **Procedure & constants**.

- Carbon dioxide counts as acid. Shake the sample well or warm it up briefly.
- NaOH is **caustic**: goggles and gloves.
- **SMV** and **ABV** are optional and give the *Amakara index*: above 0 it tastes rather sweet, below rather dry.
- *Titrate …* in a measurement or an analysis brings the acids into the batch.
- Chemicals of the type *Lab reagent* are booked from the inventory.

**Usual values:** acidity 1.0–2.0, amino acidity 0.8–2.0. Rough guides, not limits.
