"""Faux capteurs pour tester le backend SEUL, sans attendre le simulator.py du Membre 1.

    python fake_sensors.py --scenario 2         # la tribune Est (C) se remplit jusqu'a > 85 %
    python fake_sensors.py --scenario 3 --s3    # la sortie S3 (accessible PMR) passe a blocked

Publie le format VALIDE (fiche technique, section 6) sur smartexit/sensors/snapshot :
un message = tout le stade, toutes les 5 secondes simulees.
"""
import argparse
import json
import random
import time
import uuid
from datetime import datetime, timedelta, timezone

import paho.mqtt.client as mqtt

import config

CFG = config.load_graph()
BASE = {"A": (8000, 100), "B": (7500, 120), "C": (7000, 90), "D": (6500, 110)}  # (personnes, PMR) ~45 %


def snapshot(scenario: int, t: int, bloquer_s3: bool, t0: datetime) -> dict:
    zones = []
    for z, (n, pmr) in BASE.items():
        cap = CFG["zones"][z]["capacite"]
        count = n + random.randint(-150, 150)
        if scenario == 2 and z == "C":
            count = min(cap, 7000 + 900 * t)          # 85 % atteint vers t = 8
        if scenario == 4 and z in ("A", "C"):
            count = min(cap, n + 1000 * t)
        zones.append({"zone_id": z, "count": count, "pmr_count": min(pmr, count),
                      "entries": random.randint(0, 60), "exits": random.randint(0, 60)})
    statut = {"S1": "available", "S2": "available", "S3": "available"}
    if scenario == 3 and t >= 3:
        statut["S3" if bloquer_s3 else "S1"] = "blocked"
    if scenario == 4 and t >= 3:
        statut["S1"] = statut["S2"] = "congested"
    return {"timestamp": (t0 + timedelta(seconds=5 * t)).isoformat(timespec="seconds"),
            "tick": t, "scenario": str(scenario), "zones": zones, "exits_status": statut}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--scenario", type=int, default=1, choices=[1, 2, 3, 4])
    p.add_argument("--steps", type=int, default=12)
    p.add_argument("--interval", type=float, default=1.0, help="secondes reelles entre deux snapshots")
    p.add_argument("--s3", action="store_true", help="scenario 3 : bloquer S3 (accessible PMR) au lieu de S1")
    a = p.parse_args()

    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"fake-sensors-{uuid.uuid4().hex[:4]}")
    if config.MQTT_USER:
        c.username_pw_set(config.MQTT_USER, config.MQTT_PASSWORD)
    if config.MQTT_TLS:
        c.tls_set()
    c.connect(config.MQTT_HOST, config.MQTT_PORT)
    c.loop_start()

    c.publish("smartexit/scenario", json.dumps({"scenario": str(a.scenario), "run_id": uuid.uuid4().hex[:8]}),
              qos=1).wait_for_publish()
    time.sleep(0.5)
    t0 = datetime(2030, 6, 1, 18, 0, tzinfo=timezone.utc)
    for t in range(a.steps):
        msg = snapshot(a.scenario, t, a.s3, t0)
        c.publish("smartexit/sensors/snapshot", json.dumps(msg), qos=1).wait_for_publish()
        print(f"t={t:>2}", {z["zone_id"]: z["count"] for z in msg["zones"]}, msg["exits_status"])
        time.sleep(a.interval)
    c.loop_stop()
    c.disconnect()


if __name__ == "__main__":
    main()
