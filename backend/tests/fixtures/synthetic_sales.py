import numpy as np
import pandas as pd
from datetime import datetime, timedelta

def create_synthetic_sales_df() -> pd.DataFrame:
    """
    Fixture 1: synthetic_sales (100 rows, seed 42)
    Matches Section 14.1 of DL-GAP-09 Technical Discovery Report v5.
    """
    rng = np.random.default_rng(42)
    n = 100

    regions_pool = ['EMEA', 'North America', 'Asia', 'Central America', 'Sub-Saharan Africa']
    region_vals = [regions_pool[i % len(regions_pool)] for i in range(n)]

    country_map = {
        'EMEA': ['Germany', 'United Kingdom', 'France'],
        'North America': ['United States', 'Canada'],
        'Asia': ['Japan', 'China', 'India'],
        'Central America': ['Costa Rica', 'Panama'],
        'Sub-Saharan Africa': ['South Africa', 'Kenya']
    }
    country_vals = [rng.choice(country_map[r]) for r in region_vals]

    item_types_pool = ['Office Supplies', 'Beverages', 'Cosmetics', 'Snacks', 'Baby Food']
    item_type_vals = [item_types_pool[i % len(item_types_pool)] for i in range(n)]

    sales_channels = ['Online', 'Offline']
    sales_channel_vals = [sales_channels[i % 2] for i in range(n)]

    order_priorities = ['High', 'Medium', 'Low', 'Critical']
    order_priority_vals = [rng.choice(order_priorities) for _ in range(n)]

    start_date = datetime(2020, 1, 1)
    end_date = datetime(2025, 12, 31)
    date_range_days = (end_date - start_date).days
    order_dates = [start_date + timedelta(days=int(rng.integers(0, date_range_days))) for _ in range(n)]
    ship_dates = [od + timedelta(days=int(rng.integers(1, 10))) for od in order_dates]

    order_ids = [100001 + i for i in range(n)]
    units_sold = rng.integers(10, 1001, size=n)
    unit_prices = np.round(rng.uniform(10.0, 500.0, size=n), 2)
    unit_costs = np.round(unit_prices * 0.65, 2)

    total_revenues = np.round(units_sold * unit_prices, 2)
    total_costs = np.round(units_sold * unit_costs, 2)
    total_profits = np.round(total_revenues - total_costs, 2)

    df = pd.DataFrame({
        "Region": region_vals,
        "Country": country_vals,
        "Item_Type": item_type_vals,
        "Sales_Channel": sales_channel_vals,
        "Order_Priority": order_priority_vals,
        "Order_Date": pd.to_datetime(order_dates),
        "Order_ID": order_ids,
        "Ship_Date": pd.to_datetime(ship_dates),
        "Units_Sold": units_sold,
        "Unit_Price": unit_prices,
        "Unit_Cost": unit_costs,
        "Total_Revenue": total_revenues,
        "Total_Cost": total_costs,
        "Total_Profit": total_profits
    })

    return df
