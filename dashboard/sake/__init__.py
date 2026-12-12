"""Sake recipe and analysis calculations.

Pure functions, no Flask and no database: the dashboard feeds them plan values,
logged additions and measurements and renders the results.

Modules
  analysis  measurement formulas (SG, Baumé, ABV, extract, dissolution, ...)
  forecast  end-of-fermentation forecasts with uncertainty
  recipe    recipe amounts, additions, yeast, dilution, yield, costs
  rice      rice batch weights and deviations
  water     brewing water: ion balance, target bands, salt optimizer

The formulas are ported from the brewing spreadsheet "Rezept_Vorlage_v5" and the
"Brauwasser-Rezeptrechner"; tests/test_sake_*.py check them against a real batch.
"""
