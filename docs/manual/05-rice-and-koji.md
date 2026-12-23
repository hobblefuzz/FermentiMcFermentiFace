# 5 · Rice and koji

[Manual](README.md) · [Recipes and planning](04-recipes-and-planning.md) · next: [Following the moromi](06-following-the-moromi.md)

Tab *Rice & Koji* of a batch. It is optional: additions can also be logged with the dry rice alone.

**What it is good for:** the water that the rice takes up influences how the koji grows and how fast the rice dissolves. Weights and times
make this comparable from batch to batch.

## Rice lots

A lot is a portion of rice that is soaked and steamed together: kakemai per stage, koji per koji run.

1. **+ Rice lot**, choose *Kakemai* or *Koji*, enter the **dry input**.
2. With an inventory: the rice is taken from the lot that expires first. Koji also has the koji-kin, dosed as in the plan.
3. **Save.** The weights follow later in the table.

## Weights and targets

![Table of the rice lots; a weight is being entered with its tare](img/rice_weigh.png)

Click on a cell in the row of the lot:

- **Gross:** what the scale shows. **Tare:** tick the bowls and cloths that were on it. Net weight and gain appear at once.
- **Soak** and **Steam** are entered with the weight after that step.
- The bowls and cloths come from *Instruments → Tares for weighing rice*.

| Column | When to weigh | Example target |
|---|---|---|
| **Soaked** | after draining | +30 % |
| **Steamed** | after steaming | +40 % |
| **Dekoji** | koji, taken out | +20 % |
| **Dried** | koji, after cooling and drying | +18 % |
| **Added** | – | how much of the lot went into the moromi |

- All gains refer to the **dry** rice.
- The targets are under *Targets* above the table; they come from the template. More than 5 points off is marked yellow.
- Sushi rice, sake rice and different polishing ratios take up water at different speeds. Use the targets of your own good batches.

## Timers

**▶** in an empty *Soak* or *Steam* cell starts a countdown with the planned time, or a stopwatch. It runs on the dashboard, also when
the browser is closed. Stopping it writes the time into the lot. For a message on the phone:
[Notifications](15-connections.md#messages-on-the-phone).

## From the lot into the moromi

In the addition (*Stages → Log*), choose the lot under **From lot** and enter the weight of the **steamed** rice or the finished koji.
The dashboard computes the dry rice from the lot's own weight gain, so plan and reality compare the same thing.

One lot can go into several additions; *Added* shows how much of it has gone in so far.

## Koji runs

*Needs the [koji fermenter](../fermenter.md) or a [sensor from Home Assistant](15-connections.md#sensors-from-home-assistant).*

![Koji run: duration, temperatures, humidity, heating and the course over the hours](img/rice_koji.png)

The fermenter logs its values while a temperature profile runs. A koji lot is linked to that stretch of the log:

1. Save the koji lot. Under *Koji runs* the matching run is suggested.
2. **Link.** *Start / end of the run* corrects it, for example without the preheating.
3. A run that is still going grows with the log.

| Value | Meaning |
|---|---|
| **Core max, after … h** | highest temperature of the rice and when it was reached |
| **Core mean, chamber** | mean temperature of rice and air |
| **Humidity** | mean humidity of the air |
| **Heater on** | the more the koji heats itself, the less the heater runs |
| **Dekoji gain** | weight of the finished koji compared with the dry rice |

A pause of more than two hours in the log starts a new run. Controlling the fermenter, temperature profiles and hardware:
[Koji fermenter](../fermenter.md).

## The short version

Dry input, soaking time and the weight after steaming already help when you compare batches. Everything else can stay empty.
