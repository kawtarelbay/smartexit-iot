"""Configuration centrale du backend SmartExit (Membre 3).

Toutes les valeurs reglables passent par des variables d'environnement,
pour basculer de Mosquitto local a HiveMQ Cloud sans toucher au code.
"""
import json
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent

# --- MQTT ------------------------------------------------------------------
MQTT_ENABLED = os.getenv("SMARTEXIT_MQTT", "1") == "1"
MQTT_HOST = os.getenv("MQTT_HOST", "localhost")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_USER = os.getenv("MQTT_USER") or None
MQTT_PASSWORD = os.getenv("MQTT_PASSWORD") or None
MQTT_TLS = os.getenv("MQTT_TLS", "0") == "1"  # HiveMQ Cloud : port 8883 + TLS
MQTT_CLIENT_ID = os.getenv("MQTT_CLIENT_ID", "smartexit-backend")

# --- Topics : le "plan d'adressage" commun du groupe -----------------------
TOPIC_ROOT = "smartexit"
TOPICS = {
    # Membre 1 (simulateur) -> backend : FORMAT VALIDE, tout le stade en un message
    "snapshot": f"{TOPIC_ROOT}/sensors/snapshot",
    # ESP32 Wokwi (une zone par message, format court du cahier des charges) ex: smartexit/sensors/zone/A
    "sensors": f"{TOPIC_ROOT}/sensors/zone/+",
    # Backend -> Membre 2 (moteur) et Membre 4 (dashboard) : etat agrege, retained
    "state": f"{TOPIC_ROOT}/state",
    # Membre 2 (moteur) -> backend + dashboard     ex: smartexit/engine/routes/pmr
    "routes": f"{TOPIC_ROOT}/engine/routes/+",
    # Membre 2 (moteur) -> panneaux dynamiques     ex: smartexit/signs/A
    "signs": f"{TOPIC_ROOT}/signs/+",
    # Backend -> dashboard + agents de securite
    "alerts": f"{TOPIC_ROOT}/alerts",
    # Dashboard -> simulateur : lancer un scenario (1..4)
    "scenario": f"{TOPIC_ROOT}/scenario",
}

# --- Stockage ----------------------------------------------------------------
DB_PATH = Path(os.getenv("SMARTEXIT_DB", BASE_DIR / "data" / "smartexit.db"))
CONFIG_PATH = Path(os.getenv("SMARTEXIT_CONFIG", BASE_DIR / "stadium_config.json"))
GRAPH_PATH = Path(os.getenv("SMARTEXIT_GRAPH", BASE_DIR / "stadium_graph.json"))


def load_graph(config_path: Path = CONFIG_PATH, graph_path: Path = GRAPH_PATH) -> dict:
    """Lit les 2 fichiers communs (fiche technique, section 7) :
    stadium_config.json (zones, capacites, seuils, sorties) + stadium_graph.json (couloirs).
    Personne ne redefinit ces valeurs dans son code.
    """
    with open(config_path, encoding="utf-8") as f:
        cfg = json.load(f)
    with open(graph_path, encoding="utf-8") as f:
        cfg["couloirs"] = json.load(f)["couloirs"]
    return cfg
