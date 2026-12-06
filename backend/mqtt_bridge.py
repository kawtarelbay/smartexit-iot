"""Pont MQTT : s'abonne aux topics du groupe et transmet au Backend.

    smartexit/sensors/zone/<Z>     Membre 1  -> backend     (donnees capteurs)
    smartexit/engine/routes/<p>    Membre 2  -> backend     (itineraires calcules)
    smartexit/scenario             Membre 4  -> tous        (lancement d'un scenario)
    smartexit/state                backend   -> Membres 2,4 (etat agrege, retained)
    smartexit/alerts               backend   -> Membre 4 + agents
"""
import json
import logging
import ssl
import threading

import paho.mqtt.client as mqtt

import config

log = logging.getLogger("smartexit.mqtt")


class MqttBridge:
    def __init__(self, backend=None):
        self.backend = backend
        self.connected = threading.Event()
        self.stats = {"recus": 0, "rejetes": 0, "publies": 0}
        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=config.MQTT_CLIENT_ID)
        if config.MQTT_USER:
            self.client.username_pw_set(config.MQTT_USER, config.MQTT_PASSWORD)
        if config.MQTT_TLS:
            self.client.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        # Si l'API s'arrete brutalement, le broker previent tout le monde
        self.client.will_set("smartexit/backend/status", json.dumps({"online": False}), qos=1, retain=True)
        self.client.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client.on_connect = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.message_callback_add(config.TOPICS["snapshot"], self._on_snapshot)
        self.client.message_callback_add(config.TOPICS["sensors"], self._on_sensor)
        self.client.message_callback_add(config.TOPICS["routes"], self._on_route)
        self.client.message_callback_add(config.TOPICS["scenario"], self._on_scenario)

    # -- cycle de vie -------------------------------------------------------------
    def start(self):
        log.info("Connexion au broker %s:%s (TLS=%s)", config.MQTT_HOST, config.MQTT_PORT, config.MQTT_TLS)
        self.client.connect_async(config.MQTT_HOST, config.MQTT_PORT, keepalive=30)
        self.client.loop_start()

    def stop(self):
        if self.connected.is_set():
            self.client.publish("smartexit/backend/status", json.dumps({"online": False}), qos=1, retain=True)
        self.client.loop_stop()
        self.client.disconnect()

    def publish(self, topic: str, payload: dict, retain: bool = False):
        info = self.client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1, retain=retain)
        if info.rc == mqtt.MQTT_ERR_SUCCESS:
            self.stats["publies"] += 1
        return info

    # -- callbacks ----------------------------------------------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connexion refusee par le broker : %s", reason_code)
            return
        log.info("Connecte au broker MQTT")
        for key in ("snapshot", "sensors", "routes", "scenario"):
            client.subscribe(config.TOPICS[key], qos=1)
        client.publish("smartexit/backend/status", json.dumps({"online": True}), qos=1, retain=True)
        self.connected.set()

    def _on_disconnect(self, client, userdata, flags, reason_code, properties):
        self.connected.clear()
        log.warning("Deconnecte du broker (%s) - reconnexion automatique", reason_code)

    @staticmethod
    def _decode(msg):
        return json.loads(msg.payload.decode("utf-8"))

    def _safe(self, fn, msg):
        self.stats["recus"] += 1
        try:
            return fn(self._decode(msg))
        except (ValueError, KeyError, TypeError) as e:  # JSON invalide ou message hors contrat
            self.stats["rejetes"] += 1
            log.warning("Message rejete sur %s : %s | payload=%r", msg.topic, e, msg.payload[:200])

    def _on_snapshot(self, client, userdata, msg):
        self._safe(self.backend.traiter_snapshot, msg)

    def _on_sensor(self, client, userdata, msg):
        zone = msg.topic.rsplit("/", 1)[-1]
        self._safe(lambda d: self.backend.traiter_capteur(d, zone_topic=zone), msg)

    def _on_route(self, client, userdata, msg):
        profil = msg.topic.rsplit("/", 1)[-1]
        self._safe(lambda d: self.backend.traiter_itineraire(d, profil_topic=profil), msg)

    def _on_scenario(self, client, userdata, msg):
        self._safe(lambda d: self.backend.demarrer_scenario(d["scenario"], run_id=d.get("run_id"), publier=False), msg)
