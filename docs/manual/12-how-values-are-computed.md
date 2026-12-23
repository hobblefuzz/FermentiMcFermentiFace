# 12 · How the values are computed

[Manual](README.md) · [Laboratory](11-laboratory.md) · next: [Yeast](13-yeast.md)

[One sample](#one-sample-from-start-to-end) · [Density](#density) · [Alcohol](#alcohol) · [Extract](#extract-and-dissolution) ·
[Load on the yeast](#load-on-the-yeast) · [Course](#course) · [Forecast](#forecast) · [Recipe](#recipe) · [Rice](#rice) ·
[Yield and dilution](#yield-and-dilution) · [Pasteurisation](#pasteurisation) · [Acids](#acids) · [Blending](#blending) · [Water](#water) ·
[Comparing](#comparing) · [Where the formulas come from](#where-the-formulas-come-from)

For checking, and for those who want to know. You do not need this chapter to brew.

## One sample from start to end

The same sample runs through the first sections: a pycnometer weighing **16.84 g** empty, **27.15 g** with water, **27.33 g** with the sample;
refractometer **13.8 °Bx**; moromi day 12; batch with 3.5 kg of rice and 4.55 L of water.

| Value | Result |
|---|---|
| SG | 1.0175 |
| Baumé, SMV | 2.48 °Bé, −24.8 |
| ABV | 14.2 % |
| Extract | 9.32 g/100 ml |
| Original extract | 28.4 °P |
| Dissolution | 0.654 kg per kg of rice |
| Molality | 3.61 mol/kg |
| BMD | 29.8 |

Baumé is rounded to 2 decimals, ABV and SMV to 1. The rounded values are used in the next step.

## Density

```
SG    = (flask with sample − empty) / (flask with water − empty)
Baumé = 144.3 × (1 − 1/SG)
SMV   = −10 × Baumé = 1443 × (1/SG − 1)
```

(27.33 − 16.84) / (27.15 − 16.84) = 1.0175 → 144.3 × (1 − 1/1.0175) = 2.48 °Bé → SMV −24.8

- **Weigh to 0.001 g.** With a 10 ml flask an error of 0.01 g already is 0.14 °Bé and 0.4 % ABV.
- **15 °C or 20 °C?** Japanese hydrometers compare the sample at 15 °C with water at 4 °C. A pycnometer compares with water of the same
  temperature. The two differ by about 0.1 °Bé or 1 SMV. Stay with one way within a batch; the table marks a change.

## Alcohol

```
ABV = 1.646 × Brix − 2.703 × 145 × (1 − 1/SG) − 1.794
```

1.646 × 13.8 − 2.703 × 145 × (1 − 1/1.0175) − 1.794 = 14.2 %

Sugar raises Brix and density, alcohol raises Brix but lowers the density. From both readings follows the alcohol.

| Error | Effect on the ABV |
|---|---|
| Brix 0.1 too high | +0.16 % |
| SG 0.001 too high | −0.39 % |

- It is a curve fitted to measurements, **not a law of nature**. For the course of a batch it is good, for a label it is not enough.
- At the very beginning, with hardly any alcohol, it can show too much or too little, even less than 0.
- Compare it once per season with a distillation or an ebulliometer. The difference goes into *ABV offset*.

## Extract and dissolution

```
SG of the extract = SG + 0.0014397 × ABV − 0.00000992 × ABV²        alcohol taken out
°P                = −616.868 + 1111.14 × s − 630.272 × s² + 135.997 × s³        s = SG of the extract
Extract           = °P × s                                           g per 100 ml
Alcohol by weight = ABV × 0.78924 / SG
Original extract  = 100 × (2.0665 × A + °P) / (100 + 1.0665 × A)     A = alcohol by weight
Total water       = brewing water + 0.35 × dry rice                  0.35 = Bound water of the recipe
Dissolution       = total water × OE / (100 − OE) / dry rice         OE = original extract
```

SG of the extract 1.0359 → 9.0 °P → 9.32 g/100 ml; alcohol 11.0 % by weight → original extract 28.4 °P;
water 4.55 + 0.35 × 3.5 = 5.775 L → 5.775 × 28.4 / 71.6 / 3.5 = 0.654

- **Original extract:** the sugar the liquid would hold if nothing had fermented (Balling). It grows as long as rice dissolves.
- **Dissolution** counts what was added up to the measurement, so it can jump at an addition.
- **The bound water is an estimate.** 5 points more or less move the dissolution by about 3 %. Compare batches with the same setting.

## Load on the yeast

```
Molality = 0.1013 × extract + 0.2962 × ABV − 1.536                   mol/kg
```

0.1013 × 9.32 + 0.2962 × 14.2 − 1.536 = 3.61

From a patent of the sake brewery Hakutsuru
([JP2021136898A](https://patents.google.com/patent/JP2021136898A/ja)): sugar **and** alcohol together stop the yeast. The
patent puts the limit at 4.99 mol/kg; at 5.09 half of the cells were dead. Other yeasts may bear more or less; the limits can be
changed in the [settings of the measurements](06-following-the-moromi.md#warnings-and-limits).

## Course

```
ΔBé  = (Baumé before − Baumé now) / days between
BMD  = Baumé × moromi day                                            Tomezoe = day 1
```

**Water added in between:** SG − 1 and ABV shrink with the share *f* of the old liquid.

```
f       = total water before / total water after
SG new  = 1 + (SG − 1) × f          ABV new = ABV × f
```

Example: 250 ml into the batch above: f = 5.775 / 6.025 = 0.959 → 2.48 becomes 2.38 °Bé, 14.2 becomes 13.6 % without any fermentation. ΔBé leaves
this part out. If rice was added as well, the drop cannot be split; the row is only marked.

**Reference:** between two points a straight line. *vs ref* = day on which the reference has this Baumé, minus today.

## Forecast

A falling curve is fitted to the measurements, starting where the drop was fastest:

```
Baumé(t) = floor + c × e^(−k × (t − t₀))
```

*floor* = final Baumé, *k* = how fast it gets there. The day of the target follows from it. *Fermentation done* = day on which the drop falls
below the limit, 0.1 °Bé per day unless changed.

| Day | 12 | 14 | 16 | 18 | 20 |
|---|---|---|---|---|---|
| Baumé | 5.0 | 3.8 | 2.9 | 2.1 | 1.6 |

Result: floor −0.4 °Bé, k = 0.13 per day. Target 0 °Bé (SMV 0) on **day 33**, 90 % interval from day 27 without an end. Less than 0.1 °Bé per
day from day 27 on, at 0.4 °Bé. The straight line says day 23.

- **At least 3 points** for the curve, 4 for the interval. *Without an end* means: perhaps the target is never reached.
- **Tested** on two finished batches, with the first 4 to 5 measurements: the curve was 0.0 to 0.6 °Bé off at the end, the straight line
  0.7 to 1.8 °Bé, always too low.
- **It knows only the measurements.** Cooling down, adding water or a new addition change the course; measure again afterwards.
- **ABV at the target:** straight line of Baumé over ABV of this batch. Above: 16.9 %.

## Recipe

```
Koji rice = rice × koji %            Kakemai = rice − koji rice            Water = rice × water %
Stage     = total × share of the stage; its kakemai = its rice − its koji rice
Additions = Target × what is chosen under Per (L water, kg rice …)
Yeast     = pitch rate × rice / cells per g or ml
```

3.5 kg, 25 % koji, 130 % water → 875 g koji rice, 2625 g kakemai, 4.55 L. Moto with 9 % of the rice, 10 % of the koji and 8 % of the water:
315 g rice, of it 88 g koji and 227 g kakemai, 364 ml water. Yeast: [chapter 13](13-yeast.md).

## Rice

```
Gain           = weight / dry weight × 100 − 100                     %
Dry equivalent = amount × dry weight / last weight
```

900 g of rice weigh 1152 g after soaking: +28 %. 500 g of koji from a lot of 900 g dry and 1044 g after *Dekoji* = 431 g of dry rice.

## Yield and dilution

```
Expected genshu = yield % × (water L + koji kg × 1.2 + kakemai kg × 1.4)
Water to add    = volume × ABV / target ABV − volume
Kasu share      = kasu / dry rice × 100                              %
```

50 % × (4.55 + 0.875 × 1.2 + 2.625 × 1.4) = 4.6 L. 5 L at 16.8 % down to 16 %: 5 × 16.8 / 16 − 5 = 0.25 L.

Alcohol and water take up a little less room together than apart. The real ABV is therefore slightly higher than computed; measure after
mixing.

## Pasteurisation

```
PU per minute at T = 10^((T − 60) / 6.94) / 0.99
Holding            = PU per minute × minutes
Heating, cooling   = 6.94 / (2.303 × °C per minute) × (rate at the end − rate at the start), without sign
```

65 °C: 5.3 PU per minute. 50 to 65 °C at 1 °C per minute: 15.9 PU. Back at 1.5 °C per minute: 10.6 PU. The ramps alone make 26 PU.

Fitted to the table of [brewsake.org](https://www.brewsake.org); it agrees within about 1 % with the formula for beer, 1.393^(T − 60), which goes
back to Del Vecchio and others, 1951 ([explained here](https://craftmetrics.ca/blog/2019/pasteurization-part-1-the-science-of-pasteurization.html)).
It was found with the germs of beer. For sake it is a scale to compare runs with, not a proof of safety.

## Acids

```
F             = mg KHP / (20.422 × ml NaOH)                          NaOH factor, 0.1 mol/L
Acidity       = mean(b1, b2) × F × 10 / ml sample
Amino acidity = (mean(a1, a2) − blank) × F × 10 / ml sample          formol: no blank
Ethanol       = (sample × ABV + ethanol ml × ethanol %) / (all ml)
Amakara index = 193593 / (1443 + SMV) − 1.16 × acidity − 132.57
```

172.4 mg KHP take 8.41 ml, 171.0 mg take 8.36 ml: F = 1.0027. b = 1.52 and 1.50 → acidity 1.51. a = 1.36 and 1.40, blank 0.035 → amino acidity 1.35.
With SMV +3: amakara −0.44, on the dry side.

| 1.0 on the scale | is |
|---|---|
| Acidity | 10 mmol/L acid = 0.590 g/L succinic or 0.901 g/L lactic acid |
| Amino acidity | 10 mmol/L = 0.751 g/L glycine or 140 mg/L α-amino nitrogen |

Methods and sources: *Titration → Procedure & constants*.

## Blending

ABV, acidity and amino acidity mix by volume. The SMV does not: it is turned into the density, mixed and turned back.

5 L with 17.2 % and x L water to 15.5 %: 5 × 17.2 / 15.5 − 5 = 0.55 L; acidity 1.70 becomes 1.53.

## Water

```
Value of the blend = Σ share × value + Σ salt g/L × mg per g of the salt
Hardness °dH       = 5.6 × (Ca / 40.078 + Mg / 24.305)               Ca, Mg in mg/L
```

20 mg/L calcium and 8 mg/L magnesium: 4.6 °dH.

| 1 g/L of | adds, in mg/L |
|---|---|
| Epsom salt MgSO₄·7H₂O | Mg 99, SO₄ 390 |
| Gypsum CaSO₄·2H₂O | Ca 233, SO₄ 558 |
| Potassium sulfate K₂SO₄ | K 449, SO₄ 551 |
| Calcium chloride CaCl₂·2H₂O | Ca 273, Cl 482 |
| Magnesium chloride MgCl₂·6H₂O | Mg 120, Cl 349 |
| Table salt NaCl | Na 393, Cl 607 |
| Potassium chloride KCl | K 524, Cl 476 |
| Baking soda NaHCO₃ | Na 274, HCO₃ 726 |

Linear programming finds the shares and doses: first the *must* limits, then little water with unknown values, then the *should* limits in
their order, then the price. A water below 2 % of the blend is left out if possible. The amounts are rounded to 10 ml and 0.01 g, and the
marks belong to the rounded amounts. Reactions between the salts and the pH are not computed.

## Comparing

| Value | How |
|---|---|
| **Costs** | booked amount × price of the lot; not booked: planned amount × price of the item |
| **Type of a sake** | aromatic = *Nose* above 2.5 of 5, rich = *Body* above 2.5; the four combinations are the four types |
| **Correlation ρ, r** | Spearman (ranks), Pearson (values); interval with Fisher's z; q after Benjamini and Hochberg |
| **Mean ± SD of batches** | per moromi day, over the batches with a value on this day |

## Where the formulas come from

| Formula | Source | How sure |
|---|---|---|
| Baumé, SMV | definition, SMV = 1443/SG − 1443 | definition |
| ABV from Brix and SG | [homebrewsake.com](https://homebrewsake.com/measuring-your-sake-%e2%80%93-part-two-percent-alcohol-by-volume/), there from J. Musther | fitted curve, origin of the numbers unknown |
| SG without alcohol | principle of Tabarié (1830); numbers from the spreadsheet this dashboard began as | fitted curve, source of the numbers not known |
| °P from SG | same spreadsheet; within 0.001 °P of the fit to the ASBC tables on [Wikipedia](https://en.wikipedia.org/wiki/Brix), SG 1.00–1.12 | fitted curve, checked |
| Original extract | Balling | generally used for beer |
| Molality | [JP2021136898A](https://patents.google.com/patent/JP2021136898A/ja) | estimate for the yeast of the patent |
| Yield factors 1.2 and 1.4 | same spreadsheet | experience, set the yield after your own batches |
| PU | table of brewsake.org | checked against the formula for beer |
| Acids | methods of the National Tax Agency and the NRIB | official methods; with 96 % spirit instead of pure ethanol an approximation |
| Yeast | [chapter 13](13-yeast.md) | |

The program code is in [`dashboard/sake`](../../dashboard/sake), with tests. Found an error? Please
[open an issue](https://github.com/hobblefuzz/FermentiMcFermentiFace/issues).
