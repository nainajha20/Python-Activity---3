"""NumPy / Pandas calculations (no Django imports, so they are easy to test).

Every function takes plain Python lists or dicts and returns plain Python values.
"""
import numpy as np
import pandas as pd


def price_statistics(prices, names=None):
    """Summary statistics for a list of prices, using NumPy.

    Outliers are found with the IQR rule: a price below Q1 - 1.5*IQR or above Q3 + 1.5*IQR.
    If names are supplied, the names of the outlier products are returned too.
    """
    values = np.array([float(p) for p in prices], dtype=float)
    if values.size == 0:
        return {"count": 0, "min": 0.0, "max": 0.0, "mean": 0.0, "median": 0.0, "std": 0.0,
                "q1": 0.0, "q3": 0.0, "outliers": []}
    q1, median, q3 = np.percentile(values, [25, 50, 75])
    iqr = q3 - q1
    mask = (values < q1 - 1.5 * iqr) | (values > q3 + 1.5 * iqr)
    labels = list(names) if names is not None else [str(i) for i in range(values.size)]
    return {
        "count": int(values.size),
        "min": round(float(values.min()), 2),
        "max": round(float(values.max()), 2),
        "mean": round(float(values.mean()), 2),
        "median": round(float(median), 2),
        "std": round(float(values.std()), 2),
        "q1": round(float(q1), 2),
        "q3": round(float(q3), 2),
        "outliers": [labels[i] for i in np.flatnonzero(mask)],
    }


def stock_statistics(stocks):
    """Summary of units in stock per product, using NumPy."""
    values = np.array(list(stocks), dtype=np.int64)
    if values.size == 0:
        return {"units": 0, "mean": 0.0, "median": 0.0, "std": 0.0}
    return {
        "units": int(values.sum()),
        "mean": round(float(values.mean()), 1),
        "median": round(float(np.median(values)), 1),
        "std": round(float(values.std()), 1),
    }


def sales_trend(rows, window=7):
    """Daily sales from [{"date": date, "revenue": float}, ...] using Pandas.

    Days without orders are filled with zero (resample), and a rolling average is added.
    Returns [{"date": "YYYY-MM-DD", "revenue": float, "orders": int, "rolling_avg": float}, ...].
    """
    if not rows:
        return []
    frame = pd.DataFrame(rows)
    frame["date"] = pd.to_datetime(frame["date"])
    daily = frame.set_index("date")["revenue"].resample("D").agg(["sum", "count"])
    daily.columns = ["revenue", "orders"]
    daily["rolling_avg"] = daily["revenue"].rolling(window, min_periods=1).mean()
    return [
        {
            "date": index.strftime("%Y-%m-%d"),
            "revenue": round(float(row["revenue"]), 2),
            "orders": int(row["orders"]),
            "rolling_avg": round(float(row["rolling_avg"]), 2),
        }
        for index, row in daily.iterrows()
    ]


def price_position(our_prices, competitor_rows, tolerance=0.05):
    """Compare our price with other stores, using Pandas.

    our_prices: {product name: our price}
    competitor_rows: [{"product", "source", "price", optional "captured_at"}, ...]
    Only the latest price per product and store is used.

    difference = our price - cheapest other price (positive means we are dearer).
    verdict: "Lowest price" | "Competitive" (within tolerance of the cheapest) | "Higher".
    """
    if not competitor_rows:
        return []
    frame = pd.DataFrame(competitor_rows)
    frame["price"] = frame["price"].astype(float)
    if "captured_at" in frame.columns:
        frame = frame.sort_values("captured_at").drop_duplicates(["product", "source"], keep="last")
    result = []
    for product, group in frame.groupby("product"):
        if product not in our_prices:
            continue
        ours = float(our_prices[product])
        cheapest = group.loc[group["price"].idxmin()]
        cheapest_price = float(cheapest["price"])
        difference = round(ours - cheapest_price, 2)
        if ours <= cheapest_price:
            verdict = "Lowest price"
        elif ours <= cheapest_price * (1 + tolerance):
            verdict = "Competitive"
        else:
            verdict = "Higher"
        result.append({
            "product": product,
            "our_price": round(ours, 2),
            "cheapest_price": round(cheapest_price, 2),
            "cheapest_store": str(cheapest["source"]),
            "average_other": round(float(group["price"].mean()), 2),
            "stores": int(len(group)),
            "difference": difference,
            "percent": round(difference / cheapest_price * 100, 1) if cheapest_price else 0.0,
            "verdict": verdict,
        })
    return sorted(result, key=lambda row: row["product"])
