"""API FastAPI SmartExit (Membre 3 - Communication et backend).

Lancer :  uvicorn api:app --reload
Doc interactive (Swagger) : http://localhost:8000/docs
"""
import logging
from contextlib import asynccontextmanager
from typing import Dict, List, Literal, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

import config
from processor import Backend
from storage import TABLES, Storage

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s - %(message)s")
log = logging.getLogger("smartexit.api")


# ----------------------------------------------------------------- schemas JSON
class SensorMessage(BaseModel):
    """Contrat commun. Les champs exit_S1, exit_S2... sont acceptes en plus."""
    model_config = ConfigDict(extra="allow", populate_by_name=True, json_schema_extra={
        "example": {"zone": "A", "count": 250, "pmr_count": 15, "in": 5, "out": 3, "exit_S1": "blocked"}})
    zone: str
    count: int = Field(ge=0)
    pmr_count: int = Field(0, ge=0)
    in_: Optional[int] = Field(None, alias="in")
    out: Optional[int] = None


class ZoneReading(BaseModel):
    zone_id: str
    count: int = Field(ge=0)
    pmr_count: int = Field(0, ge=0)
    entries: Optional[int] = Field(None, ge=0)
    exits: Optional[int] = Field(None, ge=0)


class Snapshot(BaseModel):
    """FORMAT VALIDE PAR LE GROUPE : tout le stade en un message (topic smartexit/sensors/snapshot)."""
    model_config = ConfigDict(extra="allow", json_schema_extra={"example": {
        "timestamp": "2026-12-05T17:30:00", "tick": 12, "scenario": "2",
        "zones": [{"zone_id": "A", "count": 250, "pmr_count": 15, "entries": 10, "exits": 5},
                  {"zone_id": "B", "count": 120, "pmr_count": 8, "entries": 5, "exits": 3},
                  {"zone_id": "C", "count": 140, "pmr_count": 5, "entries": 8, "exits": 2},
                  {"zone_id": "D", "count": 80, "pmr_count": 4, "entries": 12, "exits": 7}],
        "exits_status": {"S1": "available", "S2": "congested", "S3": "available"}}})
    timestamp: str
    tick: Optional[int] = None
    scenario: Optional[str] = None
    zones: List[ZoneReading]
    exits_status: Dict[str, Literal["available", "congested", "blocked"]] = {}


class ExitUpdate(BaseModel):
    statut: str = Field(description="disponible | encombree | bloquee (ou available/congested/blocked)")


class Route(BaseModel):
    model_config = ConfigDict(extra="allow")
    zone_depart: str
    profil: Literal["standard", "pmr"]
    chemin: List[str] = []
    sortie: Optional[str] = None
    temps_s: Optional[float] = None


class RoutesMessage(BaseModel):
    itineraires: List[Route]
    flux_standard: Dict[str, int] = {}


class ScenarioStart(BaseModel):
    scenario: str = Field(examples=["1", "2", "3", "4", "classique-3"])


# -------------------------------------------------------------- cycle de vie
state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    graph = config.load_graph()
    storage = Storage(config.DB_PATH)
    bridge = None
    if config.MQTT_ENABLED:
        from mqtt_bridge import MqttBridge
        bridge = MqttBridge()
        backend = Backend(graph, storage, publish=bridge.publish)
        bridge.backend = backend
        bridge.start()
    else:
        backend = Backend(graph, storage)
        log.info("MQTT desactive (SMARTEXIT_MQTT=0) : API HTTP seule")
    state.update(backend=backend, storage=storage, bridge=bridge)
    yield
    if bridge:
        bridge.stop()
    storage.close()
    state.clear()


app = FastAPI(title="SmartExit - Backend", version="1.0",
              description="Reception des donnees capteurs, historique SQLite, alertes et relais MQTT.",
              lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _backend() -> Backend:
    return state["backend"]


def _ok_or_422(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


# ------------------------------------------------------------------- routes
@app.get("/", tags=["sante"])
def health():
    bridge = state.get("bridge")
    return {
        "service": "smartexit-backend",
        "mqtt": {"active": bridge is not None,
                 "connecte": bool(bridge and bridge.connected.is_set()),
                 "broker": f"{config.MQTT_HOST}:{config.MQTT_PORT}" if bridge else None,
                 **(bridge.stats if bridge else {})},
        "scenario": _backend().scenario,
    }


@app.post("/api/sensors", tags=["capteurs"], summary="Recevoir un message capteur (alternative HTTP a MQTT)")
def post_sensor(msg: SensorMessage):
    data = msg.model_dump(by_alias=True, exclude_none=True)
    return _ok_or_422(_backend().traiter_capteur, data)


@app.post("/api/sensors/snapshot", tags=["capteurs"], summary="Recevoir un snapshot complet (format valide)")
def post_snapshot(msg: Snapshot):
    return _ok_or_422(_backend().traiter_snapshot, msg.model_dump(exclude_none=True))


@app.get("/api/state", tags=["etat"], summary="Etat temps reel complet (zones, sorties, itineraires)")
def get_state():
    return _backend().etat()


@app.get("/api/zones", tags=["etat"])
def get_zones():
    return _backend().etat()["zones"]


@app.get("/api/zones/{zone}/history", tags=["historique"])
def zone_history(zone: str, limit: int = Query(100, ge=1, le=5000), scenario: Optional[str] = None):
    zone = zone.upper()
    if zone not in _backend().graph["zones"]:
        raise HTTPException(404, f"Zone inconnue : {zone}")
    return state["storage"].zone_history(zone, limit, scenario)


@app.get("/api/exits", tags=["etat"])
def get_exits():
    return _backend().etat()["sorties"]


@app.put("/api/exits/{sortie}", tags=["capteurs"], summary="Changer l'etat d'une sortie (agent de securite)")
def put_exit(sortie: str, body: ExitUpdate):
    return _ok_or_422(_backend().traiter_sortie, sortie, body.statut)


@app.get("/api/alerts", tags=["alertes"])
def get_alerts(limit: int = Query(50, ge=1, le=1000),
               severite: Optional[Literal["critique", "avertissement", "info"]] = None,
               non_acquittees: bool = False, scenario: Optional[str] = None):
    return state["storage"].list_alerts(limit, severite, non_acquittees, scenario)


@app.post("/api/alerts/{alert_id}/ack", tags=["alertes"], summary="Acquitter une alerte (agent)")
def ack_alert(alert_id: int):
    if not state["storage"].ack_alert(alert_id):
        raise HTTPException(404, "Alerte introuvable")
    return {"id": alert_id, "acquittee": True}


@app.post("/api/routes", tags=["moteur"], summary="Enregistrer les itineraires calcules par le moteur")
def post_routes(msg: RoutesMessage):
    return _ok_or_422(_backend().traiter_itineraire, msg.model_dump())


@app.get("/api/routes/latest", tags=["moteur"])
def latest_routes():
    return state["storage"].latest_routes()


@app.post("/api/scenario", tags=["scenarios"], summary="Demarrer un scenario (les logs y sont rattaches)")
def start_scenario(body: ScenarioStart):
    return _backend().demarrer_scenario(body.scenario)


@app.get("/api/stats", tags=["historique"], summary="Indicateurs pour le benchmark (Membre 5)")
def stats(scenario: Optional[str] = None):
    return state["storage"].stats(scenario)


@app.get("/api/export/{table}.csv", tags=["historique"], response_class=PlainTextResponse,
         summary=f"Exporter une table en CSV : {', '.join(TABLES)}")
def export_csv(table: str):
    try:
        content = state["storage"].export_csv(table)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return PlainTextResponse(content, media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{table}.csv"'})


@app.delete("/api/logs", tags=["historique"], summary="Vider la base (avant une serie de tests)")
def reset_logs():
    state["storage"].reset()
    return {"ok": True}
