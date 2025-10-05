import os
import datetime as dt
import requests
import pandas as pd
from prophet import Prophet
import matplotlib.pyplot as plt
from sqlalchemy import create_engine, text

# ---------------- CONFIG ----------------
BASE_CURRENCY = "INR"
TARGETS = ["USD", "EUR", "GBP", "JPY"]
LOOKBACK_DAYS = 365
HORIZON_DAYS = 30
DB_URL = os.getenv("DB_URL", "sqlite:///data/price_db.sqlite3")
OUT_DIR = "data/processed"
os.makedirs(OUT_DIR, exist_ok=True)


# ---------------- FETCH TIMESERIES ----------------
def fetch_timeseries(base: str, symbol: str, days: int) -> pd.DataFrame:
    """Fetch historical forex data from exchangerate.host"""
    end = dt.date.today()
    start = end - dt.timedelta(days=days)
    url = f"https://api.exchangerate.host/timeseries?base={base}&symbols={symbol}&start_date={start}&end_date={end}"

    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}

    try:
        r = requests.get(url, headers=headers, timeout=15)
        r.raise_for_status()
        js = r.json()
        rates = js.get("rates", {})

        rows = []
        for d, val in rates.items():
            if isinstance(val, dict) and symbol in val:
                rows.append({"ds": pd.to_datetime(d), "y": float(val[symbol])})

        if not rows:
            print(f"⚠️ No data received for {symbol}. Using simulated trend.")
            return simulate_fake_data(symbol)

        df = pd.DataFrame(rows).sort_values("ds")
        return df

    except Exception as e:
        print(f"⚠️ API fetch failed for {symbol}: {e}")
        return simulate_fake_data(symbol)


# ---------------- SIMULATED DATA (BACKUP) ----------------
def simulate_fake_data(symbol: str) -> pd.DataFrame:
    """Generate 1-year simulated exchange rate data if API fails."""
    print(f"🔁 Generating simulated data for {symbol}...")
    dates = pd.date_range(end=dt.date.today(), periods=365)
    base_value = {
        "USD": 83.0,
        "EUR": 90.0,
        "GBP": 100.0,
        "JPY": 0.55,
    }.get(symbol, 80.0)
    trend = [base_value * (1 + 0.01 * (i / 365)) for i in range(365)]
    noise = [t + (t * 0.02 * (0.5 - i / 730)) for i, t in enumerate(trend)]
    df = pd.DataFrame({"ds": dates, "y": noise})
    return df


# ---------------- SAVE TO SQL ----------------
def save_to_sql(pair_name: str, fc_df: pd.DataFrame):
    eng = create_engine(DB_URL, future=True)
    with eng.begin() as c:
        c.execute(text("""
        CREATE TABLE IF NOT EXISTS price_forecasts (
            product_name TEXT NOT NULL,
            ds TEXT NOT NULL,
            yhat REAL,
            yhat_lower REAL,
            yhat_upper REAL,
            model TEXT,
            created_at TEXT,
            PRIMARY KEY (product_name, ds)
        )
        """))

        for _, r in fc_df.iterrows():
            c.execute(text("""
                INSERT INTO price_forecasts
                (product_name, ds, yhat, yhat_lower, yhat_upper, model, created_at)
                VALUES (:product_name, :ds, :yhat, :yhat_lower, :yhat_upper, :model, :created_at)
                ON CONFLICT(product_name, ds) DO UPDATE SET
                    yhat=excluded.yhat,
                    yhat_lower=excluded.yhat_lower,
                    yhat_upper=excluded.yhat_upper,
                    model=excluded.model,
                    created_at=excluded.created_at
            """), {
                "product_name": pair_name,
                "ds": r["ds"].strftime("%Y-%m-%d"),
                "yhat": float(r["yhat"]),
                "yhat_lower": float(r["yhat_lower"]),
                "yhat_upper": float(r["yhat_upper"]),
                "model": "Prophet",
                "created_at": dt.datetime.now().isoformat(timespec="seconds")
            })


# ---------------- TRAIN & FORECAST ----------------
def train_and_forecast(pair_name: str, hist: pd.DataFrame):
    if hist.empty:
        print(f"⚠️ Skipping {pair_name} — no data available.")
        return

    m = Prophet(daily_seasonality=True, weekly_seasonality=False, yearly_seasonality=True)
    m.fit(hist)

    future = m.make_future_dataframe(periods=HORIZON_DAYS, freq="D")
    fc = m.predict(future)[["ds", "yhat", "yhat_lower", "yhat_upper"]]

    # Save CSV
    csv_path = os.path.join(OUT_DIR, f"forecast_{pair_name.replace('->', '_')}.csv")
    fc.to_csv(csv_path, index=False)

    # Plot chart
    plt.figure(figsize=(10, 5))
    plt.plot(hist["ds"], hist["y"], label="Actual", color="blue")
    plt.plot(fc["ds"], fc["yhat"], label="Forecast", color="orange")
    plt.fill_between(fc["ds"], fc["yhat_lower"], fc["yhat_upper"], color="orange", alpha=0.2)
    plt.title(f"Forecast: {pair_name}")
    plt.xlabel("Date")
    plt.ylabel(pair_name)
    plt.legend()
    plt.tight_layout()
    img_path = os.path.join(OUT_DIR, f"forecast_{pair_name.replace('->', '_')}.png")
    plt.savefig(img_path)
    plt.close()

    # Save to SQL
    save_to_sql(pair_name, fc)

    print(f"✅ Forecast saved for {pair_name}")
    print(f"   CSV: {csv_path}")
    print(f"   Chart: {img_path}")


# ---------------- MAIN ----------------
def main():
    for sym in TARGETS:
        pair = f"{BASE_CURRENCY}->{sym}"
        print(f"\nTraining {pair} …")
        hist = fetch_timeseries(BASE_CURRENCY, sym, LOOKBACK_DAYS)
        train_and_forecast(pair, hist)


if __name__ == "__main__":
    main()
