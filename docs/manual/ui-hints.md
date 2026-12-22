# Hints taken out of the interface

Material for the user manual: explanations that stood under inputs and in empty
cards until 2026-12. They were taken out to keep the pages clean. «…» marks a
value the page filled in.

## Batches

### Batch settings
- Experiment: marks the batch in the lists and the analysis; there "+ compared" picks it with these batches.
- Calibration before the start: after the start you find these with the measurements.

### Rice & Koji
- New rice lot: only the dry input is needed now; add the weights later with a click in the table.
- Lots from the inventory are booked with the dry input (and the koji-kin): the first-expired lot first, the next one
  for what it does not hold. An external lot number is only noted.
- Targets: gains are the weight over the dry input.
- Koji run: normally the whole stretch of the log. If the run really started or ended elsewhere (e.g. after
  preheating), pick a profile step from the log or enter a time.

### Stages & additions
- Water from the inventory: bottled water from its lots, tap water as itself (books nothing).

### Moromi
- Course chart before the first measurement: the chart starts with the first measurement.
- Reference course in the charts: dissolution and molality of the reference are computed from its Baumé and ABV,
  with this batch's rice and water.

### Product analysis
- Pressing form: «last measured ABV». Several pressings add up. (The last measured ABV is now the placeholder of
  the ABV field.)
- Yield: pressing and dilution are logged under Stages → «Pressing» & after (now in the ? of the Yield card).
- After pressing, no step yet: the «pressing», then racking, filtration, pasteurisation, maturation, dilution and
  bottling, each with the volume left. Tasks of the schedule that log a step open their form here (Log).
- Step hints:
  - ori-biki: the clear sake off the sediment (ori)
  - filtration: e.g. charcoal (sumi) or paper
  - hiire: heating against spoilage and enzymes
  - storage: maturing until bottling
  - bottling: into bottles
- Bottling: packaging from the inventory (bottles, closures, labels; booked from the lots).
- Sake analyses, none yet: ABV, SMV, acidity, amino acidity and pH of the pressed, diluted or bottled sake: apart
  from the moromi measurements.
- Tastings, none yet: appearance, nose, palate and a conclusion, as often as you taste the sake.
- Tastings over time: one point per tasting, the highlighted one is shown above; the value on the right is the
  latest. Hover a point for its date and value.

### Costs
- Amounts as logged (from the plan before the start). 📦 booked from a lot · ≈ estimated (not booked yet). The water
  for the dilution only counts for the price per litre at «bottling ABV» %.
- Consumables, none yet: disinfectant, filter paper, gloves …: items of the inventory (category Consumables), booked
  here from their lots.
- Consumables form: amounts in the unit the item is kept in. Not in the list: + Item in 📦 Inventory (category
  Consumables) with a lot.

### Trace (pro mode)
- No product lots yet: a bottling (each bottle size into a product item) or a pressing (kasu) makes them.
- Volume balance before pressing: after the pressing, pressed + dilution water = bottled + in the tank + losses.

## Templates (plan editor)
- Koji-kin: suggested for each koji rice lot by its dry input.
- Kakemai item: its lots are offered first for the rice lots of a batch.
- No water blend planned: the water calculator suggests a blend and its salts and writes them into this plan.
- Forecast from moromi day: moromi day 1 = the stage marked "Day 1"; the forecast uses the measurements from this
  day on.
- Plan of a batch: the batch's own end and warning limits are under Moromi → Measurements → Settings.
- End of the fermentation: Target: Baumé reaches the target SMV. Done: the forecast drop falls below the limit
  (brews without a target sweetness). Follows the forecast: the stage of the end step, its tasks and the stages after
  it move with it (also calendar, MQTT) until logged or moved by hand. (Now in the ? of the group.)
- ΔBé warnings: 0 = off. Hiroshima guide (sake): 0.4–0.6 early, 0.5–0.7 at the peak, 0.2–0.5 at the end. (Now in
  the ? of the group.)
- Molality: 0 = off. Sake yeast stops at about 5.0 mol/kg (Hakutsuru, JP2021136898A); aim to end at 0.9–1.0 × that.
  (Now in the ? of the group.)

## References
- None yet: enter one by hand, or take the measurements of a batch and adjust them.
- SD for every point without its own SD. Within 1 SD a value counts as on course, up to 2 SD yellow, beyond red.

## Instruments
- ABV method: for the first measurement of a batch; each measurement can pick its own.
- Titration: san-do = ml NaOH × (N / 0.1) × (10 / sample ml); standard: 10 ml and 0.1 N, then ml = san-do.

## Analysis
- Course over days: between two measurements a straight line; nothing beyond a batch's first and last measurement.
  Hover the chart for the values of a day.
- Too few batches: at least two started batches are needed (own ones, or imported under Batches → Import).
- Correlation over batches: exploratory: a relation over batches can come from anything that changed along with it —
  it says nothing about cause. (Also in the ? of the card.)
- Correlation over days: exploratory: what goes along over the days can come from anything that changed with the
  time — it says nothing about cause. (Also in the ? of the card.)

## Inventory
- Item: the supplier of each delivery is set on its lot.
- Item: per lot «fields», best-before, lot code, supplier, price.
- Bottled sake: its cost is the batch's costs per bottle at the bottling.
- Delivery out: sold or given away; the buyer's page lists what went to them (for a recall).
- No items yet: + Item, e.g. your rice, koji-kin, yeast, lactic acid, bottles.
- Trace: search a lot (bought or made), an external lot number named in a batch, or a batch.
- No product lots from it yet: bottlings or pressings booked into the inventory.
- Shopping list, "count what planned batches need": on top of the minimum stock, the amounts of all planned batches
  (nothing is reserved).
- Currency: applies to the inventory (default and lot prices) and the waters of the plans.

## Water
- Amount: the water of all stages, without soaking water.
- No waters yet: + Water creates one in the inventory (category Water) with its analysis.

## Pasteurisation
- Phases: a ramp has a start, an end and its rate. A hold has a start and the minutes (end = start). Each phase
  starts where you say, so a drop between two phases (bottle out of the bath) is fine.
- No readings yet: add them one by one, paste a list, or take them from a tracker.
- Readings: start the stopwatch when the core passes «lower bound» °C, then read the thermometer every minute or two,
  more often near the peak.
- Runs without a batch are kept here (Save run …). A batch's run goes into its pasteurisation step: Batches → the
  batch → Stages → after pressing → Pasteurisation → Calculate PU …

## Titration
- No chemicals in the inventory: add NaOH 0.1 mol/L (ml or L), KHP (g, with its purity), ethanol (ml or L, its % as
  pure substance) and, for the formol method, formaldehyde solution (ml) as Chemicals & additives, type lab reagent.
- No titration yet: + Titration, or "Titrate …" in a measurement or a sake analysis of a batch.

## Sakes & tastings
- New sake: a sake not brewed here: bought, given, tasted out. What the label says; everything but the name may stay
  empty.
- Drink by: nama and other fresh sakes keep a few months; the cellar warns when the date comes near.
- No sakes yet: add a sake you bought or were given (+ Sake), or taste one of your batches (the batch → Product
  analysis → + Tasting).

## System
- Backup reminder: off where the whole server is backed up elsewhere (e.g. Proxmox).
- Batch history: all of it, with filters and export, is under System → Change log.
- Amounts: rice, koji, kakemai and water of the plan and the additions, rice weights and tares, dilution water and
  kasu are entered and shown in this unit, also in the schedule and the workbook.
