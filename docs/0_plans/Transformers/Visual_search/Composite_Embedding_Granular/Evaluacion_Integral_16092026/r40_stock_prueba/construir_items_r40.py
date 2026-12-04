# construir_items_r40.py -- R-40: une el plan (talla -> cantidad) con los identificadores de inventario leidos de Shopify.
# En cada producto los inventoryItem de las tallas son consecutivos con paso 32768 (observado en los 4 bloques leidos),
# asi que se guarda el primero y se generan los demas EN EL ORDEN de las tallas de Shopify (= orden del plan).
# La correspondencia id -> (producto, talla) se COMPRUEBA despues contra Shopify (nodes) antes de escribir nada.
import json
STEP = 32768
plan = json.load(open("plan_stock_r40.json", encoding="utf-8"))
first = {}
for k in range(1, 5):
    first.update(json.load(open(f"ids_bloque{k}.json")))
assert set(first) == {p["handle"] for p in plan}, set(first) ^ {p["handle"] for p in plan}
items = []
for p in plan:
    for k, (size, qty) in enumerate(p["stock"].items()):
        items.append({"handle": p["handle"], "talla": size, "id": f"gid://shopify/InventoryItem/{first[p['handle']] + k * STEP}",
                      "antes": 0, "despues": qty})
json.dump(items, open("items_r40.json", "w"), ensure_ascii=False, indent=0)
print(len(items), "variantes |", sum(i["despues"] for i in items), "unidades |", sum(i["despues"] > 0 for i in items), "con stock")
