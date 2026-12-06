"""Base de logs SQLite : historique des densites, sorties, itineraires et alertes.

C'est la memoire du systeme : le Membre 5 s'en sert pour le benchmark
(occupation max, nombre d'alertes, delai de la premiere alerte...).
"""
import csv
import io
import json
import sqlite3
import threading
from typing import Optional
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sensor_readings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    ts_sim TEXT,
    scenario TEXT,
    zone TEXT NOT NULL,
    count INTEGER NOT NULL,
    pmr_count INTEGER NOT NULL,
    in_count INTEGER,
    out_count INTEGER,
    capacite INTEGER NOT NULL,
    occupation REAL NOT NULL,
    etat TEXT NOT NULL,
    raw TEXT
);
CREATE TABLE IF NOT EXISTS exit_status (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    scenario TEXT,
    sortie TEXT NOT NULL,
    statut TEXT NOT NULL,
    source TEXT
);
CREATE TABLE IF NOT EXISTS routes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    scenario TEXT,
    zone_depart TEXT,
    profil TEXT,
    chemin TEXT,
    sortie TEXT,
    temps_s REAL,
    raw TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    scenario TEXT,
    type TEXT NOT NULL,
    severite TEXT NOT NULL,
    cible TEXT NOT NULL,
    message TEXT NOT NULL,
    pmr INTEGER NOT NULL DEFAULT 0,
    acquittee INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS scenarios (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    nom TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_readings_zone_ts ON sensor_readings(zone, ts);
CREATE INDEX IF NOT EXISTS idx_alerts_ts ON alerts(ts);
"""

TABLES = ("sensor_readings", "exit_status", "routes", "alerts", "scenarios")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


class Storage:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        # Une seule connexion partagee entre le thread MQTT et FastAPI, protegee par un verrou.
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    # -- ecriture ---------------------------------------------------------------
    def _insert(self, table: str, row: dict) -> int:
        cols = ", ".join(row)
        marks = ", ".join("?" for _ in row)
        with self._lock:
            cur = self._conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})", tuple(row.values()))
            self._conn.commit()
            return cur.lastrowid

    def add_reading(self, **row) -> int:
        row.setdefault("ts", now_iso())
        if isinstance(row.get("raw"), dict):
            row["raw"] = json.dumps(row["raw"], ensure_ascii=False)
        return self._insert("sensor_readings", row)

    def add_exit_status(self, **row) -> int:
        row.setdefault("ts", now_iso())
        return self._insert("exit_status", row)

    def add_route(self, **row) -> int:
        row.setdefault("ts", now_iso())
        for k in ("chemin", "raw"):
            if not isinstance(row.get(k), (str, type(None))):
                row[k] = json.dumps(row[k], ensure_ascii=False)
        return self._insert("routes", row)

    def add_alert(self, **row) -> int:
        row.setdefault("ts", now_iso())
        row["pmr"] = int(bool(row.get("pmr", False)))
        return self._insert("alerts", row)

    def add_scenario(self, nom: str) -> int:
        return self._insert("scenarios", {"ts": now_iso(), "nom": nom})

    def ack_alert(self, alert_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute("UPDATE alerts SET acquittee = 1 WHERE id = ?", (alert_id,))
            self._conn.commit()
            return cur.rowcount > 0

    # -- lecture ----------------------------------------------------------------
    def query(self, sql: str, params: tuple = ()) -> list:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def zone_history(self, zone: str, limit: int = 100, scenario: Optional[str] = None) -> list:
        sql = "SELECT * FROM sensor_readings WHERE zone = ?"
        params: list = [zone]
        if scenario:
            sql += " AND scenario = ?"
            params.append(scenario)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return self.query(sql, tuple(params))[::-1]  # ordre chronologique

    def list_alerts(self, limit: int = 50, severite: Optional[str] = None,
                    non_acquittees: bool = False, scenario: Optional[str] = None) -> list:
        sql, params = "SELECT * FROM alerts WHERE 1=1", []
        if severite:
            sql += " AND severite = ?"
            params.append(severite)
        if non_acquittees:
            sql += " AND acquittee = 0"
        if scenario:
            sql += " AND scenario = ?"
            params.append(scenario)
        sql += " ORDER BY id DESC LIMIT ?"
        params.append(limit)
        return self.query(sql, tuple(params))

    def latest_routes(self) -> list:
        return self.query(
            "SELECT r.* FROM routes r JOIN (SELECT zone_depart, profil, MAX(id) AS mid FROM routes "
            "GROUP BY zone_depart, profil) m ON r.id = m.mid ORDER BY r.zone_depart, r.profil"
        )

    def stats(self, scenario: Optional[str] = None) -> dict:
        """Indicateurs utiles au benchmark du Membre 5."""
        where, params = ("WHERE scenario = ?", (scenario,)) if scenario else ("", ())
        zones = self.query(
            f"SELECT zone, MAX(occupation) AS occupation_max, MAX(count) AS effectif_max, "
            f"MAX(pmr_count) AS pmr_max, COUNT(*) AS nb_mesures FROM sensor_readings {where} GROUP BY zone",
            params,
        )
        alertes = self.query(
            f"SELECT severite, COUNT(*) AS nb FROM alerts {where} GROUP BY severite", params
        )
        bornes = self.query(
            f"SELECT MIN(ts) AS debut FROM sensor_readings {where}", params
        )[0]
        premiere = self.query(
            f"SELECT MIN(ts) AS ts FROM alerts {where + (' AND' if where else 'WHERE')} severite = 'critique'",
            params,
        )[0]
        delai = None
        if bornes["debut"] and premiere["ts"]:
            delai = (datetime.fromisoformat(premiere["ts"]) - datetime.fromisoformat(bornes["debut"])).total_seconds()
        return {
            "scenario": scenario,
            "zones": zones,
            "alertes_par_severite": {a["severite"]: a["nb"] for a in alertes},
            "delai_premiere_alerte_critique_s": delai,
        }

    def export_csv(self, table: str) -> str:
        if table not in TABLES:
            raise ValueError(f"Table inconnue : {table}")
        rows = self.query(f"SELECT * FROM {table} ORDER BY id")
        buf = io.StringIO()
        if rows:
            writer = csv.DictWriter(buf, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
        return buf.getvalue()

    def reset(self):
        with self._lock:
            for t in TABLES:
                self._conn.execute(f"DELETE FROM {t}")
            self._conn.commit()

    def close(self):
        with self._lock:
            self._conn.close()
