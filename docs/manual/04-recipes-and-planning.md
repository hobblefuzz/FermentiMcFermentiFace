# 4 · Recipes and planning

[Manual](README.md) · [Your first batch](02-first-batch.md) · next: [Rice and koji](05-rice-and-koji.md)

[Template and batch](#template-and-batch) · [Size and ratios](#size-and-ratios) · [Stages](#stages) ·
[Additions](#additions) · [Targets and process](#targets-and-process) · [Schedule](#schedule) ·
[Before the start](#before-the-start) · [When the plan slips](#when-the-plan-slips)

## Template and batch

| | Template | Batch |
|---|---|---|
| **Is** | a recipe in percent, with schedule | one brew, made as a copy of a template |
| **Can be changed** | always | until its start; then the plan is frozen |
| **Page** | *Templates* | *Batches → Stages* |

Changing a template never changes batches made from it. The other way round, **⋯ → Save as template …** in a batch makes a template
of its plan.

A new template (*Templates → Start from*):

- **Empty:** no stages, additions or tasks.
- **Example: Sake – Sokujo:** the recipe of [chapter 2](02-first-batch.md).
- **Example: Makgeolli – single stage:** everything goes in at once; shows how other brews are planned.

*Duplicate …* in the ⋯ menu copies a template. *Export: JSON* and *Import …* move it to another dashboard.

## Size and ratios

- **From the vessel:** the dry rice is a share of the volume. 33 % means 1 kg of rice per 3 L; the rest is room for water and foam.
- **Fixed rice amount:** the dry rice itself.
- **Koji rice** and **water** are percentages of all rice. 130 % water = 1.3 L per kg of rice.

## Stages

A stage is a point in the process with a planned **day**, counted from the start (Moto = day 0).

- **Rice, koji, water [%]:** the stage's share of the total. Each column has to add up to 100 %, otherwise the sum turns red.
- **Koji-buai** and **Kumimizu** follow from this: koji and water of this stage alone, in % of its rice.
- **Steps** such as pressing or bottling have 0 in all three columns.
- **Day 1:** the stage from which moromi days are counted, for sake the last addition.

Names are free. If you rename a stage, tasks and additions follow.

## Additions

Acids, salts, nutrients, yeast: everything besides rice, koji and water.

![Additions with target, unit, reference and the computed amount](img/plan_additions.png)

**Target**, **Unit** and **Per** together are the dose:

| Per | For | Example |
|---|---|---|
| **per L total water** | acid, salts, nutrients | 0.484 g lactic acid per L |
| **per L water at stage, per kg rice at stage** | doses that belong to one stage | salt only for the Moto |
| **per kg total rice** | enzymes, nuruk | 100 g per kg |
| **cells per kg total rice** | [yeast](13-yeast.md) | 1.2e10 cells per kg, 1e10 cells per g of dry yeast |
| **fixed amount** | anything | 1 sachet |

- **Stage** shows where the schedule adds it. *Moto + 2 d* = two days after the Moto.
- **Grain:** tick it for dry grain such as nuruk. It then counts as rice in yield and dissolution.
- **From the inventory:** links the item. Its lots are then offered when you log, and its price goes into the costs. A yeast brings its
  pitch rate and cell count along.
- **Koji-kin** and **Rice from the inventory** below do the same for spores and rice.

*Brewing water* in the next card holds a blend of waters, made with the [water calculator](09-water.md).

## Targets and process

![Targets, pressing, bound water and rice handling](img/plan_targets.png)

| Field | Meaning |
|---|---|
| **Target SMV, target ABV** | the sake you want. The target Baumé follows from the SMV: +5 = −0.5 °Bé. |
| **Reference course** | course to compare the batches with, see [chapter 6](06-following-the-moromi.md#reference-courses) |
| **Expected yield** | genshu in % of water + koji × 1.2 + kakemai × 1.4. Correct it after your first batches. |
| **Bottling ABV** | strength after dilution |
| **Bound water** | water the steamed rice holds, in % of the dry rice; used for the dissolution |
| **Rice** | guide values for soaking, steaming and weight gain, see [chapter 5](05-rice-and-koji.md#weights-and-targets) |

![Process: end of the fermentation, warnings and molality](img/plan_process.png)

| Field | Meaning |
|---|---|
| **Forecast from moromi day** | ignores earlier measurements in the forecast |
| **Ends when** | *Target Baumé reached* for sake with a chosen sweetness, *Fermentation done* for brews that ferment to the end |
| **Pressing follows the forecast** | the pressing and everything after it move with the forecast |
| **ΔBé warnings** | limits for *possible stall* and *very fast* |
| **Molality** | limits for the load on the yeast |

0 switches a warning off. A running batch can have its own limits (*Moromi → Measurements → Settings*).

## Schedule

![Editor of the tasks: stage, days after it, what it logs, amounts, temperature](img/plan_tasks.png)

A task hangs on a stage and moves with it.

| Column | Meaning |
|---|---|
| **At, + Days** | stage, and how many days after it. Negative values are days before it. |
| **Logs** | what doing the task means: an addition, the pressing, the dilution, a step. In the batch it gets a **Log** button instead of a checkbox. |
| **Amounts** | the stage's rice, koji and water, or one of the additions; shown with the task |
| **Temperature** | free text |

- **Take over stages & additions** creates a row for every stage and addition that has none.
- One task logs the pressing. Its stage is the end of the fermentation; without it there is no pressing date.
- Tasks can still be changed after the start: *Stages → Schedule → Edit tasks*.

## Before the start

**+ New batch** in the template, or *Batches → New batch*. In the planned batch you can change everything for this one brew without
touching the template.

*Costs → Inventory check* compares the plan with the stock:

![Inventory check: need, item, stock and what is short](img/plan_stock.png)

- **short** is what has to be bought. *(together)*: two rows take from the same item.
- **not in the inventory:** no linked item and none of the same name.
- **Shopping list** for all planned batches together: tick *Inventory → Fields & categories → Count what planned batches need*. The list is
  on the *Inventory* page.

**Experiments:** note under **⋯ → Batch settings → Experiment** what is different this time and which batches it is compared with.
*Analysis* then finds these batches together.

## When the plan slips

![Schedule of a running batch: logged and shifted stages, a stage is being moved](img/plan_shift.png)

The line at the top shows every stage with its date and where the date comes from:

| Shown | Meaning |
|---|---|
| **plan** | as planned |
| **logged** | done; the date of the entry counts |
| **shifted** | an earlier stage was logged at another time |
| **moved** | moved by hand |
| **forecast** | the pressing follows the forecast |

- **A stage was later or earlier:** just log it. All later stages and their tasks move by the same time.
- **Moving a stage on purpose:** click on it, set the date, **Move**. *Back to the plan* undoes it.
- **Reminders:** *System → [Notifications](15-connections.md#messages-on-the-phone)* sends the day's tasks to the phone. **⋯ → Export: calendar** makes a file for a calendar.
