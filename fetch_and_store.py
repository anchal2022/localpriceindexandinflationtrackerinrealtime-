import os, time, random, datetime as dt
from dataclasses import dataclass, asdict
from typing import List
from dotenv import load_dotenv
import pandas as pd
from sqlalchemy import create_engine, text
import requests  # ✅ for API calls

# ---------- Load Environment Variables ----------
load_dotenv()

DB_URL = os.getenv("DB_URL", "sqlite:///data/price_db.sqlite3")
CURRENCY = os.getenv("CURRENCY", "INR")
CITY = os.getenv("CITY", "Bengaluru")
SIMULATION_MODE = os.getenv("SIMULATION_MODE", "true").lower() == "true"

ENGINE = create_engine(DB_URL, future=True)

# ---------- Data Structure ----------
@dataclass
class PriceRecord:
    product_name: str
    category: str
    unit: str
    currency: str
    price: float
    city: str
    source: str
    observed_at: str  # ISO date (YYYY-MM-DD)
    fetched_at: str   # ISO datetime

# ---------- Table Creation ----------
def ensure_table():
    with ENGINE.begin() as conn:
        conn.execute(text("""
        CREATE TABLE IF NOT EXISTS price_observations (
            product_name TEXT NOT NULL,
            category TEXT,
            unit TEXT,
            currency TEXT,
            price REAL NOT NULL,
            city TEXT,
            source TEXT,
            observed_at TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            PRIMARY KEY (product_name, city, observed_at)
        )
        """))

# ---------- Insert Function ----------
def insert_records(records: List[PriceRecord]):
    ensure_table()
    rows = [asdict(r) for r in records]
    with ENGINE.begin() as conn:
        for r in rows:
            conn.execute(text("""
                INSERT INTO price_observations
                (product_name, category, unit, currency, price, city, source, observed_at, fetched_at)
                VALUES (:product_name, :category, :unit, :currency, :price, :city, :source, :observed_at, :fetched_at)
                ON CONFLICT(product_name, city, observed_at) DO UPDATE SET
                    price=excluded.price,
                    category=excluded.category,
                    unit=excluded.unit,
                    currency=excluded.currency,
                    source=excluded.source,
                    fetched_at=excluded.fetched_at
            """), r)

    # Save to CSV for Power BI
    csv_path = os.path.join("data", "processed", "price_observations.csv")
    df = pd.DataFrame(rows)
    header = not os.path.exists(csv_path)
    df.to_csv(csv_path, index=False, mode="a", header=header)

# ---------- SIMULATION (Backup) ----------
def fetch_simulated_basket() -> List[PriceRecord]:
    today = dt.date.today().isoformat()
    now = dt.datetime.now().isoformat(timespec="seconds")

    basket = [
        ("Rice", "Grocery", "kg", 60),
        ("Wheat", "Grocery", "kg", 55),
        ("Milk", "Grocery", "litre", 54),
        ("Onion", "Vegetable", "kg", 40),
        ("Tomato", "Vegetable", "kg", 30),
        ("Petrol", "Fuel", "litre", 102),
        ("Diesel", "Fuel", "litre", 88),
    ]

    records = []
    for name, cat, unit, base in basket:
        price = round(base * (1 + random.uniform(-0.02, 0.02)), 2)
        records.append(PriceRecord(
            product_name=name,
            category=cat,
            unit=unit,
            currency=CURRENCY,
            price=price,
            city=CITY,
            source="SIMULATION",
            observed_at=today,
            fetched_at=now
        ))
    return records

# ---------- REAL API CALL (Currency API) ----------
def fetch_from_currency_api() -> List[PriceRecord]:
    """Fetch live INR exchange rates (real API)"""
    url = "https://api.exchangerate.host/latest?base=INR"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            print(f"⚠️ API returned {res.status_code}, switching to simulation.")
            return fetch_simulated_basket()

        data = res.json()
        rates = data.get("rates", {})
        today = dt.date.today().isoformat()
        now = dt.datetime.now().isoformat(timespec="seconds")

        records = []
        # Major currencies (you can add more)
        for target_currency in ["USD", "EUR", "GBP", "JPY"]:
            price = float(rates.get(target_currency, 0))
            records.append(PriceRecord(
                product_name=f"1 INR to {target_currency}",
                category="Currency",
                unit="exchange_rate",
                currency="INR",
                price=price,
                city=CITY,
                source="ExchangeRateAPI",
                observed_at=today,
                fetched_at=now
            ))
        return records

    except Exception as e:
        print(f"⚠️ API fetch failed ({e}), switching to simulation.")
        return fetch_simulated_basket()

# ---------- RUNNER ----------
def run_once():
    if SIMULATION_MODE:
        records = fetch_simulated_basket()
    else:
        records = fetch_from_currency_api()
    insert_records(records)
    print(f"✅ Saved {len(records)} records to DB+CSV (Mode: {'Simulation' if SIMULATION_MODE else 'API'})")

if __name__ == "__main__":
       while True:
        run_once()
        time.sleep(60 * 60 * 24)  # fetch every 24 hours
        
