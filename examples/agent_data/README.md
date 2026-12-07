# Steel Plates Faults

`steel_plates_faults.csv` is the UCI Steel Plates Faults dataset, adapted for the agent capability example
(`examples/agent_quickstart.py`) and its eval.

- **Source:** Buscema, M., Terzi, S., & Tastle, W. (2010). Steel Plates Faults [Dataset]. UCI Machine Learning
  Repository. https://doi.org/10.24432/C5J88N
- **Licence:** Creative Commons Attribution 4.0 International (CC BY 4.0),
  https://creativecommons.org/licenses/by/4.0/
- **What changed:** the archive's tab-separated `Faults.NNA` and its column list `Faults27x7_var` are joined into one
  CSV with a header row; a `plate_id` (1 to 1,941, in the file's order) is added first, and a `fault` column is added
  last, naming the one of the seven fault columns set to 1 on that row. No value is altered. The fault column name
  `K_Scatch` is kept as the dataset spells it.

1,941 steel plates, each with 27 measurements (position, area, perimeters, luminosity, conveyer length, steel type
A300 or A400, plate thickness and derived indices) and one of seven faults: `Pastry`, `Z_Scratch`, `K_Scatch`,
`Stains`, `Dirtiness`, `Bumps`, `Other_Faults`. No values are missing.
