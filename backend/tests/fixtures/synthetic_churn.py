import numpy as np
import pandas as pd
from datetime import datetime, timedelta

def create_synthetic_churn_df() -> pd.DataFrame:
    """
    Fixture 2: synthetic_churn (100 rows, seed 42)
    Matches Section 14.1 of DL-GAP-09 Technical Discovery Report v5.
    """
    rng = np.random.default_rng(42)
    n = 100

    customer_ids = [f"CUST-{i+1:04d}" for i in range(n)]
    account_age_months = rng.integers(1, 73, size=n)
    monthly_charges = np.round(rng.uniform(20.0, 150.0, size=n), 2)
    total_charges = np.round(monthly_charges * account_age_months, 2)

    contract_types_pool = ['Month-to-Month', 'One Year', 'Two Year']
    contract_types = [contract_types_pool[i % len(contract_types_pool)] for i in range(n)]

    payment_methods_pool = ['Electronic Check', 'Mailed Check', 'Bank Transfer', 'Credit Card']
    payment_methods = [payment_methods_pool[i % len(payment_methods_pool)] for i in range(n)]

    churn_status = ['Yes'] * 30 + ['No'] * 70
    rng.shuffle(churn_status)

    start_date = datetime(2020, 1, 1)
    end_date = datetime(2024, 12, 31)
    date_range_days = (end_date - start_date).days
    signup_dates = [start_date + timedelta(days=int(rng.integers(0, date_range_days))) for _ in range(n)]

    support_tickets = rng.integers(0, 11, size=n)

    df = pd.DataFrame({
        "CustomerID": customer_ids,
        "Account_Age_Months": account_age_months,
        "Monthly_Charges": monthly_charges,
        "Total_Charges": total_charges,
        "Contract_Type": contract_types,
        "Payment_Method": payment_methods,
        "Churn_Status": churn_status,
        "Signup_Date": pd.to_datetime(signup_dates),
        "Support_Tickets": support_tickets
    })

    return df
