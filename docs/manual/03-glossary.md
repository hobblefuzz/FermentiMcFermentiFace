# 3 · Glossary

[Manual](README.md) · [Your first batch](02-first-batch.md)

[Raw materials](#raw-materials) · [Process](#process) · [After pressing](#after-pressing) ·
[Measured values](#measured-values) · [Computed values](#computed-values) · [Tasting](#tasting) ·
[Words of the dashboard](#words-of-the-dashboard)

## Raw materials

| Term | Japanese | Meaning |
|---|---|---|
| **Koji** | 麹 | steamed rice grown through with the mould *Aspergillus oryzae*; its enzymes turn starch into sugar |
| **Koji-kin** | 麹菌 | the mould, sold as spores (*tane-koji* 種麹) |
| **Koji rice** | 麹米 *koji-mai* | the part of the rice that becomes koji |
| **Kakemai** | 掛米 | the part of the rice that is only steamed |
| **Polishing ratio** | 精米歩合 *seimai-buai* | what is left of the grain, in %: 60 % = 40 % polished away |
| **Kumimizu** | 汲水 | brewing water, as % of the dry rice (1 L per kg = 100 %) |
| **Koji-buai** | 麹歩合 | share of koji rice in all rice, in % |
| **Nuruk** | | Korean starter of grain with moulds and yeasts, for makgeolli |

## Process

| Term | Japanese | Meaning |
|---|---|---|
| **Toji** | 杜氏 | master brewer |
| **Moto**, also *shubo* | 酛, 酒母 | yeast starter: a small, sour mash in which the yeast multiplies |
| **Sokujo** | 速醸 | moto with added lactic acid; ready in about one to two weeks |
| **Kimoto, Yamahai** | 生酛, 山廃 | moto whose lactic acid comes from bacteria; takes longer |
| **Three additions** | 三段仕込み *sandan-jikomi* | rice, koji and water are added in three growing portions, so that the yeast is never diluted too much |
| **Hatsuzoe** | 初添 | first addition |
| **Odori** | 踊り | "dance": day of rest after the first addition |
| **Nakazoe** | 仲添 | second addition |
| **Tomezoe** | 留添 | third and last addition; **moromi day 1** in the table of measurements |
| **Yodan** | 四段 | a fourth addition shortly before pressing; in the example recipe the rest of the water |
| **Moromi** | 醪 | the main mash; saccharification and fermentation run side by side |
| **Dekoji** | 出麹 | taking the finished koji out |

## After pressing

| Term | Japanese | Meaning |
|---|---|---|
| **Joso** | 上槽 | pressing: separating sake and kasu |
| **Genshu** | 原酒 | undiluted sake |
| **Kasu** | 酒粕 *sake-kasu* | what is left in the press |
| **Racking** | 滓引き *ori-biki* | drawing the clear sake off the sediment (*ori*) |
| **Hiire** | 火入れ | pasteurisation, usually at about 65 °C |
| **Wari-mizu** | 割水 | water for diluting to the bottling strength |
| **Nama** | 生 | not pasteurised |
| **Nigori** | にごり | cloudy sake |
| **Koshu** | 古酒 | aged sake |

## Measured values

| Value | Unit | Meaning |
|---|---|---|
| **Brix** | °Bx | reading of the refractometer. Sugar and alcohol both raise it, so in a fermenting mash it is **not** the sugar content. |
| **SG** | – | specific gravity: density compared with water. Sugar raises it, alcohol lowers it. |
| **Baumé** | °Bé | density on another scale, usual for moromi: 0 = like water, falls during the fermentation, below 0 at the end |
| **SMV**, *nihonshu-do* 日本酒度 | – | density scale for sake, about −10 × Baumé. **Plus = drier, minus = sweeter.** |
| **ABV** | % vol | alcohol |
| **Acidity**, *san-do* 酸度 | ml | 0.1 mol/L NaOH that neutralises 10 ml of sake |
| **Amino acidity**, *amino-san-do* アミノ酸度 | ml | the same for amino acids; stands for umami and body |
| **Pycnometer** | g | small flask of exact volume; weighed empty, with water and with the sample it gives the density |

## Computed values

| Value | Unit | Meaning |
|---|---|---|
| **ΔBé** | °Bé/d | drop of the Baumé per day, between two measurements |
| **Extract** | g/100 ml | dissolved substance without the alcohol, mostly sugar |
| **Original extract** | °P | extract the mash would have if nothing had fermented yet |
| **Dissolution** | kg/kg | how much of the rice has gone into solution, per kg of rice |
| **Molality** | mol/kg | load of dissolved sugar and alcohol on the yeast; near the limit it stops |
| **BMD** | °Bé·d | Baumé × moromi day; rises to a peak and falls, its shape shows the character of the fermentation |
| **A/B line** | | Baumé over ABV, close to a straight line; shows the ABV at the target |
| **PU** | – | pasteurisation units: effect of temperature and time together; 1 PU = about 1 minute at 60 °C |
| **SD** | | standard deviation, the usual spread around a mean |

The formulas: [chapter 12](12-how-values-are-computed.md).

## Tasting

| Term | Japanese | Meaning |
|---|---|---|
| **Kire** | キレ | clean, quick finish |
| **Hine-ka** | 老香 | smell of ageing |
| **SSI type** | | four styles by aroma and body, computed from the tasting: |
| – Kunshu | 薫酒 | aromatic, light |
| – Sōshu | 爽酒 | restrained, light |
| – Junshu | 醇酒 | restrained, rich |
| – Jukushu | 熟酒 | aromatic, rich, aged |

## Words of the dashboard

| Word | Meaning |
|---|---|
| **Template** | recipe a batch is made from; later changes to it do not touch the batches |
| **Batch** | one brew with its plan and everything logged |
| **Stage** | fixed point of the process with its day: an addition, or a step such as pressing |
| **Addition** | rice, koji, water and extras that go in at a stage |
| **Extra** | acid, salt, nutrient, yeast and the like |
| **Task** | line of the schedule; hangs on a stage and moves with it |
| **Logged / shifted** | the stage is entered / moved, because an earlier one was logged at another time |
| **Day** | days since the start (Moto = day 0) |
| **Moromi day (M-day)** | in the measurements: Tomezoe = day 1. The *Forecast* card also counts the days since Hatsuzoe and says so. |
| **Reference course** | Baumé and ABV per moromi day that a batch is compared with, with its usual spread |
| **vs ref** | days ahead of (+) or behind (−) the reference |
| **Lot** | one delivery of an item, or a portion of rice you handled together |
| **Way of measuring** | how a value was found, e.g. pycnometer or hydrometer. **⇄** marks a change. |
| **≈** | estimated, not booked yet |
