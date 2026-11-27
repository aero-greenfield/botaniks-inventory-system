# Botaniks Analytics Layer

Power BI reporting on top of the inventory system, built on seeded demo data only.

## Model

<!-- star-schema diagram: facts, dimensions, grain of each -->

## Measures

<!-- each DAX measure and what business question it answers -->

## Report pages

<!-- screenshots + the question each page answers -->

## Rebuild

```bash
python scripts/seed_demo_data.py
python analytics/export_views.py
```
Then open `botaniks.pbix` and refresh.

## Known limitations

- `raw_material_lots.quantity` is current stock, not received quantity, so receipts are derived
  (current + consumed). Manual count corrections would break this on production data.
