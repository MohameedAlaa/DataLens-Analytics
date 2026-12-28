import json
import hashlib

# Load baseline hashes
with open("scratch/nb05_code_hashes_baseline.json", "r", encoding="utf-8") as f:
    baseline_hashes = json.load(f)

# Load Notebook 05
nb_path = "notebooks/ml/DL-GAP-07/05_Explainability_and_Feature_Importance.ipynb"
with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

assert len(nb["cells"]) == 20, f"Expected 20 cells, got {len(nb['cells'])}"

# Verify code cells before edit
for idx, cell in enumerate(nb["cells"]):
    if cell["cell_type"] == "code":
        s_idx = str(idx)
        src = "".join(cell["source"])
        out = json.dumps(cell.get("outputs", []), sort_keys=True)
        h_src = hashlib.sha256(src.encode("utf-8")).hexdigest()
        h_out = hashlib.sha256(out.encode("utf-8")).hexdigest()
        assert baseline_hashes[s_idx]["source_hash"] == h_src, f"Source hash mismatch in cell {idx}"
        assert baseline_hashes[s_idx]["outputs_hash"] == h_out, f"Outputs hash mismatch in cell {idx}"

print("Pre-edit verification passed: all 8 code cells match baseline hashes.")

# 1. Update Cell 1
cell_1_text = """## 1. Environment Verification and Training Development Window Reconstruction

We verify runtime dependencies and reconstruct the chronological training development window strictly from local repository data (`data/raw/Bike-Sharing-Dataset.zip`).

### Chronological Sequence and Data Integrity:
The hourly bike-sharing dataset spans 17,379 observed hours across 2011 and 2012. 165 expected hourly timestamps are absent from the observed sequence. The UCI dataset documentation does not establish the reason for these gaps. Within the 13,903-row training development window (`2011-01-01 00:00` to `2012-08-07 11:00`), 125 of these gaps occur, leaving 13,903 valid chronological observations for rolling-origin evaluation without interpolation.
"""
nb["cells"][1]["source"] = [line + "\n" for line in cell_1_text.strip().split("\n")]
# Clean last line trailing newline formatting typical of jupyter
nb["cells"][1]["source"][-1] = nb["cells"][1]["source"][-1].rstrip("\n")

# 2. Update Cell 12
cell_12_text = """## 5. Partial Dependence Analysis (PDP) & Individual Conditional Expectation (ICE)

### 5.1 What Does a Partial Dependence Plot Represent?
While permutation importance tells us *how much* the model relies on a feature, Partial Dependence Plots (Friedman, 2001) show **how the predicted outcome changes as a function of the feature's values**, marginalizing over all other input variables:
$$\hat{f}_{S}(x_S) = \\frac{1}{n} \sum_{i=1}^n \hat{f}(x_S, x_{C}^{(i)})$$
where $x_S$ is the target feature of interest, and $x_C^{(i)}$ are the actual values of all other complement features for observation $i$ in the dataset.

### 5.2 Critical PDP Assumptions & Limitations:
1. **Assumption of Independence:** Marginal integration assumes $x_S$ can vary independently of $x_C$. When features are strongly correlated, PDP can evaluate the model at synthetic points that never occur in reality (e.g. $40^\circ\\text{C}$ temperature with ice pellets). We must interpret PDP curves with caution in sparse regions.
2. **Averaging Hides Heterogeneity:** The PDP curve is an average across all $N$ background observations. If a feature has opposite effects in different subgroups, the average PDP curve can look flat. Individual Conditional Expectation (ICE) plots resolve this by displaying individual sample curves.
3. **Point Estimates vs. Formal Confidence Intervals:** Standard Scikit-learn `PartialDependenceDisplay` computes empirical point estimates by evaluating predictions across background observations; it does not calculate formal statistical confidence intervals, standard errors, or prediction intervals. Category 4 has extremely limited empirical support. Predictions and PDP interpretations for this category are uncertain and potentially unreliable. No formal confidence intervals were calculated in this notebook.
"""
nb["cells"][12]["source"] = [line + "\n" for line in cell_12_text.strip().split("\n")]
nb["cells"][12]["source"][-1] = nb["cells"][12]["source"][-1].rstrip("\n")

# 3. Update Cell 15
cell_15_text = """### Key Findings from Partial Dependence & ICE Analysis:

1. **Hourly Response Curve & Cyclical Continuity:**
   - The PDP curve for `hr` captures the classic bimodal commuter curve: sharp peaks at 08:00 AM ($\sim 280$ rentals) and 17:00-18:00 PM ($\sim 390$ rentals), flanked by an off-peak night trough ($\sim 30$ rentals between 01:00 and 04:00 AM).
   - Notice the smooth continuous transition from 23:00 back to 00:00, proving that our custom `CyclicalTransformer` successfully eliminated the artificial numerical discontinuity of raw modular integers.
2. **ICE Reveals Severe Subgroup Divergence:**
   - Looking at the combined PDP alone masks a critical operational split. The ICE curves reveal that **Working Days** and **Weekends** have completely different functional profiles:
     - **Working Days (Panel 1):** Dual commute spikes with massive peaks at 08:00 and 17:00, with a midday lull.
     - **Non-Working Days (Panel 2):** Zero morning rush hour; instead, demand forms a smooth bell curve peaking between 12:00 and 16:00 PM.
3. **Thermal Response (`temp`):**
   - Strongly non-linear: demand increases monotonically from normalized $0.1$ ($4^\circ\\text{C}$) to $0.7$ ($29^\circ\\text{C}$), gaining over $+180$ rentals on average. Above $0.7$, the curve plateaus, showing that excessive heat does not continue to boost ridership.
4. **Humidity & Weather Severity (`hum`, `weathersit`):**
   - Humidity exhibits an inverted slope: dry to moderate humidity ($<0.4$) sustains peak ridership, whereas high humidity ($>0.7$) suppresses demand by $\sim 80$ rentals.
   - Weather severity drops precipitously from Category 1 (Clear) to Category 3 (Rain/Snow), showing the physical barrier of precipitation.
   - **Empirical Support and Sample Distribution for Weather Category 4 (`weathersit=4`):**
     - Across the entire 13,903-row training development window, Category 4 occurs in exactly $N=3$ observations:
       - **Row 585 (`2011-01-26 16:00` | cnt: 36):** Located in the initial training baseline (rows 0–3,477); it is strictly used for fitting Fold 1 and is never evaluated in any out-of-fold validation set.
       - **Row 8,854 (`2012-01-09 18:00` | cnt: 164):** Evaluated in Fold 2 validation (`2011-10-22 08:00` to `2012-03-15 14:00`).
       - **Row 9,123 (`2012-01-21 01:00` | cnt: 23):** Evaluated in Fold 2 validation (`2011-10-22 08:00` to `2012-03-15 14:00`).
     - Consequently, Out-of-Fold (OOF) validation metrics evaluate exactly $N=2$ Category 4 records (both occurring in Fold 2), while any full training development window analysis reflects $N=3$.
     - Category 4 has extremely limited empirical support. Predictions and PDP interpretations for this category are uncertain and potentially unreliable. No formal confidence intervals were calculated in this notebook.
"""
nb["cells"][15]["source"] = [line + "\n" for line in cell_15_text.strip().split("\n")]
nb["cells"][15]["source"][-1] = nb["cells"][15]["source"][-1].rstrip("\n")

# 4. Update Cell 19
cell_19_text = """## 8. Structured Explainability Conclusions & What-If Transition

### 8.1 Key Analytical Conclusions:
1. **Most Influential Individual Predictors:**
   - **`hr` (MAE Increase: $+98.52$ rentals):** Dominates all other features by a factor of 4. Ridership is governed by the 24-hour diurnal rhythm.
   - **`workingday` (MAE Increase: $+23.68$ rentals):** Distinguishes bimodal commuter days from unimodal leisure weekends.
   - **`hum` ($+4.92$ rentals) & `temp` ($+4.71$ rentals):** Provide decisive weather modulation, especially in summer periods.
2. **Grouped Importance Hierarchy Across Verified Folds:**
   - **Calendar Block:** $+99.98$ rentals MAE increase.
   - **Weather Block:** $+11.69$ rentals MAE increase.
   - Shuffling the weather block jointly causes a super-additive degradation ($+11.7$ to $+19.4$ rentals) compared to single-weather permutations ($+1.6$ to $+4.9$ rentals), confirming joint meteorological context.
   - **Fold Temporal Dynamics:**
     - Fold 1 (`2011-05-29 20:00` to `2011-10-22 07:00` | Late Spring - Mid Autumn 2011): Weather penalty $+4.68$, Calendar $+106.34$.
     - Fold 2 (`2011-10-22 08:00` to `2012-03-15 14:00` | Late Autumn - Late Winter 2011/12): Weather penalty $+10.99$, Calendar $+51.10$.
     - Fold 3 (`2012-03-15 15:00` to `2012-08-07 11:00` | Early Spring - Mid Summer 2012): Weather penalty $+19.41$, Calendar $+142.58$.
3. **Partial Dependence Profiles:**
   - `hr` smoothly represents the midnight wrap-around thanks to cyclical encoding.
   - `temp` exhibits non-linear diminishing returns above $25^\circ\\text{C}$ (normalized $0.7$).
   - `hum` and `weathersit` show negative monotonic relationships with ridership, though Category 4 interpretation is constrained by severe data sparsity ($N=3$ in the full training window: row 585 in the initial training baseline, and rows 8,854 and 9,123 in Fold 2 validation).
   - ICE plots confirm severe subgroup divergence: working days follow a dual-commute profile, whereas weekends follow a midday leisure profile.
4. **Connection to Rush-Hour Underprediction:**
   - Rush-hour underprediction ($-81.9$ rentals at 17:00) is caused by tree leaf-averaging over wide demand distributions during peak commuter hours, not a failure of feature importance.
5. **Causality and Intervention Boundaries:**
   - None of these findings establish real-world causal relationships. Moving a slider in a What-If simulator represents a model-conditional query, not an intervention guarantee.

### 8.2 Direct Preparation for What-If Simulation Engine (DL-GAP-07 Phase 08):
- **Slider Bounds:** Temperature sliders must be bounded between $0$ and $40^\circ\\text{C}$; humidity between $0\%$ and $100\%$.
- **Warning Banners:** Sliders set to extreme weather (Category 4) must display uncertainty warnings due to extreme sample sparsity ($N=3$ total training observations, with only $N=2$ evaluated out-of-fold). Category 4 has extremely limited empirical support. Predictions and PDP interpretations for this category are uncertain and potentially unreliable. No formal confidence intervals were calculated in this notebook.
- **Rush Hour Disclaimer:** Rush hour predictions should display median-flow disclaimers to reflect known commute surge compression (underprediction during extreme peak demand).

**End of Session 5.**
"""
nb["cells"][19]["source"] = [line + "\n" for line in cell_19_text.strip().split("\n")]
nb["cells"][19]["source"][-1] = nb["cells"][19]["source"][-1].rstrip("\n")

# Save updated notebook
with open(nb_path, "w", encoding="utf-8") as f:
    json.dump(nb, f, indent=1, ensure_ascii=False)

print("Saved updated notebook.")

# Post-edit verification
with open(nb_path, "r", encoding="utf-8") as f:
    nb_post = json.load(f)

assert len(nb_post["cells"]) == 20, f"Expected 20 cells, got {len(nb_post['cells'])}"

# Re-verify code cells byte-for-byte
for idx, cell in enumerate(nb_post["cells"]):
    if cell["cell_type"] == "code":
        s_idx = str(idx)
        src = "".join(cell["source"])
        out = json.dumps(cell.get("outputs", []), sort_keys=True)
        h_src = hashlib.sha256(src.encode("utf-8")).hexdigest()
        h_out = hashlib.sha256(out.encode("utf-8")).hexdigest()
        assert baseline_hashes[s_idx]["source_hash"] == h_src, f"Post-edit source hash mismatch in cell {idx}"
        assert baseline_hashes[s_idx]["outputs_hash"] == h_out, f"Post-edit outputs hash mismatch in cell {idx}"

print("Post-edit verification passed: all 8 code cells remain 100% byte-for-byte identical.")

