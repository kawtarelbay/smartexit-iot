"""Tests du backend (sans broker : SMARTEXIT_MQTT=0).   Lancer : pytest -v
Valeurs de reference : fiche technique Stade Prince Moulay Abdellah (zones de 15 975 places).
"""
import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
EXEMPLE = json.loads((ROOT / "sensor_data.json").read_text())  # exemple de la fiche, section 6


@pytest.fixture()
def client(tmp_path, monkeypatch):
    import importlib
    import config
    importlib.reload(config)
    monkeypatch.setattr(config, "MQTT_ENABLED", False)
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "test.db")
    import api
    importlib.reload(api)
    from fastapi.testclient import TestClient
    with TestClient(api.app) as c:
        yield c


def snap(**counts):
    s = copy.deepcopy(EXEMPLE)
    for z in s["zones"]:
        if z["zone_id"] in counts:
            z["count"] = counts[z["zone_id"]]
    return s


def types(alertes):
    return [a["type"] for a in alertes]


# ------------------------------------------------------------- contrat valide
def test_exemple_fiche_technique_accepte(client):
    r = client.post("/api/sensors/snapshot", json=EXEMPLE)
    assert r.status_code == 200, r.text
    z = r.json()["zones"]
    assert z["A"] == {"occupation": 75.1, "etat": "orange"}   # 12 000 / 15 975
    assert {k: v["etat"] for k, v in z.items()} == {"A": "orange", "B": "orange", "C": "orange", "D": "orange"}
    assert types(r.json()["alertes"]).count("ZONE_CHARGEE") == 4
    assert types(r.json()["alertes"]).count("SORTIE_ENCOMBREE") == 1   # S2 congested
    g = client.get("/api/state").json()["global"]
    assert g["personnes"] == 46000 and g["capacite"] == 63900 and g["pmr_total"] == 420


@pytest.mark.parametrize("count,etat", [(9584, "vert"), (9585, "orange"), (13578, "orange"), (13579, "rouge")])
def test_seuils_exacts_fiche(client, count, etat):
    assert client.post("/api/sensors/snapshot", json=snap(A=count)).json()["zones"]["A"]["etat"] == etat


@pytest.mark.parametrize("mutation,attendu", [
    (lambda s: s.update(timestamp="2030-06-01T18:00:00"), "fuseau"),
    (lambda s: s["zones"].pop(), "exactement"),
    (lambda s: s["zones"][0].update(zone_id="E"), "exactement"),
    (lambda s: s["exits_status"].pop("S3"), "exits_status"),
    (lambda s: s["exits_status"].update(S1="bloquee"), "available"),
    (lambda s: s["zones"][1].update(pmr_count=99999), "pmr_count"),
])
def test_snapshot_hors_contrat_rejete_en_entier(client, mutation, attendu):
    s = copy.deepcopy(EXEMPLE)
    mutation(s)
    r = client.post("/api/sensors/snapshot", json=s)
    assert r.status_code == 422
    assert client.get("/api/export/sensor_readings.csv").text == ""   # rien enregistre


# ------------------------------------------------------------------- alertes
def test_zone_rouge_avec_pmr(client):
    d = client.post("/api/sensors/snapshot", json=snap(C=14000)).json()
    assert {"ZONE_SATUREE", "PMR_EN_ZONE_SATUREE"} <= set(types(d["alertes"]))


def test_pas_de_spam(client):
    client.post("/api/sensors/snapshot", json=snap(C=14000))
    d = client.post("/api/sensors/snapshot", json=snap(C=14100)).json()
    assert d["alertes"] == []


def test_s3_accessible_bloquee(client):
    s = snap()
    s["exits_status"]["S3"] = "blocked"
    d = client.post("/api/sensors/snapshot", json=s).json()
    assert {"SORTIE_BLOQUEE", "SORTIE_ACCESSIBLE_BLOQUEE"} <= set(types(d["alertes"]))
    assert client.get("/api/state").json()["global"]["sorties_bloquees"] == ["S3"]


def test_s2_non_accessible_bloquee(client):
    s = snap()
    s["exits_status"]["S2"] = "blocked"
    assert "SORTIE_ACCESSIBLE_BLOQUEE" not in types(client.post("/api/sensors/snapshot", json=s).json()["alertes"])


def test_reserve_pmr_s3(client):
    body = {"itineraires": [{"zone_depart": "C", "profil": "pmr", "chemin": ["C", "S3"], "sortie": "S3", "temps_s": 180}],
            "flux_standard": {"S3": 20800}}   # limite = 21 300 - 576 = 20 724
    assert types(client.post("/api/routes", json=body).json()["alertes"]) == ["RESERVE_PMR_MENACEE"]


# ---------------------------------------------------- compat ESP32 (1 zone/msg)
def test_format_court_par_zone(client):
    d = client.post("/api/sensors", json={"zone": "A", "count": 14000, "pmr_count": 15, "exit_S1": "blocked"}).json()
    assert d["etat"] == "rouge" and d["sorties"] == {"S1": "bloquee"}


# ----------------------------------------------------------- logs / benchmark
def test_historique_stats_export(client):
    client.post("/api/scenario", json={"scenario": "2"})
    for n in (7000, 10000, 13000, 14500):
        client.post("/api/sensors/snapshot", json=snap(C=n))
    h = client.get("/api/zones/C/history", params={"scenario": "2"}).json()
    assert [x["count"] for x in h] == [7000, 10000, 13000, 14500]
    assert h[0]["ts_sim"] == EXEMPLE["timestamp"]
    s = client.get("/api/stats", params={"scenario": "2"}).json()
    assert {z["zone"]: z["occupation_max"] for z in s["zones"]}["C"] == 90.8
    assert s["alertes_par_severite"]["critique"] >= 1
    assert client.get("/api/export/sensor_readings.csv").text.count("\n") == 17   # entete + 4x4


def test_nouveau_scenario_reinitialise(client):
    client.post("/api/sensors/snapshot", json=snap(C=14000))
    client.post("/api/scenario", json={"scenario": "3"})
    assert "ZONE_SATUREE" in types(client.post("/api/sensors/snapshot", json=snap(C=14000)).json()["alertes"])


def test_acquittement(client):
    a = client.post("/api/sensors/snapshot", json=snap(C=14000)).json()["alertes"][0]
    assert client.post(f"/api/alerts/{a['id']}/ack").status_code == 200
    assert all(x["id"] != a["id"] for x in client.get("/api/alerts", params={"non_acquittees": True}).json())
