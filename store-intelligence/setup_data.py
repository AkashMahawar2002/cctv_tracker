"""Setup script - generates store_layout.json and pos_transactions.csv"""
import json, shutil, csv, os

BASE = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE, "data")

layout = {
    "store_id": "STORE_BLR_002",
    "store_name": "Brigade_Bangalore",
    "city": "Bangalore",
    "open_hours": {"open": "10:00", "close": "22:00"},
    "cameras": {
        "CAM_1": {"description": "Entry/Exit threshold camera", "primary_zone": "ENTRY",
                  "covers_zones": ["ENTRY", "EXIT"], "entry_line_y_ratio": 0.55,
                  "resolution": [1920, 1080], "fps": 15},
        "CAM_2": {"description": "Main floor - skincare and makeup section", "primary_zone": "MAIN_FLOOR",
                  "covers_zones": ["MAIN_FLOOR", "SKINCARE", "MAKEUP"],
                  "resolution": [1920, 1080], "fps": 15},
        "CAM_3": {"description": "Billing counter area", "primary_zone": "BILLING",
                  "covers_zones": ["BILLING"], "resolution": [1920, 1080], "fps": 15},
        "CAM_4": {"description": "Hair and fragrance section", "primary_zone": "HAIR",
                  "covers_zones": ["HAIR", "FRAGRANCE"], "resolution": [1920, 1080], "fps": 15},
        "CAM_5": {"description": "Personal care and secondary floor coverage",
                  "primary_zone": "PERSONAL_CARE",
                  "covers_zones": ["PERSONAL_CARE", "MAIN_FLOOR"],
                  "resolution": [1920, 1080], "fps": 15}
    },
    "zones": {
        "ENTRY": {"display_name": "Store Entry", "type": "entry_exit", "camera_ids": ["CAM_1"], "sku_zone": None},
        "MAIN_FLOOR": {"display_name": "Main Floor", "type": "product_zone", "camera_ids": ["CAM_2","CAM_5"], "sku_zone": "GENERAL"},
        "SKINCARE": {"display_name": "Skincare Section", "type": "product_zone", "camera_ids": ["CAM_2"], "sku_zone": "SKINCARE"},
        "MAKEUP": {"display_name": "Makeup Section", "type": "product_zone", "camera_ids": ["CAM_2"], "sku_zone": "MAKEUP"},
        "HAIR": {"display_name": "Hair Care Section", "type": "product_zone", "camera_ids": ["CAM_4"], "sku_zone": "HAIR"},
        "FRAGRANCE": {"display_name": "Fragrance Section", "type": "product_zone", "camera_ids": ["CAM_4"], "sku_zone": "FRAGRANCE"},
        "PERSONAL_CARE": {"display_name": "Personal Care Section", "type": "product_zone", "camera_ids": ["CAM_5"], "sku_zone": "PERSONAL_CARE"},
        "BILLING": {"display_name": "Billing Counter", "type": "billing", "camera_ids": ["CAM_3"], "sku_zone": "BILLING"}
    },
    "zone_polygons": {
        "CAM_1": {
            "ENTRY": [[0.0,0.0],[1.0,0.0],[1.0,0.55],[0.0,0.55]],
            "EXIT":  [[0.0,0.55],[1.0,0.55],[1.0,1.0],[0.0,1.0]]
        },
        "CAM_2": {
            "SKINCARE":   [[0.0,0.0],[0.5,0.0],[0.5,1.0],[0.0,1.0]],
            "MAKEUP":     [[0.5,0.0],[1.0,0.0],[1.0,1.0],[0.5,1.0]],
            "MAIN_FLOOR": [[0.0,0.0],[1.0,0.0],[1.0,1.0],[0.0,1.0]]
        },
        "CAM_3": {"BILLING": [[0.0,0.0],[1.0,0.0],[1.0,1.0],[0.0,1.0]]},
        "CAM_4": {
            "HAIR":      [[0.0,0.0],[0.5,0.0],[0.5,1.0],[0.0,1.0]],
            "FRAGRANCE": [[0.5,0.0],[1.0,0.0],[1.0,1.0],[0.5,1.0]]
        },
        "CAM_5": {
            "PERSONAL_CARE": [[0.0,0.0],[1.0,0.0],[1.0,1.0],[0.0,1.0]],
            "MAIN_FLOOR":    [[0.0,0.0],[1.0,0.0],[1.0,1.0],[0.0,1.0]]
        }
    }
}

with open(os.path.join(DATA_DIR, "store_layout.json"), "w") as f:
    json.dump(layout, f, indent=2)
print("store_layout.json created")

# Convert Brigade CSV to POS transactions
src_csv = os.path.join(BASE, "..", "Brigade_Bangalore_10_April_26 (1)bc6219c.csv")
pos_rows, seen = [], set()
try:
    with open(src_csv, encoding="utf-8-sig") as f:
        for row in csv.DictReader(f):
            tid = row.get("invoice_number", "")
            if tid and tid not in seen and row.get("order_time") and row.get("GMV"):
                seen.add(tid)
                try:
                    pos_rows.append({
                        "store_id": "STORE_BLR_002",
                        "transaction_id": tid,
                        "timestamp": f"2026-04-10T{row['order_time']}Z",
                        "basket_value_inr": float(row["GMV"]) if row["GMV"] else 0.0
                    })
                except Exception:
                    pass
except FileNotFoundError:
    print(f"Warning: Brigade CSV not found at {src_csv}")

with open(os.path.join(DATA_DIR, "pos_transactions.csv"), "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["store_id","transaction_id","timestamp","basket_value_inr"])
    w.writeheader()
    w.writerows(pos_rows)
print(f"pos_transactions.csv: {len(pos_rows)} unique transactions")
