"""Coeur du backend : valide, enregistre, evalue les alertes et republie l'etat.

Independant du transport : la meme logique sert aux messages MQTT
et aux requetes HTTP de l'API (POST /api/sensors).
"""
import threading
from typing import Optional
import uuid
from datetime import datetime

from alerts import AlertManager, calcul_occupation, etat_zone, normaliser_statut
from storage import Storage, now_iso


class Backend:
    def __init__(self, graph: dict, storage: Storage, publish=None):
        self.graph = graph
        self.storage = storage
        self.seuils = graph.get("seuils", {"orange": 60, "rouge": 85})
        self.alertes = AlertManager(graph)
        # publish(topic, payload_dict, retain=False) : branche par le pont MQTT
        self.publish = publish or (lambda topic, payload, retain=False: None)
        self.scenario = None
        self._run_id = None
        self._lock = threading.RLock()
        self._init_etat()

    def _init_etat(self):
        self.zones = {
            z: {"nom": d["nom"], "capacite": d["capacite"], "count": 0, "pmr_count": 0,
                "occupation": 0.0, "etat": "vert", "maj": None}
            for z, d in self.graph["zones"].items()
        }
        self.sorties = {
            s: {"nom": d["nom"], "capacite": d["capacite"], "accessible_pmr": d.get("accessible_pmr", False),
                "reserve_pmr": d.get("reserve_pmr", 0), "statut": "disponible", "maj": None}
            for s, d in self.graph["sorties"].items()
        }
        self.itineraires = {}

    # ------------------------------------------------------------------ capteurs
    def traiter_capteur(self, msg: dict, zone_topic: Optional[str] = None, ts_sim: Optional[str] = None) -> dict:
        """Message capteur du contrat commun :
        {"zone": "A", "count": 250, "pmr_count": 15, "in": 5, "out": 3, "exit_S1": "blocked"}
        """
        zone = str(msg.get("zone") or zone_topic or "").upper()
        if zone not in self.graph["zones"]:
            raise ValueError(f"Zone inconnue : {zone!r} (attendu : {sorted(self.graph['zones'])})")
        try:
            count = int(msg["count"])
            pmr = int(msg.get("pmr_count", 0))
        except (KeyError, TypeError, ValueError):
            raise ValueError("Champs 'count' (entier) obligatoire, 'pmr_count' entier")
        if count < 0 or pmr < 0:
            raise ValueError("count et pmr_count doivent etre >= 0")
        if pmr > count:
            raise ValueError(f"pmr_count ({pmr}) ne peut pas depasser count ({count})")

        capacite = self.graph["zones"][zone]["capacite"]
        occupation = calcul_occupation(count, capacite)
        etat = etat_zone(count, capacite, self.seuils)
        ts = now_iso()

        # Statuts de sortie embarques dans le message (cles exit_S1, exit_S2...)
        sorties = {}
        for cle, val in msg.items():
            if cle.lower().startswith("exit_"):
                sortie = cle[5:].upper()
                if sortie not in self.graph["sorties"]:
                    raise ValueError(f"Sortie inconnue : {sortie!r}")
                sorties[sortie] = normaliser_statut(val)

        with self._lock:
            self.storage.add_reading(ts=ts, ts_sim=ts_sim, scenario=self.scenario, zone=zone, count=count, pmr_count=pmr,
                                     in_count=msg.get("in"), out_count=msg.get("out"), capacite=capacite,
                                     occupation=occupation, etat=etat, raw=msg)
            self.zones[zone].update(count=count, pmr_count=pmr, occupation=occupation, etat=etat, maj=ts)
            nouvelles = self.alertes.evaluer_zone(zone, count, pmr, occupation, etat)

            for sortie, statut in sorties.items():
                self.storage.add_exit_status(ts=ts, scenario=self.scenario, sortie=sortie,
                                             statut=statut, source=f"zone_{zone}")
                self.sorties[sortie].update(statut=statut, maj=ts)
                nouvelles += self.alertes.evaluer_sortie(sortie, statut)

            emises = [self._emettre(a) for a in nouvelles]
            self.publier_etat()

        return {"zone": zone, "occupation": occupation, "etat": etat,
                "sorties": sorties, "alertes": emises}

    def traiter_snapshot(self, msg: dict) -> dict:
        """Format valide par le groupe (Membre 1) : un message = tout le stade a un instant t.
        {"timestamp": "...", "tick": 12, "zones": [{"zone_id": "A", "count": 250, "pmr_count": 15,
          "entries": 10, "exits": 5}, ...], "exits_status": {"S1": "available", "S2": "congested", "S3": "blocked"}}
        """
        # Validation complete AVANT d'enregistrer : un snapshot est accepte en entier ou rejete en entier
        ts_sim = msg.get("timestamp")
        try:
            if datetime.fromisoformat(str(ts_sim)).tzinfo is None:
                raise ValueError
        except ValueError:
            raise ValueError(f"'timestamp' doit etre ISO 8601 AVEC fuseau (ex. 2030-06-01T18:00:00+00:00), recu {ts_sim!r}")
        zones = msg.get("zones")
        if not isinstance(zones, list):
            raise ValueError("'zones' doit etre une liste")
        ids = sorted(str(z.get("zone_id", "")) for z in zones)
        if ids != sorted(self.graph["zones"]):
            raise ValueError(f"'zones' doit contenir exactement {sorted(self.graph['zones'])}, recu {ids}")
        statuts = msg.get("exits_status")
        if not isinstance(statuts, dict) or sorted(statuts) != sorted(self.graph["sorties"]):
            raise ValueError(f"'exits_status' doit contenir exactement {sorted(self.graph['sorties'])}")
        for s, v in statuts.items():
            if v not in ("available", "congested", "blocked"):
                raise ValueError(f"exits_status.{s} = {v!r} : valeurs autorisees available, congested, blocked")
        for z in zones:
            c, p = z.get("count"), z.get("pmr_count", 0)
            if not (isinstance(c, int) and isinstance(p, int)) or c < 0 or p < 0 or p > c:
                raise ValueError(f"Zone {z.get('zone_id')} : count et pmr_count entiers >= 0, pmr_count <= count")
            for k in ("entries", "exits"):
                if z.get(k) is not None and (not isinstance(z[k], int) or z[k] < 0):
                    raise ValueError(f"Zone {z.get('zone_id')} : '{k}' doit etre un entier >= 0")
        for s, v in statuts.items():
            if s.upper() not in self.graph["sorties"]:
                raise ValueError(f"Sortie inconnue : {s!r}")
            normaliser_statut(v)

        resultats = []
        with self._lock:
            for z in zones:
                resultats.append(self.traiter_capteur({
                    "zone": z["zone_id"], "count": z.get("count"), "pmr_count": z.get("pmr_count", 0),
                    "in": z.get("entries"), "out": z.get("exits"),
                }, ts_sim=ts_sim))
            alertes = [a for r in resultats for a in r["alertes"]]
            for s, v in statuts.items():
                alertes += self.traiter_sortie(s, v, source="snapshot")["alertes"]
        return {"timestamp": msg.get("timestamp"), "tick": msg.get("tick"),
                "zones": {r["zone"]: {"occupation": r["occupation"], "etat": r["etat"]} for r in resultats},
                "alertes": alertes}

    def traiter_sortie(self, sortie: str, statut: str, source: str = "api") -> dict:
        sortie = sortie.upper()
        if sortie not in self.graph["sorties"]:
            raise ValueError(f"Sortie inconnue : {sortie!r}")
        statut = normaliser_statut(statut)
        with self._lock:
            if self.sorties[sortie]["statut"] == statut and source == "snapshot":
                return {"sortie": sortie, "statut": statut, "alertes": []}  # pas de log a chaque tick si rien ne change
            ts = now_iso()
            self.storage.add_exit_status(ts=ts, scenario=self.scenario, sortie=sortie, statut=statut, source=source)
            self.sorties[sortie].update(statut=statut, maj=ts)
            emises = [self._emettre(a) for a in self.alertes.evaluer_sortie(sortie, statut)]
            self.publier_etat()
        return {"sortie": sortie, "statut": statut, "alertes": emises}

    # --------------------------------------------------------------- itineraires
    def traiter_itineraire(self, msg: dict, profil_topic: Optional[str] = None) -> dict:
        """Resultat du moteur (Membre 2). Exemple :
        {"zone_depart": "A", "profil": "pmr", "chemin": ["A","C","S3"], "sortie": "S3",
         "temps_s": 190, "flux_standard": {"S2": 120, "S3": 72}}
        Une liste est acceptee sous la cle "itineraires".
        """
        items = msg.get("itineraires", [msg])
        emises = []
        with self._lock:
            for it in items:
                profil = str(it.get("profil") or profil_topic or "").lower()
                if profil not in ("standard", "pmr"):
                    raise ValueError("profil doit valoir 'standard' ou 'pmr'")
                zone = str(it.get("zone_depart", "")).upper()
                self.storage.add_route(scenario=self.scenario, zone_depart=zone, profil=profil,
                                       chemin=it.get("chemin"), sortie=it.get("sortie"),
                                       temps_s=it.get("temps_s"), raw=it)
                self.itineraires[f"{zone}:{profil}"] = {k: it.get(k) for k in ("chemin", "sortie", "temps_s")}
            flux = msg.get("flux_standard") or {}
            for a in self.alertes.evaluer_reserve_pmr(flux):
                emises.append(self._emettre(a))
            if emises:
                self.publier_etat()
        return {"enregistres": len(items), "alertes": emises}

    # ----------------------------------------------------------------- scenarios
    def demarrer_scenario(self, nom: str, run_id: Optional[str] = None, publier: bool = True) -> dict:
        """Marque le debut d'un scenario : les logs suivants y sont rattaches (benchmark)."""
        run_id = run_id or uuid.uuid4().hex[:8]
        with self._lock:
            if run_id == self._run_id:  # deja traite (echo MQTT de notre propre publication)
                return {"scenario": self.scenario, "run_id": run_id}
            self._run_id = run_id
            self.scenario = str(nom)
            self.storage.add_scenario(self.scenario)
            self.alertes.reset()
            self._init_etat()
            self.publier_etat()
        if publier:
            self.publish("smartexit/scenario", {"scenario": self.scenario, "run_id": run_id})
        return {"scenario": self.scenario, "run_id": run_id}

    # ---------------------------------------------------------------- etat global
    def etat(self) -> dict:
        with self._lock:
            total = sum(z["count"] for z in self.zones.values())
            capa = sum(z["capacite"] for z in self.zones.values())
            return {
                "ts": now_iso(),
                "scenario": self.scenario,
                "global": {
                    "personnes": total,
                    "capacite": capa,
                    "occupation": calcul_occupation(total, capa),
                    "pmr_total": sum(z["pmr_count"] for z in self.zones.values()),
                    "zones_rouges": [k for k, z in self.zones.items() if z["etat"] == "rouge"],
                    "sorties_bloquees": [k for k, s in self.sorties.items() if s["statut"] == "bloquee"],
                },
                "zones": self.zones,
                "sorties": self.sorties,
                "itineraires": self.itineraires,
            }

    def publier_etat(self):
        # retain=True : un client qui se connecte (dashboard, moteur) recoit tout de suite le dernier etat
        self.publish("smartexit/state", self.etat(), retain=True)

    def _emettre(self, alerte) -> dict:
        d = alerte.to_dict()
        d["ts"] = now_iso()
        d["scenario"] = self.scenario
        d["id"] = self.storage.add_alert(**d)
        self.publish("smartexit/alerts", d)
        return d
