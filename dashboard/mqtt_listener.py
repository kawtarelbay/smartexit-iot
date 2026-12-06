
import json
import threading
import requests
import paho.mqtt.client as mqtt

DEFAULT_BROKER = "172.25.12.91"
DEFAULT_PORT = 1883
DEFAULT_API_URL = "http://172.25.12.91:8000/api/state"

mqtt_store = {
    "client": None,
    "connected": False,
    "error": None,
    "state": None,
    "alerts": [],
    "routes": {},
}

def fetch_initial_state(api_url: str = DEFAULT_API_URL):
    """Récupère l'état initial depuis l'API FastAPI au démarrage."""
    try:
        resp = requests.get(api_url, timeout=2)
        if resp.status_code == 200:
            mqtt_store["state"] = resp.json()
    except Exception:
        pass

def start_mqtt(broker: str = DEFAULT_BROKER, port: int = DEFAULT_PORT):
    """Démarre le client MQTT en arrière-plan (thread daemon)."""
    if mqtt_store["connected"] and mqtt_store["client"] is not None:
        return

    def on_connect(client, userdata, flags, reason_code, properties=None):
        if reason_code == 0:
            mqtt_store["connected"] = True
            mqtt_store["error"] = None
            client.subscribe("smartexit/state")
            client.subscribe("smartexit/alerts")
            client.subscribe("smartexit/engine/routes/#")
        else:
            mqtt_store["error"] = f"Échec connexion MQTT (code {reason_code})"

    def on_message(client, userdata, msg):
        topic = msg.topic
        try:
            payload = json.loads(msg.payload.decode("utf-8"))
        except Exception:
            payload = msg.payload.decode("utf-8")

        if topic == "smartexit/state":
            mqtt_store["state"] = payload

        elif topic == "smartexit/alerts":
            if isinstance(payload, list):
                mqtt_store["alerts"] = payload
            else:
                mqtt_store["alerts"].insert(0, payload)
                mqtt_store["alerts"] = mqtt_store["alerts"][:5]

        elif topic.startswith("smartexit/engine/routes/"):
            sub_key = topic.replace("smartexit/engine/routes/", "")
            mqtt_store["routes"][sub_key] = payload

    def run():
        try:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            client.on_connect = on_connect
            client.on_message = on_message
            mqtt_store["client"] = client
            client.connect(broker, port, keepalive=60)
            client.loop_forever()
        except Exception as e:
            mqtt_store["connected"] = False
            mqtt_store["error"] = f"Broker injoignable ({broker}:{port}) : {e}"

    fetch_initial_state()
    threading.Thread(target=run, daemon=True).start()

def publish_scenario(scenario_id: int):
    """Publie l'identifiant du scénario choisi sur smartexit/scenario."""
    client = mqtt_store.get("client")
    if client and mqtt_store["connected"]:
        payload = json.dumps({"scenario": scenario_id})
        client.publish("smartexit/scenario", payload)
        return True
    return False