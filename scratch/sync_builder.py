import json

# Read updated notebook cells
with open("notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb", "r", encoding="utf-8") as f:
    nb = json.load(f)

# Read builder script
with open("scratch/build_notebook_05.py", "r", encoding="utf-8") as f:
    builder_code = f.read()

# Replace Cell 1 in builder
c1_src = json.dumps(nb["cells"][1]["source"], indent=8)
c12_src = json.dumps(nb["cells"][12]["source"], indent=8)
c15_src = json.dumps(nb["cells"][15]["source"], indent=8)
c19_src = json.dumps(nb["cells"][19]["source"], indent=8)

# Check exact target blocks in builder
old_c1 = '''    "source": [
        "## 1. Environment Verification and Training Development Window Reconstruction\\n",
        "\\n",
        "We verify runtime dependencies and reconstruct the chronological training development window strictly from local repository data (`data/raw/Bike-Sharing-Dataset.zip`)."
    ]'''

new_c1 = f'    "source": {c1_src}'

assert old_c1 in builder_code, "old_c1 not found in builder_code"
builder_code = builder_code.replace(old_c1, new_c1, 1)

# Now check old Cell 12
old_c12 = '''    "source": [
        "## 5. Partial Dependence Analysis (PDP) & Individual Conditional Expectation (ICE)\\n",
        "\\n",
        "### 5.1 What Does a Partial Dependence Plot Represent?\\n",
        "While permutation importance tells us *how much* the model relies on a feature, Partial Dependence Plots (Friedman, 2001) show **how the predicted outcome changes as a function of the feature's values**, marginalizing over all other input variables:\\n",
        "$$\\\\hat{f}_{S}(x_S) = \\\\frac{1}{n} \\\\sum_{i=1}^n \\\\hat{f}(x_S, x_{C}^{(i)})$$\\n",
        "where $x_S$ is the target feature of interest, and $x_C^{(i)}$ are the actual values of all other complement features for observation $i$ in the dataset.\\n",
        "\\n",
        "### 5.2 Critical PDP Assumptions & Limitations:\\n",
        "1. **Assumption of Independence:** Marginal integration assumes $x_S$ can vary independently of $x_C$. When features are strongly correlated, PDP can evaluate the model at synthetic points that never occur in reality (e.g. $40^\\\\circ\\\\text{C}$ temperature with ice pellets). We must interpret PDP curves with caution in sparse regions.\\n",
        "2. **Averaging Hides Heterogeneity:** The PDP curve is an average across all $N$ background observations. If a feature has opposite effects in different subgroups, the average PDP curve can look flat. Individual Conditional Expectation (ICE) plots resolve this by displaying individual sample curves."
    ]'''

new_c12 = f'    "source": {c12_src}'
assert old_c12 in builder_code, "old_c12 not found in builder_code"
builder_code = builder_code.replace(old_c12, new_c12, 1)

# Now check old Cell 15
old_c15 = '''    "source": [
        "### Key Findings from Partial Dependence & ICE Analysis:\\n",
        "\\n",
        "1. **Hourly Response Curve & Cyclical Continuity:**\\n",
        "   - The PDP curve for `hr` captures the classic bimodal commuter curve: sharp peaks at 08:00 AM ($\\\\sim 280$ rentals) and 17:00-18:00 PM ($\\\\sim 390$ rentals), flanked by an off-peak night trough ($\\\\sim 30$ rentals between 01:00 and 04:00 AM).\\n",
        "   - Notice the smooth continuous transition from 23:00 back to 00:00, proving that our custom `CyclicalTransformer` successfully eliminated the artificial numerical discontinuity of raw modular integers.\\n",
        "2. **ICE Reveals Severe Subgroup Divergence:**\\n",
        "   - Looking at the combined PDP alone masks a critical operational split. The ICE curves reveal that **Working Days** and **Weekends** have completely different functional profiles:\\n",
        "     - **Working Days (Panel 1):** Dual commute spikes with massive peaks at 08:00 and 17:00, with a midday lull.\\n",
        "     - **Non-Working Days (Panel 2):** Zero morning rush hour; instead, demand forms a smooth bell curve peaking between 12:00 and 16:00 PM.\\n",
        "3. **Thermal Response (`temp`):**\\n",
        "   - Strongly non-linear: demand increases monotonically from normalized $0.1$ ($4^\\\\circ\\\\text{C}$) to $0.7$ ($29^\\\\circ\\\\text{C}$), gaining over $+180$ rentals on average. Above $0.7$, the curve plateaus, showing that excessive heat does not continue to boost ridership.\\n",
        "4. **Humidity & Weather Severity (`hum`, `weathersit`):**\\n",
        "   - Humidity exhibits an inverted slope: dry to moderate humidity ($<0.4$) sustains peak ridership, whereas high humidity ($>0.7$) suppresses demand by $\\\\sim 80$ rentals.\\n",
        "   - Weather severity drops precipitously from Category 1 (Clear) to Category 3 (Rain/Snow), showing the physical barrier of precipitation."
    ]'''

new_c15 = f'    "source": {c15_src}'
assert old_c15 in builder_code, "old_c15 not found in builder_code"
builder_code = builder_code.replace(old_c15, new_c15, 1)

# Now check old Cell 19
old_c19 = '''- **Warning Banners:** Sliders set to extreme weather (Category 4) must display uncertainty warnings due to sample sparsity ($N=2$).\\n",
        "- **Rush Hour Disclaimer:** Rush hour predictions should display expected confidence intervals or median disclaimers to reflect known commute surge compression.\\n",'''

# Look for the section in cell 19
assert old_c19 in builder_code, "old_c19 not found in builder_code"
# Let's replace the whole cell 19 source
# Find where cell 19 starts
c19_start = builder_code.find('## 8. Structured Explainability Conclusions')
c19_block_start = builder_code.rfind('"source": [', 0, c19_start)
c19_block_end = builder_code.find('    ]\n})', c19_start) + 5

old_c19_full = builder_code[c19_block_start:c19_block_end]
new_c19_full = f'"source": {c19_src}'
builder_code = builder_code[:c19_block_start] + new_c19_full + builder_code[c19_block_end:]

with open("scratch/build_notebook_05.py", "w", encoding="utf-8") as f:
    f.write(builder_code)

print("Synchronized scratch/build_notebook_05.py successfully.")

