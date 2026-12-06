"""
SmartExit - engine_service.py (Membre 2)

Branche le moteur sur MQTT :
  lit      smartexit/state                      (publie par le backend, Membre 3)
  publie   smartexit/engine/routes/standard     itineraires standard + flux_standard
           smartexit/engine/routes/pmr          itineraires PMR      + flux_standard
           smartexit/signs/<A-D>                fleche a afficher pour chaque zone

Lancer :  python engine_service.py
Options : --host localhost --port 1883 --alpha 100 --sortie-pmr-non-exigee
"""
import argparse
import json
import logging
import time
from pathlib import Path

import paho.mqtt.client as mqtt

from engine import ALPHA_DEFAUT, Moteur

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("engine_service")

BASE = Path(__file__).resolve().parent
TOPICS = {"state": "smartexit/state", "routes_prefix": "smartexit/engine/routes/",
          "signs_prefix": "smartexit/signs/"}
cfg_backend = BASE / "backend_config.json"
if cfg_backend.exists():
    with open(cfg_backend, encoding="utf-8") as f:
        t = json.load(f)["topics"]
    TOPICS = {"state": t["state"], "routes_prefix": t["routes_prefix"], "signs_prefix": "smartexit/signs/"}


def construire_messages(moteur: Moteur, etat: dict):
    res = moteur.calculer_tout(etat)
    messages = {}
    for profil in ("standard", "pmr"):
        messages[TOPICS["routes_prefix"] + profil] = {
            "tick": etat.get("tick"), "timestamp": etat.get("timestamp"),
            "itineraires": [i for i in res["itineraires"] if i["profil"] == profil],
            "flux_standard": res["flux_standard"],     # present dans les deux messages : le backend s'en sert
            "flux_pmr": res["flux_pmr"],
            "non_assignes": res["non_assignes"],
            "temps_evacuation_s": res["temps_evacuation_s"],
        }
    for z in sorted(moteur.zones):
        std = next(i for i in res["itineraires"] if i["zone_depart"] == z and i["profil"] == "standard")
        pmr = next(i for i in res["itineraires"] if i["zone_depart"] == z and i["profil"] == "pmr")
        messages[TOPICS["signs_prefix"] + z] = {
            "zone": z,
            "standard": {"sortie": std["sortie"], "fleche": f"-> {std['sortie']}" if std["sortie"] else "STOP"},
            "pmr": {"sortie": pmr["sortie"], "fleche": f"-> {pmr['sortie']}" if pmr["sortie"] else "STOP"},
        }
    return messages


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--alpha", type=float, default=ALPHA_DEFAUT)
    ap.add_argument("--sortie-pmr-non-exigee", action="store_true",
                    help="un itineraire PMR peut finir sur une sortie non marquee accessible")
    args = ap.parse_args()

    moteur = Moteur(alpha=args.alpha, exiger_sortie_accessible=not args.sortie_pmr_non_exigee)

    def on_connect(client, userdata, flags, reason_code, properties=None):
        log.info("MQTT connecte (%s), abonnement a %s", reason_code, TOPICS["state"])
        client.subscribe(TOPICS["state"], qos=1)

    def on_message(client, userdata, msg):
        try:
            etat = json.loads(msg.payload)
            if not etat.get("zones"):
                return
            for topic, payload in construire_messages(moteur, etat).items():
                client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1)
            log.info("itineraires publies (tick %s)", etat.get("tick"))
        except Exception:
            log.exception("erreur pendant le calcul des itineraires")

    try:
        client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="smartexit-engine")
    except AttributeError:
        client = mqtt.Client(client_id="smartexit-engine")
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(args.host, args.port, keepalive=60)
    client.loop_start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        client.loop_stop()


if __name__ == "__main__":
    main()
