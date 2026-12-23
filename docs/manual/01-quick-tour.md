# 1 · Quick tour

[Manual](README.md) · next: [Your first batch](02-first-batch.md)

## Home

<picture>
  <source media="(prefers-color-scheme: light)" srcset="../img/home_light.png">
  <img alt="Home page with two running batches, the next tasks and the devices" src="../img/home_dark.png">
</picture>

What matters today, from top to bottom:

| Part | Content |
|---|---|
| **Notices** (yellow) | overdue tasks, warnings of the fermentation, best-before dates, devices out of contact |
| **Running batches** | last Baumé, ABV, SMV and temperature, progress to the target, next task |
| **Coming up** | tasks of the next three days over all batches, running timers; **Log** opens the right form |
| **Devices** | fermenter and trackers with their latest values |
| **Latest tastings, sake cellar** | as soon as there are some |

**+ Log measurement** at the top is the shortest way to a new measurement.

## Menu

| Group | Page | For |
|---|---|---|
| **Devices** | Fermenter | koji fermenter: charts, temperature profiles, setpoints |
| | Tracker | temperature sensors, e.g. in the moromi tank |
| **Brewing** | Batches | everything about a batch: plan, entries, course, result |
| | Templates | recipes that batches are made from |
| | References | courses that batches are compared with |
| | Analysis | several batches side by side |
| | Water | brewing water: blend waters, add salts |
| | Instruments | offsets, flasks, bowls, way of measuring |
| | Inventory | rice, yeast, chemicals, bottles … with lots and prices |
| | Calculators | analysis of a single sample, blending |
| | Pasteurisation | pasteurisation units of a run |
| | Titration | acidity and amino acidity |
| **Sensory** | Sakes & tastings | tastings of your own and of other sakes |
| | System | settings, accounts, backup, connections |

A group folds with a click on its name.

## A batch

![Top of a batch: name, status, Log measurement, the menu with more actions and the tabs](img/tour_batch.png)

- **Name:** click on it, change it, **Save**.
- **Status:** *Planned* → *Running* → *Finished*. The flask fills with the progress.
- **⋯** has the rarer actions: batch settings, history, finish, save as template or reference, exports, delete.

| Tab | Content |
|---|---|
| **Rice & Koji** | rice lots with weights, koji runs of the fermenter |
| **Stages** | additions, schedule, everything after pressing; before the start also the recipe |
| **Moromi** | measurements, course, forecast, analysis |
| **Product analysis** | yield, analyses of the finished sake, tastings |
| **Costs** | costs per batch and litre, consumables; before the start also a check of the stock |

## How the pages work

- **Cards** fold with a click on their title. The browser remembers it.
- **?** beside a title: explanation of the card.
- **Tables:** a click on a row opens the entry to change or delete it. **Columns** above the measurements picks what is shown.
- **Saving:** entries (measurement, addition, tasting …) are stored with the button of their form. A changed recipe or name needs
  **Save** at the top; until then *unsaved changes* is shown there, and leaving the page asks first.
- **Charts:** move over them for the values. The boxes below switch lines on and off.
- **+ Timer** at the bottom right of a batch: countdown or stopwatch, e.g. for soaking and steaming. It keeps running when the
  page is closed.
- **◐** at the bottom of the menu: dark, light or as the system, for this browser only.

## On the phone

<img alt="Home page on a phone with the bar at the bottom" src="img/tour_phone.png" width="280">

The bar at the bottom has *Home*, *Batches*, *Fermenter* and *More* (all other pages). The **+** in the middle logs a
measurement. The phone needs a dashboard on a [server or local web server](../../README.md#installation) in the same network.

## Settings

*System → Settings*

![Settings card with the parts of the dashboard, mode, colours and amounts](img/tour_settings.png)

| Setting | Meaning |
|---|---|
| **Parts of the dashboard** | hide what you do not use: devices, brewing or sensory. Nothing is deleted. |
| **Mode** | *Pro: traceability* follows every lot from the supplier to the buyer. Not needed at home. |
| **Colours** | default for all browsers |
| **Amounts** | g and ml, or kg and L. *By the batch* changes to kg and L from 10 kg of rice on. |

Also on this page: [accounts, change log, backup](14-people-and-backup.md), [notifications and integrations](15-connections.md).
