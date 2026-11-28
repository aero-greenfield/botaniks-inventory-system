"""Builds a standalone SQLite database with ~6 months of simulated Botaniks operations, for the
Power BI analytics layer. Writes to its OWN file (data/analytics_demo.db) — never touches the real
dev DB (data/inventory.db) or the screenshot demo DB (data/demo_inventory.db). Safe to re-run.

How this differs from scripts/seed_demo_data.py:
    - Purpose: trend data for dashboards, not README screenshots.
    - ~6 months generated day by day (hundreds of batches/shipments) vs ~6 weeks of hand-written events.
    - Batches and mix output lots are backdated to the simulated day (add_to_batches always stamps "now").
    - Reorder-point purchasing with supplier lead times, so stock levels rise and fall realistically.
    - Cost drift plus a ceremonial-leaf price rise; latte demand trends up; holiday tin bump;
      Hojicha launches mid-period; 6 buyers with buyer_name/carrier; two short-dated lots near expiry.
    - Seeded RNG: same quantities every run; dates stay relative to today.

Every event goes through the app's own services (receive_lot, add_to_batches, create_shipment), so
FIFO deductions, mix lots and batch statuses follow the real rules. audit_log times are not backdated.

Usage (repo root, venv active):
    python analytics/seed_analytics_data.py
Browse it:  $env:SQLITE_PATH="data/analytics_demo.db"; $env:PORT="8002"; python app.py
"""

import os
import random
import sys
from collections import deque, namedtuple
from datetime import datetime, timedelta

# --- env must be set before importing anything that touches the DB (same rule as conftest.py) ---
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

os.environ.pop("DATABASE_URL", None)  # force SQLite mode regardless of .env
_DB_PATH = os.path.join(_PROJECT_ROOT, "data", "analytics_demo.db")
os.environ["SQLITE_PATH"] = _DB_PATH

if os.path.exists(_DB_PATH):
    os.remove(_DB_PATH)

import database as _db
from services.setup import create_database
from services.materials import add_raw_material, get_material_id
from services.lots import receive_lot, get_lots_for_material
from services.recipes import add_recipe
from services.batches import add_to_batches
from services.shipments import create_shipment

create_database()

SEED, DAYS = 42, 182
rng = random.Random(SEED)
TODAY = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
START = TODAY - timedelta(days=DAYS)


def ds(day):
    return day.strftime("%Y-%m-%d")


def sql(query, params=(), write=True):
    conn = _db.get_db_connection()
    cur = conn.cursor()
    conn.execute(cur, query, params)
    rows = None if write else cur.fetchall()
    if write:
        conn.commit()
    conn.close()
    return rows


def available(material_id):
    """Usable stock (active, unexpired lots), in base units."""
    df = get_lots_for_material(material_id)
    return float(df["quantity"].sum()) if not df.empty else 0.0


# ---------------------------------------------------------------------------
# Raw materials + purchasing policy (rop / order_qty in grams for mass, each for count).
# rop covers lead-time usage plus ~1 week of safety stock.
# ---------------------------------------------------------------------------
M = namedtuple("M", "name category unit dimension organic supplier location prefix rop order_qty lead_days cost shelf_days")
MATERIALS = {
    "ceremonial_leaf": M("Ceremonial Matcha Leaf", "Tea", "kg", "mass", True, "Uji Tea Gardens", "Cold Storage A", "CL", 50000, 40000, 21, 0.062, 365),
    "culinary_leaf":   M("Culinary Matcha Leaf", "Tea", "kg", "mass", False, "Nishio Farms", "Cold Storage B", "CU", 160000, 200000, 14, 0.024, 365),
    "hojicha_leaf":    M("Hojicha Roasted Leaf", "Tea", "kg", "mass", False, "Kyoto Roasters", "Cold Storage B", "HJ", 32000, 30000, 21, 0.030, 365),
    "cane_sugar":      M("Cane Sugar", "Ingredient", "kg", "mass", False, "Pacific Sugar Co.", "Dry Storage", "SG", 60000, 150000, 5, 0.003, 730),
    "tin_30g":         M("30g Tin", "Packaging", "each", "count", False, "Cascade Packaging", "Shelf A1", "PK-TIN", 1200, 2000, 10, 0.45, None),
    "pouch_100g":      M("100g Pouch", "Packaging", "each", "count", False, "Cascade Packaging", "Shelf A2", "PK-P100", 1600, 2500, 10, 0.30, None),
    "pouch_200g":      M("200g Pouch", "Packaging", "each", "count", False, "Cascade Packaging", "Shelf A2", "PK-P200", 700, 1500, 10, 0.35, None),
    "bulk_bag_1kg":    M("1kg Bulk Bag", "Packaging", "each", "count", False, "Cascade Packaging", "Shelf A3", "PK-BLK", 40, 150, 10, 0.90, None),
    "tin_label":       M("Tin Label", "Packaging", "each", "count", False, "Evergreen Print Co.", "Shelf B1", "LBL-TIN", 1000, 3000, 7, 0.08, None),
    "pouch_label":     M("Pouch Label", "Packaging", "each", "count", False, "Evergreen Print Co.", "Shelf B1", "LBL-PCH", 2200, 5000, 7, 0.08, None),
}
mat = {key: add_raw_material(m.name, m.category, m.unit, reorder_level=m.rop, is_edible=(m.category != "Packaging"),
                             is_organic=m.organic, dimension=m.dimension)
       for key, m in MATERIALS.items()}
assert all(isinstance(mid, int) for mid in mat.values()), mat
names = {key: m.name for key, m in MATERIALS.items()} | {"latte_mix": "Matcha Latte Mix"}
lot_seq = {key: 0 for key in MATERIALS}


def receive(key, qty, day, expiry=None, cost=None):
    m = MATERIALS[key]
    if cost is None:  # ~7% drift over the period, +12% ceremonial price rise in the last third
        progress = (day - START).days / DAYS
        cost = round(m.cost * (1 + 0.07 * progress) * rng.uniform(0.97, 1.03)
                     * (1.12 if key == "ceremonial_leaf" and progress >= 0.65 else 1), 4)
    if expiry is None and m.shelf_days:
        expiry = ds(day + timedelta(days=m.shelf_days))
    lot_seq[key] += 1
    receive_lot(mat[key], f"{m.prefix}-{2600 + lot_seq[key]}", qty, ds(day), expiry_date=expiry,
                supplier=m.supplier, location=m.location, cost_per_unit=cost)


for key, m in MATERIALS.items():
    receive(key, m.order_qty, START)  # opening stock

# ---------------------------------------------------------------------------
# Recipes: product -> (batch_type, product_unit, product_dimension, [(material key, qty per unit, unit)])
# ---------------------------------------------------------------------------
MIX, LATTE = "Matcha Latte Mix", "Matcha Latte 200g Pouch"
RECIPES = {
    "Ceremonial Matcha 30g Tin": ("finished", "each", "count", [("ceremonial_leaf", 30, "g"), ("tin_30g", 1, "each"), ("tin_label", 1, "each")]),
    "Culinary Matcha 100g Pouch": ("finished", "each", "count", [("culinary_leaf", 100, "g"), ("pouch_100g", 1, "each"), ("pouch_label", 1, "each")]),
    "Culinary Matcha 1kg Bulk Bag": ("finished", "each", "count", [("culinary_leaf", 1000, "g"), ("bulk_bag_1kg", 1, "each"), ("pouch_label", 1, "each")]),
    "Hojicha 100g Pouch": ("finished", "each", "count", [("hojicha_leaf", 100, "g"), ("pouch_100g", 1, "each"), ("pouch_label", 1, "each")]),
    MIX: ("mix", "g", "mass", [("culinary_leaf", 0.3, "g"), ("cane_sugar", 0.7, "g")]),
    LATTE: ("finished", "each", "count", [("latte_mix", 200, "g"), ("pouch_200g", 1, "each"), ("pouch_label", 1, "each")]),
}


def add(product):
    batch_type, unit, dimension, parts = RECIPES[product]
    add_recipe(product, [{"material_name": names[k], "quantity_needed": q, "unit": u} for k, q, u in parts],
               product_unit=unit, product_dimension=dimension, batch_type=batch_type)


def recipe(product):
    return [(mat[k], q) for k, q, _ in RECIPES[product][3]]


def max_producible(product):
    return min(int(available(mid) / per + 1e-9) for mid, per in recipe(product))


def fifo_lot_selections(product, quantity):
    """Oldest-lot-first {material_id: [{'lot_id', 'qty'}]} for add_to_batches — what the UI auto-fills."""
    selections = {}
    for material_id, per in recipe(product):
        needed, picks = per * quantity, []
        for _, row in get_lots_for_material(material_id).iterrows():
            if needed <= 1e-9:
                break
            take = min(float(row["quantity"]), needed)
            picks.append({"lot_id": int(row["lot_id"]), "qty": take})
            needed -= take
        selections[material_id] = picks
    return selections


finished = {}  # product -> deque of [batch_id, units not yet shipped], oldest first
batch_no = 0


def make_batch(product, qty, day):
    global batch_no
    batch_no += 1
    is_mix = product == MIX
    batch_id = add_to_batches(product, qty, batch_number=f"B-{batch_no:04d}", batch_type=RECIPES[product][0],
                              deduct_resources=True, lot_selections=fifo_lot_selections(product, qty),
                              expiration_date=None if is_mix else ds(day + timedelta(days=365)))
    assert batch_id is not None, f"add_to_batches failed: {product} x{qty} on {ds(day)}"
    stamp = f"{ds(day)} {rng.randint(9, 15):02d}:{rng.choice((0, 15, 30, 45)):02d}:00"
    sql("UPDATE batches SET date_completed = %s WHERE batch_id = %s", (stamp, batch_id))
    if is_mix:
        sql("UPDATE raw_material_lots SET received_date = %s "
            "WHERE lot_id = (SELECT mix_lot_id FROM batches WHERE batch_id = %s)", (stamp, batch_id))
    else:
        finished.setdefault(product, deque()).append([batch_id, qty])


for product in RECIPES:
    if product != LATTE:
        add(product)
make_batch(MIX, 40000, START)  # creates the house-made "Matcha Latte Mix" material the latte recipe needs
mat["latte_mix"] = get_material_id(MIX)
add(LATTE)

# ---------------------------------------------------------------------------
# Demand
# ---------------------------------------------------------------------------
def demand_mult(product, day):
    if product == LATTE:
        return 1 + 0.6 * (day - START).days / DAYS  # latte demand climbs into fall
    if product == "Ceremonial Matcha 30g Tin" and (TODAY - day).days <= 35:
        return 1.5  # holiday gifting
    return 1.0


# product -> (production weekdays [Mon=0], base units per batch, first active day)
PRODUCTION = {
    "Ceremonial Matcha 30g Tin": ((0, 2), 150, 0),
    "Culinary Matcha 100g Pouch": ((1, 3), 170, 0),
    "Culinary Matcha 1kg Bulk Bag": ((0,), 12, 0),
    "Hojicha 100g Pouch": ((2,), 80, 60),
    LATTE: ((1, 3), 100, 0),
}
MIX_TARGET = 45000  # make a 40kg mix batch on Mon/Thu when house-made mix stock is below this

# (buyer, destination, category, carrier, ship weekdays, probability, {product: base units})
BUYERS = [
    ("Verdant Leaf Cafe", "Portland, OR", "Wholesale", "UPS", (4,), 1.0,
     {"Ceremonial Matcha 30g Tin": 60, LATTE: 30}),
    ("Market & Rye", "Seattle, WA", "Wholesale", "FedEx Freight", (1,), 0.5,
     {"Culinary Matcha 100g Pouch": 120, "Hojicha 100g Pouch": 40}),
    ("Golden Hour Bakery Co.", "San Francisco, CA", "Wholesale", "FedEx Freight", (4,), 0.6,
     {"Culinary Matcha 1kg Bulk Bag": 15}),
    ("Northline Grocers", "Denver, CO", "Retail Distribution", "UPS Freight", (1,), 1.0,
     {"Culinary Matcha 100g Pouch": 150, "Ceremonial Matcha 30g Tin": 80, LATTE: 60}),
    ("botaniks.com Online Orders", "Various (DTC)", "Direct-to-Consumer", "USPS", (1, 4), 1.0,
     {"Ceremonial Matcha 30g Tin": 50, "Culinary Matcha 100g Pouch": 40, LATTE: 40, "Hojicha 100g Pouch": 20}),
    ("Harbor Street Roasters", "Boston, MA", "Wholesale", "UPS", (4,), 0.4,
     {LATTE: 50, "Culinary Matcha 1kg Bulk Bag": 5}),
]

# ---------------------------------------------------------------------------
# Simulation: arrivals -> reorders -> production -> shipments, one day at a time
# ---------------------------------------------------------------------------
pending = []  # open purchase orders: (arrival day, material key, qty)
short = []    # production runs limited by stock

for offset in range(DAYS + 1):
    day = START + timedelta(days=offset)
    weekday = day.weekday()

    for order in [o for o in pending if o[0] == day]:
        receive(order[1], order[2], day)
        pending.remove(order)

    for key, m in MATERIALS.items():
        if available(mat[key]) + sum(o[2] for o in pending if o[1] == key) <= m.rop:
            pending.append((day + timedelta(days=m.lead_days + rng.randint(-2, 3)), key, m.order_qty))

    if weekday >= 5:
        continue  # no production or shipping on weekends

    if weekday in (0, 3) and available(mat["latte_mix"]) < MIX_TARGET:
        qty = min(40000, max_producible(MIX))
        if qty > 0:
            make_batch(MIX, qty, day)

    for product, (weekdays, base, first_day) in PRODUCTION.items():
        if weekday not in weekdays or offset < first_day:
            continue
        planned = round(base * demand_mult(product, day) * rng.uniform(0.8, 1.2))
        qty = min(planned, max_producible(product))
        if qty < planned:
            short.append(f"{ds(day)} {product}: planned {planned}, made {qty}")
        if qty > 0:
            make_batch(product, qty, day)

    for buyer, dest, category, carrier, weekdays, prob, wants in BUYERS:
        if weekday not in weekdays or rng.random() > prob:
            continue
        lines = {}
        for product, base in wants.items():
            need = round(base * demand_mult(product, day) * rng.uniform(0.7, 1.3))
            queue = finished.get(product, deque())
            while need > 0 and queue:
                take = min(need, queue[0][1])
                lines[queue[0][0]] = lines.get(queue[0][0], 0) + take
                queue[0][1] -= take
                need -= take
                if queue[0][1] <= 0:
                    queue.popleft()
        if lines:
            create_shipment(lines, destination=dest, category=category, date_shipped=ds(day),
                            buyer_name=buyer, carrier=carrier)

# Planted expiry signal: short-dated discount lots, received late so FIFO leaves them untouched
receive("culinary_leaf", 8000, TODAY - timedelta(days=10), expiry=ds(TODAY + timedelta(days=21)), cost=0.017)
receive("hojicha_leaf", 4000, TODAY - timedelta(days=20), expiry=ds(TODAY + timedelta(days=45)), cost=0.022)

# ---------------------------------------------------------------------------
# Self-check + summary
# ---------------------------------------------------------------------------
assert sql("SELECT COUNT(*) FROM raw_material_lots WHERE quantity < 0", write=False)[0][0] == 0, "negative lot"
assert sql("SELECT COUNT(*) FROM batches WHERE date_completed >= %s", (ds(TODAY + timedelta(days=1)),),
           write=False)[0][0] == 0, "batch not backdated"
assert sql("SELECT COUNT(*) FROM batches b JOIN raw_material_lots l ON l.lot_id = b.mix_lot_id "
           "WHERE l.received_date <> b.date_completed", write=False)[0][0] == 0, "mix lot not backdated"

lots, batches, shipments = sql("SELECT (SELECT COUNT(*) FROM raw_material_lots), (SELECT COUNT(*) FROM batches), "
                               "(SELECT COUNT(*) FROM shipments)", write=False)[0]
print(f"\nAnalytics database ready: {_DB_PATH}")
print(f"  {ds(START)} -> {ds(TODAY)} (seed {SEED}): {lots} lots, {batches} batches, {shipments} shipments")
print(f"  {len(short)} production runs limited by stock" + "".join(f"\n    {s}" for s in short))
print("  Below reorder level now:")
for key, m in MATERIALS.items():
    if available(mat[key]) <= m.rop:
        print(f"    {m.name}: {available(mat[key]):,.0f} (reorder at {m.rop:,})")
