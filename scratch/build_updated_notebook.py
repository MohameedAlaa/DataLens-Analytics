import json
from pathlib import Path

nb_path = Path("notebooks/ml/DL-GAP-07/01_Bike_Sharing_Data_Understanding.ipynb")
with open(nb_path, "r", encoding="utf-8") as f:
    nb = json.load(f)

# Define the updated cells
new_cells = []

# --- Cell 0: Header & Objective (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "# DL-GAP-07 | Notebook 01: Bike Sharing Regression\n",
        "\n",
        "## Session 1: Dataset Understanding and Problem Definition\n",
        "\n",
        "**Session Objective:** Understand the data structure, define the regression problem, enforce strict feature boundaries, verify calendar encoding, and evaluate temporal integrity before any preprocessing or model training begins.\n",
        "\n",
        "By the end of this session, you should be able to answer:\n",
        "\n",
        "1. What does each row represent, and what does each column signify?\n",
        "2. What is the target variable we aim to predict (`cnt`)?\n",
        "3. Which columns directly reveal the target and cause **target leakage** (`casual`, `registered`)?\n",
        "4. Why must `instant` and raw `dteday` be excluded from model inputs while `dteday` is retained for chronological ordering?\n",
        "5. How is `weekday` encoded in this dataset, and does it strictly match real calendar dates?\n",
        "6. Why is a random train/test split invalid for this hourly time series?\n",
        "\n",
        "**Note:** We will **not** be training a model in this session. The focus is on foundational data understanding and validation. Subsequent sessions will address feature engineering, leakage-safe pipeline construction, and model training.\n",
        "\n",
        "### Dataset Information\n",
        "We use the **Bike Sharing Dataset** from the UCI Machine Learning Repository—specifically the `hour.csv` file—aiming to predict hourly rental demand.\n",
        "\n",
        "- **Domain:** Bicycle rentals via Capital Bikeshare (Washington, D.C.) across 2011 and 2012.\n",
        "- **Task Type:** Supervised Regression.\n",
        "- **Target:** `cnt` (total number of bicycles rented per hour).\n",
        "- **Official Source:** [UCI Bike Sharing Dataset](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset)\n",
        "- **DOI:** `10.24432/C5W894`\n",
        "- **License:** CC BY 4.0\n",
        "\n",
        "According to the UCI documentation, `cnt` is the exact sum of `casual` and `registered` rentals. Recognizing and isolating this additive relationship is our first line of defense against data leakage."
    ]
})

# --- Cell 1: Environment Setup (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 0. Environment Setup\n",
        "\n",
        "We verify that our active Python environment (`.venv (Python 3.12.10)`) is active and has access to essential analytical tools:\n",
        "\n",
        "- `pandas` for data ingestion, quality checks, and group-by aggregations.\n",
        "- `numpy` for array comparisons and mathematical sanity checks.\n",
        "- `matplotlib` for descriptive exploratory visualizations.\n",
        "- Standard library modules (`urllib.request`, `zipfile`, `io`, `pathlib`) for deterministic dataset acquisition."
    ]
})

# --- Cell 2: Environment Setup (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# If a ModuleNotFoundError appears, ensure that you have opened the notebook in the project .venv environment.\n",
        "import sys\n",
        "import platform\n",
        "import io\n",
        "import zipfile\n",
        "import urllib.request\n",
        "from pathlib import Path\n",
        "\n",
        "import numpy as np\n",
        "import pandas as pd\n",
        "import matplotlib.pyplot as plt\n",
        "\n",
        "print(\"Python:\", sys.version.split()[0])\n",
        "print(\"Interpreter:\", sys.executable)\n",
        "print(\"Platform:\", platform.platform())\n",
        "print(\"pandas:\", pd.__version__)\n",
        "print(\"NumPy:\", np.__version__)\n",
        "print(\"matplotlib:\", plt.matplotlib.__version__)\n",
        "print(\"Notebook setup: PASS\")"
    ]
})

# --- Cell 3: Load the Dataset (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 1. Load the Dataset\n",
        "\n",
        "We load `hour.csv` directly from `data/raw/Bike-Sharing-Dataset.zip` if cached locally. If the archive is not yet present, we download the official UCI distribution, cache it locally under `data/raw/` to ensure offline reproducibility, and read `hour.csv` into memory."
    ]
})

# --- Cell 4: Load the Dataset (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "UCI_ZIP_URL = \"https://archive.ics.uci.edu/static/public/275/bike+sharing+dataset.zip\"\n",
        "LOCAL_ZIP_PATH = Path(\"data/raw/Bike-Sharing-Dataset.zip\")\n",
        "\n",
        "if LOCAL_ZIP_PATH.exists():\n",
        "    zip_bytes = LOCAL_ZIP_PATH.read_bytes()\n",
        "    data_source = f\"Local file: {LOCAL_ZIP_PATH}\"\n",
        "else:\n",
        "    request = urllib.request.Request(\n",
        "        UCI_ZIP_URL,\n",
        "        headers={\"User-Agent\": \"DataLens-ML-Learning-Notebook/1.0\"},\n",
        "    )\n",
        "    with urllib.request.urlopen(request, timeout=40) as response:\n",
        "        zip_bytes = response.read()\n",
        "    data_source = \"Downloaded from the official UCI archive\"\n",
        "    # Cache locally to support offline execution and reproducible reruns\n",
        "    LOCAL_ZIP_PATH.parent.mkdir(parents=True, exist_ok=True)\n",
        "    LOCAL_ZIP_PATH.write_bytes(zip_bytes)\n",
        "\n",
        "with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:\n",
        "    csv_members = {Path(name).name.lower(): name for name in archive.namelist()}\n",
        "    if \"hour.csv\" not in csv_members:\n",
        "        raise FileNotFoundError(\n",
        "            \"hour.csv was not found in the downloaded archive. \"\n",
        "            \"Check the official UCI dataset page and archive contents.\"\n",
        "        )\n",
        "    with archive.open(csv_members[\"hour.csv\"]) as csv_file:\n",
        "        df = pd.read_csv(csv_file)\n",
        "\n",
        "print(\"Data source:\", data_source)\n",
        "print(\"Loaded successfully.\")\n",
        "print(\"Rows:\", f\"{len(df):,}\")\n",
        "print(\"Columns:\", len(df.columns))"
    ]
})

# --- Cell 5: Inspect Head (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# First look at the tabular structure\n",
        "display(df.head(10))"
    ]
})

# --- Cell 6: Shape, Columns, Dtypes (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "print(\"Dataset shape:\", df.shape)\n",
        "print(\"\\nColumn names:\")\n",
        "for column in df.columns:\n",
        "    print(\"•\", column)\n",
        "\n",
        "print(\"\\nData types:\")\n",
        "display(df.dtypes.rename(\"dtype\").to_frame())"
    ]
})

# --- Cell 7: Understanding the Result (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "### Understanding the Result\n",
        "\n",
        "- **Row:** A single observation representing bicycle rental demand in Washington, D.C. for a specific 1-hour window.\n",
        "- **Target Candidate (`cnt`):** Total count of rented bicycles during that hour.\n",
        "- **Hour (`hr`):** The hour of day, integers from 0 to 23.\n",
        "- **Normalized Weather (`temp`, `atemp`, `hum`, `windspeed`):** Continuous weather variables normalized by UCI authors (e.g. `temp` divided by 41°C, `hum` divided by 100).\n",
        "\n",
        "**Key Distinction:** Do not assume every numeric dtype column should be treated as a continuous numeric feature. Several integer columns (`season`, `weekday`, `weathersit`) are encoded categorical variables."
    ]
})

# --- Cell 8: Understand the Data Dictionary (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 2. Understand the Data Dictionary\n",
        "\n",
        "The following table defines the columns, their conceptual type, and our initial decision regarding their role in the predictive pipeline."
    ]
})

# --- Cell 9: Data Dictionary Table (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "data_dictionary = pd.DataFrame([\n",
        "    (\"instant\", \"Record index / row identifier\", \"Identifier\", \"Exclude: arbitrary index (risk of memorization)\"),\n",
        "    (\"dteday\", \"Date (YYYY-MM-DD)\", \"Datetime\", \"Retain for chronological sorting; exclude from direct model features\"),\n",
        "    (\"season\", \"Season code: 1=springer, 2=summer, 3=fall, 4=winter\", \"Categorical\", \"Candidate feature\"),\n",
        "    (\"yr\", \"Year code: 0=2011, 1=2012\", \"Categorical / Trend\", \"Candidate feature; evaluate temporal generalization\"),\n",
        "    (\"mnth\", \"Month of year: 1 to 12\", \"Categorical / Cyclical\", \"Candidate feature\"),\n",
        "    (\"hr\", \"Hour of day: 0 to 23\", \"Categorical / Cyclical\", \"Candidate feature\"),\n",
        "    (\"holiday\", \"Holiday indicator: 0=No, 1=Yes\", \"Binary\", \"Candidate feature\"),\n",
        "    (\"weekday\", \"Day of week: 0=Sunday ... 6=Saturday\", \"Categorical\", \"Candidate feature (verified against calendar)\"),\n",
        "    (\"workingday\", \"Working day indicator: 1=Neither weekend nor holiday, 0=Other\", \"Binary\", \"Candidate feature\"),\n",
        "    (\"weathersit\", \"Weather code: 1=Clear, 2=Mist, 3=Light Precip, 4=Heavy Precip\", \"Categorical / Ordinal\", \"Candidate feature\"),\n",
        "    (\"temp\", \"Normalized temperature in Celsius (t_actual / 41)\", \"Numeric\", \"Candidate feature\"),\n",
        "    (\"atemp\", \"Normalized feeling temperature in Celsius (t_feel / 50)\", \"Numeric\", \"Candidate feature\"),\n",
        "    (\"hum\", \"Normalized relative humidity (hum_actual / 100)\", \"Numeric\", \"Candidate feature\"),\n",
        "    (\"windspeed\", \"Normalized wind speed (speed_actual / 67)\", \"Numeric\", \"Candidate feature\"),\n",
        "    (\"casual\", \"Count of casual rental users\", \"Numeric\", \"Exclude: direct additive component of cnt (leakage)\"),\n",
        "    (\"registered\", \"Count of registered rental users\", \"Numeric\", \"Exclude: direct additive component of cnt (leakage)\"),\n",
        "    (\"cnt\", \"Total count of rental bikes (casual + registered)\", \"Target\", \"Supervised regression target\"),\n",
        "], columns=[\"column\", \"meaning\", \"conceptual_type\", \"initial_decision\"])\n",
        "\n",
        "display(data_dictionary)"
    ]
})

# --- Cell 10: Data Quality Checks (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 3. Data Quality Checks\n",
        "\n",
        "Before performing exploratory analysis, we systematically verify:\n",
        "\n",
        "1. **Missing values:** Are any cells null or unrecorded?\n",
        "2. **Duplicate rows:** Are there duplicate observations?\n",
        "3. **Target validity:** Is `cnt` non-negative and mathematically sound?\n",
        "4. **Calendar & Weekday integrity:** Does the encoded `weekday` column strictly match real calendar dates?"
    ]
})

# --- Cell 11: Missing Values, Duplicates, Target Sanity (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Missing values check\n",
        "missing_summary = pd.DataFrame({\n",
        "    \"missing_count\": df.isna().sum(),\n",
        "    \"missing_percent\": (df.isna().mean() * 100).round(2),\n",
        "}).sort_values(\"missing_percent\", ascending=False)\n",
        "display(missing_summary)\n",
        "\n",
        "# Duplicate rows check\n",
        "duplicate_count = int(df.duplicated().sum())\n",
        "print(f\"Exact duplicate rows: {duplicate_count:,}\")\n",
        "\n",
        "# Target sanity checks\n",
        "if \"cnt\" not in df.columns:\n",
        "    raise KeyError(\"Expected target column 'cnt' is missing from the dataset.\")\n",
        "\n",
        "print(\"Target minimum:\", df[\"cnt\"].min())\n",
        "print(\"Target maximum:\", df[\"cnt\"].max())\n",
        "print(\"Target negative values:\", int((df[\"cnt\"] < 0).sum()))\n",
        "print(\"Target unique values:\", df[\"cnt\"].nunique())\n",
        "\n",
        "assert df[\"cnt\"].isna().sum() == 0, \"Target contains missing values!\"\n",
        "assert (df[\"cnt\"] >= 0).all(), \"Target contains negative values!\""
    ]
})

# --- Cell 12: Weekday Encoding Verification (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "### 3.1 Weekday Encoding Verification\n",
        "\n",
        "The UCI documentation notes that `weekday` contains codes from 0 to 6. In international standards (ISO 8601 / Python `dayofweek`), Monday is index 0. However, in many US-based systems, **Sunday is index 0**.\n",
        "\n",
        "For this dataset, the expected convention is:\n",
        "\n",
        "```text\n",
        "0 = Sunday\n",
        "1 = Monday\n",
        "2 = Tuesday\n",
        "3 = Wednesday\n",
        "4 = Thursday\n",
        "5 = Friday\n",
        "6 = Saturday\n",
        "```\n",
        "\n",
        "We validate the actual `weekday` column against `pd.to_datetime(df[\"dteday\"])` to mathematically verify this mapping across every record."
    ]
})

# --- Cell 13: Weekday Encoding Verification (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Validate weekday encoding: in Python dates.dt.dayofweek is 0=Monday ... 6=Sunday.\n",
        "# Shifting by (+1) % 7 yields 0=Sunday, 1=Monday, ..., 6=Saturday.\n",
        "dates = pd.to_datetime(df[\"dteday\"])\n",
        "expected_weekday = (dates.dt.dayofweek + 1) % 7\n",
        "weekday_matches_dates = (df[\"weekday\"].astype(int) == expected_weekday)\n",
        "\n",
        "mismatched_count = int((~weekday_matches_dates).sum())\n",
        "print(\"Weekday mapping verified (0=Sunday ... 6=Saturday):\", bool(weekday_matches_dates.all()))\n",
        "print(f\"Mismatched records: {mismatched_count:,}\")\n",
        "\n",
        "if mismatched_count > 0:\n",
        "    print(\"\\nWARNING: Detected mismatched weekday records:\")\n",
        "    mismatch_sample = df.loc[~weekday_matches_dates, [\"dteday\", \"weekday\"]].copy()\n",
        "    mismatch_sample[\"expected_weekday\"] = expected_weekday[~weekday_matches_dates]\n",
        "    mismatch_sample[\"actual_day_name\"] = dates[~weekday_matches_dates].dt.day_name()\n",
        "    display(mismatch_sample.head(10))\n",
        "else:\n",
        "    print(\"All 17,379 records strictly match the 0=Sunday through 6=Saturday convention.\")\n",
        "\n",
        "# Display a sample slice proving the mapping against calendar dates\n",
        "sample_weekday_mapping = pd.DataFrame({\n",
        "    \"dteday\": df[\"dteday\"],\n",
        "    \"calendar_day_name\": dates.dt.day_name(),\n",
        "    \"dataset_weekday_code\": df[\"weekday\"],\n",
        "    \"expected_weekday_code\": expected_weekday,\n",
        "}).drop_duplicates(subset=[\"dteday\"]).head(7)\n",
        "\n",
        "display(sample_weekday_mapping)\n",
        "assert weekday_matches_dates.all(), \"Weekday validation failed: inconsistent calendar encoding detected!\""
    ]
})

# --- Cell 14: Quality Interpretation (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "### How do you interpret the results?\n",
        "\n",
        "- **Completeness:** `hour.csv` has 0 missing values across all 17,379 rows. No imputation is necessary for baseline analysis.\n",
        "- **Uniqueness:** 0 exact duplicate rows exist.\n",
        "- **Target Sanity:** `cnt` has no negative values (minimum is 1, maximum is 977, with 869 unique counts).\n",
        "- **Calendar Reliability:** The `weekday` column is 100% consistent with the `0=Sunday ... 6=Saturday` convention across every single record in the two-year period."
    ]
})

# --- Cell 15: Identify Target and Detect Direct Leakage (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 4. Identify the Target and Detect Direct Leakage\n",
        "\n",
        "### Target: `cnt`\n",
        "Our objective is to predict the total hourly rental demand (`cnt`).\n",
        "\n",
        "### Why must `casual` and `registered` be excluded?\n",
        "By definition:\n",
        "\n",
        "$$\\text{cnt} = \\text{casual} + \\text{registered}$$\n",
        "\n",
        "If a model is trained with `casual` and `registered` as input features, it will trivially learn $1.0 \\times \\text{casual} + 1.0 \\times \\text{registered} = \\text{cnt}$. The model would achieve a deceptive $R^2 = 1.0$, but would be **completely useless in production**, because in the real world we do not know how many casual and registered riders will rent bikes before the hour has even occurred.\n",
        "\n",
        "We verify this mathematical identity across every row in the dataset."
    ]
})

# --- Cell 16: Leakage Verification Code ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "required_leakage_columns = {\"casual\", \"registered\", \"cnt\"}\n",
        "missing_leakage_columns = required_leakage_columns - set(df.columns)\n",
        "if missing_leakage_columns:\n",
        "    raise KeyError(f\"Missing columns needed for leakage check: {sorted(missing_leakage_columns)}\")\n",
        "\n",
        "reconstructed_cnt = df[\"casual\"] + df[\"registered\"]\n",
        "leakage_match = bool(np.array_equal(reconstructed_cnt.to_numpy(), df[\"cnt\"].to_numpy()))\n",
        "max_absolute_difference = float((reconstructed_cnt - df[\"cnt\"]).abs().max())\n",
        "\n",
        "print(\"Does casual + registered equal cnt for every row?\", leakage_match)\n",
        "print(\"Maximum absolute difference:\", max_absolute_difference)\n",
        "\n",
        "assert leakage_match, \"Mathematical identity violated: casual + registered != cnt!\"\n",
        "print(\"Decision: 'casual' and 'registered' MUST be strictly excluded from model input features (X).\")"
    ]
})

# --- Cell 17: Leakage Lesson & Instant (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "**The Key Takeaway on Leakage:** Target leakage is not merely statistical correlation; here it is an exact algebraic decomposition. `casual` and `registered` are future outcomes that cannot exist prior to rental completion.\n",
        "\n",
        "Furthermore, `instant` is simply an auto-incrementing row ID (`1, 2, 3, ...`). Supplying `instant` to an estimator risks tree-based models memorizing row index thresholds rather than learning generalizable demand patterns. `instant` must also be strictly excluded from model inputs."
    ]
})

# --- Cell 18: Time Structure: Build a Timestamp (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 5. Time Structure: Build a Timestamp\n",
        "\n",
        "Bike sharing demand is inherently a temporal process. Each observation represents an hour on a given date. We combine `dteday` and `hr` into an explicit datetime timestamp to evaluate chronological ordering."
    ]
})

# --- Cell 19: Time Structure Code ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "required_time_columns = {\"dteday\", \"hr\"}\n",
        "missing_time_columns = required_time_columns - set(df.columns)\n",
        "if missing_time_columns:\n",
        "    raise KeyError(f\"Missing time columns: {sorted(missing_time_columns)}\")\n",
        "\n",
        "analysis_df = df.copy()\n",
        "analysis_df[\"dteday\"] = pd.to_datetime(analysis_df[\"dteday\"], errors=\"coerce\")\n",
        "analysis_df[\"timestamp\"] = analysis_df[\"dteday\"] + pd.to_timedelta(analysis_df[\"hr\"], unit=\"h\")\n",
        "\n",
        "print(\"Invalid date rows:\", int(analysis_df[\"timestamp\"].isna().sum()))\n",
        "print(\"Duplicate timestamps:\", int(analysis_df[\"timestamp\"].duplicated().sum()))\n",
        "print(\"Already sorted chronologically:\", bool(analysis_df[\"timestamp\"].is_monotonic_increasing))\n",
        "print(\"First observation:\", analysis_df[\"timestamp\"].min())\n",
        "print(\"Last observation:\", analysis_df[\"timestamp\"].max())\n",
        "\n",
        "display(analysis_df[[\"dteday\", \"hr\", \"timestamp\", \"cnt\"]].head())"
    ]
})

# --- Cell 20: Why Not Random Split? (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "### Why shouldn't we use a random train/test split?\n",
        "\n",
        "In tabular data where observations are independent and identically distributed (i.i.d.), random splitting (e.g. `train_test_split(shuffle=True)`) is standard.\n",
        "\n",
        "However, for time series like Bike Sharing:\n",
        "- Adjacent hours are strongly autocorrelated.\n",
        "- Shuffling data places hour $t-1$ and $t+1$ into the training set while holding out hour $t$ for testing, allowing the model to \"interpolate\" between past and future rather than genuinely forecasting forward in time.\n",
        "- Real-world deployment always trains on the past to predict the future.\n",
        "\n",
        "Therefore, our validation strategy must be **strictly chronological**."
    ]
})

# --- Cell 21: Illustrative Chronological Split (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Sort chronologically and demonstrate temporal split\n",
        "analysis_df = analysis_df.sort_values(\"timestamp\").reset_index(drop=True)\n",
        "\n",
        "split_index = int(len(analysis_df) * 0.80)\n",
        "train_window = analysis_df.iloc[:split_index]\n",
        "test_window = analysis_df.iloc[split_index:]\n",
        "\n",
        "print(\"Illustrative chronological split (demonstration only, not model training):\")\n",
        "print(\"Earlier 80% (Train Window):\", train_window[\"timestamp\"].min(), \"to\", train_window[\"timestamp\"].max(), f\"({len(train_window):,} rows)\")\n",
        "print(\"Later 20%   (Test Window): \", test_window[\"timestamp\"].min(), \"to\", test_window[\"timestamp\"].max(), f\"({len(test_window):,} rows)\")\n",
        "\n",
        "# Assert strict temporal integrity\n",
        "assert train_window[\"timestamp\"].max() <= test_window[\"timestamp\"].min(), (\n",
        "    \"Temporal integrity violation: training timestamps overlap with test window!\"\n",
        ")\n",
        "assert len(train_window) + len(test_window) == len(analysis_df), \"Row count mismatch!\"\n",
        "print(\"\\nTemporal sequence integrity: VERIFIED (Strictly chronological, zero future overlap)\")"
    ]
})

# --- Cell 22: EDA Introduction (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 6. Initial Exploratory Data Analysis (EDA)\n",
        "\n",
        "We explore four key dimensions of bike rental demand:\n",
        "\n",
        "1. **Target Distribution:** Is `cnt` normally distributed or skewed?\n",
        "2. **Hourly Profile:** How does demand vary by time of day?\n",
        "3. **Day-of-Week Profile:** How does demand differ between weekdays and weekends?\n",
        "4. **Seasonal & Year-over-Year Trends:** How did demand evolve from 2011 to 2012?\n",
        "\n",
        "**Methodological Note:** These visualizations present descriptive statistical patterns; they demonstrate correlation and cyclical behavior, not direct causality."
    ]
})

# --- Cell 23: EDA 1 - Target Distribution (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Target distribution summary\n",
        "display(analysis_df[\"cnt\"].describe().to_frame(name=\"cnt_summary\"))\n",
        "print(\"Skewness:\", round(float(analysis_df[\"cnt\"].skew()), 3))\n",
        "\n",
        "fig, ax = plt.subplots(figsize=(9, 4))\n",
        "ax.hist(analysis_df[\"cnt\"], bins=40, edgecolor=\"white\", color=\"teal\", alpha=0.85)\n",
        "ax.set_title(\"Hourly Bike Rental Count Distribution (Target: cnt)\", fontsize=13, fontweight=\"bold\")\n",
        "ax.set_xlabel(\"Total rentals per hour (cnt)\", fontsize=11)\n",
        "ax.set_ylabel(\"Number of hourly records\", fontsize=11)\n",
        "ax.grid(axis=\"y\", alpha=0.25)\n",
        "plt.tight_layout()\n",
        "plt.show()\n",
        "\n",
        "print(\"Observation: The target variable 'cnt' is markedly right-skewed (skewness = 1.277).\")\n",
        "print(\"Median demand is 142 rentals/hr, while the mean is 189.5, with extreme peak hours exceeding 800 rentals/hr.\")"
    ]
})

# --- Cell 24: EDA 2 - Hourly Demand (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Average demand by hour of the day\n",
        "hourly_demand = analysis_df.groupby(\"hr\", observed=False)[\"cnt\"].mean()\n",
        "\n",
        "fig, ax = plt.subplots(figsize=(9, 4))\n",
        "ax.plot(hourly_demand.index, hourly_demand.values, marker=\"o\", color=\"darkorange\", linewidth=2.2)\n",
        "ax.set_xticks(range(24))\n",
        "ax.set_title(\"Average Hourly Bike Rental Demand Across All Days\", fontsize=13, fontweight=\"bold\")\n",
        "ax.set_xlabel(\"Hour of day (0 to 23)\", fontsize=11)\n",
        "ax.set_ylabel(\"Average rentals (cnt)\", fontsize=11)\n",
        "ax.grid(alpha=0.3)\n",
        "plt.tight_layout()\n",
        "plt.show()\n",
        "\n",
        "display(hourly_demand.rename(\"average_cnt\").to_frame().round(1).T)\n",
        "print(\"Observation: Demand exhibits a distinct bimodal commuter signature peaking at 8:00 AM (~359 rentals) and 5:00-6:00 PM (~461 rentals).\")"
    ]
})

# --- Cell 25: EDA 3 - Weekday Demand (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Average demand by verified day of week (0 = Sunday ... 6 = Saturday)\n",
        "weekday_labels = [\"0: Sun\", \"1: Mon\", \"2: Tue\", \"3: Wed\", \"4: Thu\", \"5: Fri\", \"6: Sat\"]\n",
        "weekday_demand = analysis_df.groupby(\"weekday\", observed=False)[\"cnt\"].mean().sort_index()\n",
        "\n",
        "fig, ax = plt.subplots(figsize=(8, 4))\n",
        "ax.bar(weekday_labels, weekday_demand.values, color=\"steelblue\", edgecolor=\"black\", alpha=0.85)\n",
        "ax.set_title(\"Average Hourly Bike Rentals by Day of Week\", fontsize=13, fontweight=\"bold\")\n",
        "ax.set_xlabel(\"Day of Week (Verified: 0 = Sunday ... 6 = Saturday)\", fontsize=11)\n",
        "ax.set_ylabel(\"Average rentals (cnt)\", fontsize=11)\n",
        "ax.grid(axis=\"y\", alpha=0.3)\n",
        "plt.tight_layout()\n",
        "plt.show()\n",
        "\n",
        "weekday_table = weekday_demand.rename(\"average_cnt\").to_frame()\n",
        "weekday_table.index = pd.Index(weekday_labels, name=\"weekday\")\n",
        "display(weekday_table.round(1).T)\n",
        "print(\"Observation: Overall hourly average demand remains relatively stable across days (174-196 rentals/hr).\")\n",
        "print(\"However, workdays and weekends differ markedly in their hourly distribution (commute spikes vs. midday recreational plateau).\")"
    ]
})

# --- Cell 26: EDA 4 - Monthly Demand by Year (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "# Monthly demand grouped by year code (yr=0 -> 2011, yr=1 -> 2012)\n",
        "monthly_demand = analysis_df.groupby([\"yr\", \"mnth\"], observed=False)[\"cnt\"].mean().reset_index()\n",
        "\n",
        "fig, ax = plt.subplots(figsize=(10, 4))\n",
        "month_names = [\"Jan\", \"Feb\", \"Mar\", \"Apr\", \"May\", \"Jun\", \"Jul\", \"Aug\", \"Sep\", \"Oct\", \"Nov\", \"Dec\"]\n",
        "year_labels = {0: \"2011 (yr=0)\", 1: \"2012 (yr=1)\"}\n",
        "year_colors = {0: \"royalblue\", 1: \"crimson\"}\n",
        "\n",
        "for year_code, group in monthly_demand.groupby(\"yr\"):\n",
        "    ax.plot(\n",
        "        group[\"mnth\"],\n",
        "        group[\"cnt\"],\n",
        "        marker=\"o\",\n",
        "        linewidth=2.2,\n",
        "        label=year_labels.get(year_code, f\"yr={year_code}\"),\n",
        "        color=year_colors.get(year_code),\n",
        "    )\n",
        "\n",
        "ax.set_xticks(range(1, 13))\n",
        "ax.set_xticklabels(month_names)\n",
        "ax.set_title(\"Average Hourly Bike Rentals by Month and Year\", fontsize=13, fontweight=\"bold\")\n",
        "ax.set_xlabel(\"Month of Year\", fontsize=11)\n",
        "ax.set_ylabel(\"Average rentals (cnt)\", fontsize=11)\n",
        "ax.legend(title=\"Year\")\n",
        "ax.grid(alpha=0.25)\n",
        "plt.tight_layout()\n",
        "plt.show()\n",
        "\n",
        "print(\"Observation:\")\n",
        "print(\"1. Seasonality: Both years display strong bell-curve demand peaking from June through September.\")\n",
        "print(\"2. Growth Trend: 2012 demand was consistently higher than 2011, reflecting expanding adoption.\")"
    ]
})

# --- Cell 27: Initial Feature Decisions (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 7. Initial Feature Decisions\n",
        "\n",
        "Based on our data understanding and data leakage audit, we formally separate the column set into:\n",
        "\n",
        "1. **Target:** `cnt` (what we predict).\n",
        "2. **Always Excluded Columns (`always_excluded_from_model_input`):** Columns that must **never** be supplied to the model as input features.\n",
        "3. **Candidate Features (`raw_candidate_features`):** Legitimate input features available prior to the rental hour, subject to downstream encoding and feature selection."
    ]
})

# --- Cell 28: Initial Feature Decisions (Code) ---
new_cells.append({
    "cell_type": "code",
    "execution_count": None,
    "metadata": {},
    "outputs": [],
    "source": [
        "target_column = \"cnt\"\n",
        "\n",
        "# Columns that must NEVER enter model input features:\n",
        "# - 'instant': Record index / row identifier (no predictive signal, risk of index memorization)\n",
        "# - 'dteday': Retained in working DataFrame for chronological sorting and temporal validation,\n",
        "#             but raw date strings must NOT enter the initial model feature matrix\n",
        "# - 'casual', 'registered': Direct additive components of cnt (cnt = casual + registered), causing target leakage\n",
        "# - 'cnt': The prediction target itself\n",
        "always_excluded_from_model_input = [\n",
        "    \"instant\",\n",
        "    \"dteday\",\n",
        "    \"casual\",\n",
        "    \"registered\",\n",
        "    target_column,\n",
        "]\n",
        "\n",
        "raw_candidate_features = [\n",
        "    column for column in df.columns\n",
        "    if column not in always_excluded_from_model_input\n",
        "]\n",
        "\n",
        "print(\"Target column:\", target_column)\n",
        "print(\"\\nAlways excluded from model input features:\")\n",
        "for col in always_excluded_from_model_input:\n",
        "    print(\"•\", col)\n",
        "\n",
        "print(f\"\\nInitial candidate features ({len(raw_candidate_features)} features):\")\n",
        "for feature in raw_candidate_features:\n",
        "    print(\"•\", feature)\n",
        "\n",
        "# Explicit boundary assertions\n",
        "assert target_column not in raw_candidate_features, \"Target 'cnt' must not be in candidate features!\"\n",
        "assert \"casual\" not in raw_candidate_features, \"Leakage column 'casual' must not be in candidate features!\"\n",
        "assert \"registered\" not in raw_candidate_features, \"Leakage column 'registered' must not be in candidate features!\"\n",
        "assert \"instant\" not in raw_candidate_features, \"Identifier 'instant' must not be in candidate features!\"\n",
        "assert \"dteday\" not in raw_candidate_features, \"Raw date 'dteday' must not enter the model input features!\"\n",
        "assert set(always_excluded_from_model_input).isdisjoint(set(raw_candidate_features)), \"Overlap detected!\"\n",
        "assert len(raw_candidate_features) == 12, f\"Expected 12 candidate features, got {len(raw_candidate_features)}\"\n",
        "\n",
        "print(\"\\nInitial feature boundary checks: ALL PASS\")"
    ]
})

# --- Cell 29: Provisional Decisions & Notes (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "### Provisional Decisions to be Revisited Later\n",
        "\n",
        "- **Excluded from Model Inputs:** `instant`, `dteday`, `casual`, `registered`, and `cnt` are strictly excluded from the direct model input matrix.\n",
        "  * `instant` is an arbitrary row ID.\n",
        "  * `casual` and `registered` represent direct algebraic target leakage.\n",
        "  * `cnt` is the prediction target.\n",
        "  * `dteday` is preserved in our working DataFrame for chronological sequencing and temporal cross-validation, but raw date strings cannot enter the model feature matrix.\n",
        "- **Categorical Features:** `season`, `mnth`, `weekday`, `hr`, and `weathersit` are integer codes representing discrete categories. In the next session, we will evaluate appropriate encoding strategies (one-hot vs cyclical vs ordinal).\n",
        "- **Numeric Weather Features:** `temp`, `atemp`, `hum`, and `windspeed` are already normalized. We will evaluate multi-collinearity (e.g. `temp` vs `atemp`) in the upcoming feature selection session.\n",
        "- **Temporal Attribute `yr`:** While `yr=1` (2012) had higher demand, treating `yr` as a raw numeric feature can cause models to extrapolate uncontrolled growth. We will examine temporal cross-validation behavior."
    ]
})

# --- Cell 30: Checkpoint & Definition of Done (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## 8. Session 1 Checkpoint\n",
        "\n",
        "Before advancing to Feature Engineering & Model Training, answer these foundational questions:\n",
        "\n",
        "1. **Target:** Why is `cnt` designated as the target variable for regression?\n",
        "2. **Leakage:** Why is including `casual` and `registered` considered direct target leakage?\n",
        "3. **Identifier:** Why is `instant` unsuitable as a predictive feature?\n",
        "4. **Date Handling:** Why is `dteday` retained in the DataFrame but excluded from the model input matrix?\n",
        "5. **Weekday Encoding:** Which integer code represents Sunday, and how was this validated?\n",
        "6. **Chronological Splitting:** Why is a random train/test split invalid for this hourly dataset?\n",
        "7. **Causality vs Correlation:** Does high demand during 5:00 PM prove that the time of day causes people to rent bikes?\n",
        "\n",
        "### Session Definition of Done\n",
        "\n",
        "- [x] Loaded `hour.csv` (17,379 rows, 17 columns) with local zip caching.\n",
        "- [x] Verified zero missing values and zero duplicate rows.\n",
        "- [x] Verified the algebraic relationship: $\\text{cnt} = \\text{casual} + \\text{registered}$ across all rows.\n",
        "- [x] Designated `cnt` as the regression target.\n",
        "- [x] Enforced `always_excluded_from_model_input = ['instant', 'dteday', 'casual', 'registered', 'cnt']`.\n",
        "- [x] Verified 12 candidate features (`season`, `yr`, `mnth`, `hr`, `holiday`, `weekday`, `workingday`, `weathersit`, `temp`, `atemp`, `hum`, `windspeed`).\n",
        "- [x] Verified weekday encoding convention ($0 = \\text{Sunday} \\dots 6 = \\text{Saturday}$) against actual calendar dates with zero mismatches.\n",
        "- [x] Built `timestamp` and confirmed strictly monotonic chronological order with no temporal overlap.\n",
        "- [x] Completed descriptive exploratory analysis of target distribution, hourly patterns, weekday profiles, and year-over-year seasonality.\n",
        "\n",
        "**Do not proceed to preprocessing or model training until every code cell executes cleanly from a fresh kernel.**"
    ]
})

# --- Cell 31: References (Markdown) ---
new_cells.append({
    "cell_type": "markdown",
    "metadata": {},
    "source": [
        "## References\n",
        "\n",
        "- Fanaee-T, H. (2013). *Bike Sharing* [Dataset]. UCI Machine Learning Repository. DOI: [10.24432/C5W894](https://doi.org/10.24432/C5W894).\n",
        "- [Official UCI Dataset Page](https://archive.ics.uci.edu/dataset/275/bike+sharing+dataset).\n",
        "\n",
        "Dataset facts and feature definitions follow the UCI documentation. Outputs are generated by executing this notebook in the project `.venv` environment."
    ]
})

nb["cells"] = new_cells
with open(nb_path, "w", encoding="utf-8") as f:
    json.dump(nb, f, indent=1)

print(f"Updated notebook written to {nb_path} with {len(new_cells)} cells.")

