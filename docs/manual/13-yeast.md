# 13 · Yeast

[Manual](README.md) · [How the values are computed](12-how-values-are-computed.md) ·
next: [Questions and troubleshooting](16-troubleshooting.md)

[How much](#how-much-yeast) · [Dry yeast](#dry-yeast) · [Liquid yeast](#liquid-yeast) · [Values](#values-from-makers-and-literature) ·
[In the dashboard](#in-the-dashboard)

## How much yeast

```
Amount = pitch rate × rice / cells per g (or per ml)
```

| Word | Meaning | Example |
|---|---|---|
| **Pitch rate** | cells per kg of the total rice | 3 × 10⁹ |
| **Cells per g, per ml** | living cells in the yeast you have | 1 × 10¹⁰ per g |

3.5 kg × 3 × 10⁹ / 1 × 10¹⁰ = **1.05 g** of dry yeast.

Large numbers are typed as `3e9`: a 3 with 9 zeros.

**Is the exact amount important?** Less than one would think, because the yeast multiplies. A Japanese institute brewed small batches without a
Moto, with 25 to 400 g of dry yeast per tonne of rice
([Asano and others, 1998](https://www.hro.or.jp/upload/29270/0314.pdf), in Japanese):

- The alcohol was the same in all of them from about day 15 on.
- With 25 g it started slowly, the rice stayed lumpy for long, and the sake had clearly more succinic acid.
- From 50 g on the sakes were alike.
- The advice nevertheless is **300 g per tonne or more**, that is 0.3 g per kg: outside the laboratory the risk of spoilage is larger, and the
  batch should be ready on time.

So: **too little is a risk, a little more does no harm.**

## Dry yeast

Rehydrate it in **warm** water. The same work compared temperatures for the dry yeast Kyokai 901:

| Water | Living cells after 30 minutes |
|---|---|
| 0 °C | none |
| 20 °C | about a third |
| 30 °C | about 60 % |
| **40 °C** | **about 77 %** |
| 50 °C | about 45 % |

1. Water at 40 °C, about 100 ml per gram of yeast, boiled before.
2. Add the yeast all at once and stir well.
3. Then without delay into the mash of koji and water, which had about 30 °C in the study. If the maker says otherwise, follow the maker.

**Weight or cells?** Go by weight if the maker gives one. The number on the pack is often only a guaranteed minimum: the yeast of the study held
8 × 10¹⁰ living cells per g, eight times the usual 1 × 10¹⁰. The same 300 g per tonne are then 2.4 × 10¹⁰ cells per kg instead of 3 × 10⁹.

## Liquid yeast

A pack made for 20 L of beer holds far more than a small batch of sake needs by this calculation. For 3.5 kg of rice 1 × 10¹⁰ cells are the
standard; a pack has 1 × 10¹¹ or more.

- **Take the whole pack** for a small batch. The cells get fewer with every month in the fridge.
- **Large batches:** grow a starter, or a Moto that has enough time.
- **Counted yourself?** *Cells per mL (count)* in the lot. With a counting chamber and methylene blue, dead cells turn blue.

## Values from makers and literature

| Yeast | Form | Living cells | Recommended |
|---|---|---|---|
| **Standard of the dashboard** ([BrewSake.org](https://docs.google.com/spreadsheets/d/1UN-eFb7mVM2kmH1nPJRbER_nmHP8b4YlKnTpvrLEiTo/view)) | dry | 1 × 10¹⁰ per g | 300 g per t = 3 × 10⁹ per kg |
| Article of the 1970s, quoted there | dry | 1.5–2 × 10¹⁰ per g | 500 g per t, at most 750 |
| Kyokai 901, Hokkaido ([1998](https://www.hro.or.jp/upload/29270/0314.pdf)) | dry | 8.1 × 10¹⁰ per g | 300 g per t or more |
| Kyokai 701, Hokkaido (same) | dry | 8.8 × 10¹⁰ per g | |
| Wyeast sake yeast for breweries ([data sheet](https://wyeastlab.com/wp-content/uploads/2025/10/2026-Wyeast-Laboratories-TDS-Professional-Sake.pdf)) | liquid | 1.2 × 10⁹ per ml | starter with 350 000 cells per ml; use within 14 days |
| [Wyeast 4134](https://wyeastlab.com/product/sake), pack for home brewers | liquid | 1 × 10¹¹ per pack (as shops say) | one pack into the [seed mash](https://wyeastlab.com/activator-instructions-for-sake-spirits) or a starter |
| White Labs [WLP705](https://www.whitelabs.com/yeast-bank/wlp705-sake-7-yeast), WLP709, pouch of 70 ml | liquid | about 1.5 × 10¹¹ per pouch, 2 × 10⁹ per ml ¹ | |

¹ Computed from the maker's [general figures](https://www.whitelabs.com/faq): one pouch for 20 L with 7.5 million cells per ml. There is no
value for the sake yeasts themselves.

**The numbers of the yeasts:** Kyokai No. 7 and No. 9 are the best-known yeasts of the Brewing Society of Japan. An **01** at the end, as in
701 and 901, means the same yeast without high foam: the tank can be filled further.

State of the values: December 2026. Makers change them; what is on your pack counts.

## In the dashboard

![Yeast in the inventory: form, cells and pitch rate](img/yeast_item.png)

*Inventory → + Item*, category *Cultures*, type *Yeast*:

| Field | Enter |
|---|---|
| **Form** | dry is weighed in g, liquid is measured in ml |
| **cfu/g** or **Cells per mL** | from the pack or the table above |
| **Pitch rate** | cells per kg of rice; empty = 3 × 10⁹ |
| **cfu/g (certificate), Cells per mL (count)** | in the lot, if this lot differs |

In the recipe, choose it under *Additions → From the inventory*. Pitch rate and cells are taken over, the amount follows the rice.

**From g per tonne to the pitch rate:** g per t / 1000 × cells per g. 300 / 1000 × 8.1 × 10¹⁰ = `2.4e10`.

The example recipe uses `1.2e10`, four times the standard: 4.2 g for 3.5 kg.
