import json
import os
import sqlite3

CATEGORIAS_POR_ID = {
    15: "Alimentos",
    143: "Alimentos",
    51: "Aseo y Limpieza",
    145: "Alimentos",
    12: "Alimentos",
    23: "Cárnicos y Embutidos",
    84: "Alimentos",
    137: "Hogar y Empaque",
    100: "Ferretería y Eléctrico",
    102: "Alimentos",
    87: "Cárnicos y Embutidos",
    139: "Cárnicos y Embutidos",
    109: "Cárnicos y Embutidos",
    30: "Dulces y Galletas",
    17: "Alimentos",
    103: "Cárnicos y Embutidos",
    50: "Aseo y Limpieza",
    119: "Aseo y Limpieza",
    10: "Aseo y Limpieza",
    5: "Ferretería y Eléctrico",
    3: "Ferretería y Eléctrico",
    2: "Ferretería y Eléctrico",
    7: "Ferretería y Eléctrico",
    29: "Aseo y Limpieza",
    106: "Alimentos",
    107: "Dulces y Galletas",
    9: "Dulces y Galletas",
    113: "Dulces y Galletas",
    27: "Dulces y Galletas",
    21: "Dulces y Galletas",
    86: "Alimentos",
    142: "Alimentos",
    134: "Aseo y Limpieza",
    24: "Cárnicos y Embutidos",
    146: "Cárnicos y Embutidos",
    56: "Hogar y Empaque",
    138: "Hogar y Empaque",
    28: "Hogar y Empaque",
    148: "Aseo y Limpieza",
    147: "Aseo y Limpieza",
    115: "Condimentos",
    114: "Cárnicos y Embutidos",
    11: "Alimentos",
    52: "Aseo y Limpieza",
    112: "Alimentos",
    128: "Alimentos",
    140: "Alimentos",
    129: "Aseo y Limpieza",
    123: "Cárnicos y Embutidos",
    1: "Ferretería y Eléctrico",
    144: "Cárnicos y Embutidos",
    8: "Ferretería y Eléctrico",
    4: "Ferretería y Eléctrico",
    101: "Ferretería y Eléctrico",
    125: "Condimentos",
    55: "Condimentos",
    126: "Condimentos",
    135: "Alimentos",
    48: "Aseo y Limpieza",
    127: "Aseo y Limpieza",
    6: "Ferretería y Eléctrico",
}


def localizar_db(base_dir):
    for ruta in [
        os.path.join(base_dir, "instance", "sumix.db"),
        os.path.join(base_dir, "sumix.db"),
    ]:
        if os.path.exists(ruta):
            return ruta
    return None


def actualizar():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    db_path = localizar_db(base_dir)

    if not db_path:
        print("ERROR: No se encontró 'sumix.db' en instance/ ni en la raíz.")
        return

    print(f"Conectando a: {db_path}")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    try:
        cursor.execute("PRAGMA table_info(productos)")
        columnas = {fila[1] for fila in cursor.fetchall()}
        if "categoria" not in columnas:
            print("ERROR: La columna 'categoria' no existe en 'productos'. Ejecuta primero la migración.")
            return

        actualizados = 0
        for prod_id, categoria in CATEGORIAS_POR_ID.items():
            cursor.execute(
                "UPDATE productos SET categoria = ? WHERE id = ?",
                (categoria, prod_id),
            )
            actualizados += cursor.rowcount

        conn.commit()
        print(f"Listo: {actualizados} productos actualizados en la base de datos.")

        # Opcional: si existe un productos.json junto al script, actualiza su campo 'categoria'
        json_path = os.path.join(base_dir, "productos.json")
        if os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as f:
                items = json.load(f)
            if isinstance(items, list):
                for item in items:
                    pid = item.get("id")
                    if pid in CATEGORIAS_POR_ID:
                        item["categoria"] = CATEGORIAS_POR_ID[pid]
                with open(json_path, "w", encoding="utf-8") as f:
                    json.dump(items, f, ensure_ascii=False, indent=2)
                print("También se actualizó 'productos.json'.")

    except Exception as e:
        conn.rollback()
        print(f"ERROR al actualizar categorías: {e}")
    finally:
        conn.close()


if __name__ == "__main__":
    actualizar()