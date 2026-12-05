import json
import sqlite3
from pathlib import Path

DB_PATH = r"C:\Sumix\instance\sumix.db"
OUT_JSON = "bd_limpia.json"


def exportar_sqlite(db_path: str, out_json: str) -> None:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    # Obtener tablas (excluyendo tablas internas de SQLite)
    tablas = [
        row["name"]
        for row in cur.execute(
            """
            SELECT name FROM sqlite_master
            WHERE type = 'table' AND name NOT LIKE 'sqlite_%'
            ORDER BY name
            """
        ).fetchall()
    ]

    resultado = {
        "base_datos": str(Path(db_path).resolve()),
        "total_tablas": len(tablas),
        "esquema_sql": {},
        "datos": {},
    }

    for tabla in tablas:
        # Guardar el CREATE TABLE exacto
        sql_row = cur.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?",
            (tabla,),
        ).fetchone()
        resultado["esquema_sql"][tabla] = sql_row["sql"] if sql_row else None

        # Leer filas como diccionarios limpios
        filas = cur.execute(f'SELECT * FROM "{tabla}"').fetchall()
        datos_tabla = []
        for fila in filas:
            fila_dict = {}
            for col in fila.keys():
                val = fila[col]
                # Si algún campo es bytes/BLOB, evitar error de serialización JSON
                if isinstance(val, bytes):
                    fila_dict[col] = f"<BLOB:{len(val)}_bytes>"
                else:
                    fila_dict[col] = val
            datos_tabla.append(fila_dict)

        resultado["datos"][tabla] = datos_tabla

    conn.close()

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(resultado, f, ensure_ascii=False, indent=2)

    print(f"Listo. Exportadas {len(tablas)} tablas a '{out_json}'.")


if __name__ == "__main__":
    exportar_sqlite(DB_PATH, OUT_JSON)