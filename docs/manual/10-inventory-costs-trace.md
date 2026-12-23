# 10 · Inventory, costs and trace

[Manual](README.md) · [Water](09-water.md) · next: [Laboratory](11-laboratory.md)

[Items and lots](#items-and-lots) · [Receipt](#goods-come-in) · [Using](#goods-are-used) · [Shopping list](#shopping-list) ·
[Costs](#costs-of-a-batch) · [Trace](#trace-pro-mode)

The inventory knows what is there, what it cost and where it went. **You can start small:** one item per ingredient, one lot each, only with
its price. That is enough for the costs.

## Items and lots

![Inventory with warnings, categories and stock](img/stock_list.png)

| Word | Meaning | Example |
|---|---|---|
| **Item** | what it is | Yamada Nishiki 60 % |
| **Lot** | one delivery of it, or one bottling of your own | R-102, 20 kg, best-before October |
| **Movement** | every change of a lot | receipt, use, sale, count |

![An item: figures, lots and movements](img/stock_item.png)

Each category has fields that the dashboard calculates with:

| Category | Fields used elsewhere |
|---|---|
| **Rice** | polishing ratio |
| **Cultures** | yeast: cells and pitch rate ([chapter 13](13-yeast.md)); koji-kin: dose per kg of koji rice |
| **Chemicals & additives** | link to a salt of the water calculator; *Lab reagent* for the [titration](11-laboratory.md#titration) |
| **Packaging, Products** | bottle size, for the bottling |
| **Water** | analysis, for the [water calculator](09-water.md) |
| **Sake cellar** | bottles to drink, linked to *Sakes & tastings* |

Own fields and own categories: **⋯ → Fields & categories**.

## Goods come in

![Receipt with lot code, best-before, quantity and price](img/stock_receipt.png)

Open the item, **+ Receipt**.

- **Lot code** as on the pack. Without a code the lot still counts, but nobody finds it again in a recall.
- **Price** per kg, L or piece, or simply the **total** of the invoice; the dashboard converts it.
- **Default price** in the item counts for lots without a price, and for estimates before the first lot.

## Goods are used

Nothing is entered twice. A lot is chosen where you log the rice, the addition, the water or the bottling, and the stock goes down.

- The lot that **expires first** is proposed. If it does not hold enough, a second row with the next lot follows.
- Correct or delete the entry in the batch, and the stock follows.
- Bottles of your own sake come in as a lot of their own, with the costs per bottle as price.

Everything else is booked on the lot. Click on it:

| | For |
|---|---|
| **Count** | what is really there; the difference is booked as a correction |
| **Discard** | spoiled, spilled |
| **Deliver** | sold or given away, with the buyer |
| **Block** | not to be used: no longer counts as stock |

In the sake cellar **Drink one** books a bottle, and **Taste now** opens a tasting for it.

**Warnings:** best-before in the next 30 days, expired, below zero, below the minimum. The number of days is set in *Fields & categories*.

## Shopping list

It appears when an item falls below its **Minimum stock**, with amount, supplier and last price. **Copy as text** takes it along.

*Fields & categories → Count what planned batches need* adds what the plans will take. Whether a single batch is covered shows its
[inventory check](04-recipes-and-planning.md#before-the-start).

## Costs of a batch

![Costs with the lots used, per litre of genshu and per litre at bottling strength](img/stock_costs.png)

Tab *Costs* of the batch. Every line says where its price comes from:

| Price from | When |
|---|---|
| **lot …** | booked from a lot, at the price of this lot |
| **≈ estimate** | not booked yet: price of the linked item or the one with the same name. Water: price of the planned blend. |
| **no price** | neither lot nor item is known; the line is missing in the total |

- **Per litre genshu, per litre at … %:** expected until the pressing is logged, then with the real volume.
- **+ Consumables:** filter paper, disinfectant, gas.
- **Not included:** energy, work, rent, tax on alcohol.
- **Currency:** one for everything, *⋯ → Prices & currency*. On a change the prices can be converted.

## Trace (pro mode)

For breweries that sell. Food law in the EU demands to name for every product the suppliers of the ingredients and the buyers, one step back and
one step forward (Regulation (EC) 178/2002, Article 18).

Switch it on: *System → Settings → Mode → Pro: traceability*.

| Where | What |
|---|---|
| **Batch, tab *Trace*** | all inputs with lot and supplier, products with buyers, balance from the pressing to the bottles |
| **Inventory → ⋯ → Trace** | search for a lot code, an item or a batch |
| **Lot → Trace** | who supplied it, which batches used it, who got the sake |
| **⋯ → Export** | movements and stock as CSV for other software |

![Trace of a lot of rice: batches, products and buyers](img/stock_trace.png)

![Trace of a batch: inputs, products and balance](img/stock_batch_trace.png)

- **Every input needs a lot** in the settings: entries without a lot are then refused. For what is not in the inventory, a lot number typed in
  is enough. Tap water needs none.
- **Rest** in the balance: what was pressed but neither bottled nor left in the tank. Losses in filtering and racking belong here.
- **Recall: block all** blocks the lot and every product made from it. **Recall report** is a spreadsheet with everything needed.

**Practise it once a year:** choose a lot of rice and look whether every bottle is found.

The dashboard helps to keep records. Which ones you are obliged to keep, your authority tells you.
