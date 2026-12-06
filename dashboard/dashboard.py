# dashboard/dashboard.py
import os
import sys
import json
import time
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from mock_data import STADIUM_CONFIG, MAP_COORDS, SCENARIOS
from mqtt_listener import start_mqtt, publish_scenario, mqtt_store, DEFAULT_BROKER

ROOT_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.append(os.path.join(ROOT_DIR, "engine"))
try:
    from engine import Moteur
    LOCAL_ENGINE = Moteur()
    HAS_LOCAL_ENGINE = True
except Exception:
    LOCAL_ENGINE = None
    HAS_LOCAL_ENGINE = False

st.set_page_config(
    page_title="SmartExit — Supervision Stade Prince Moulay Abdellah",
    layout="wide",
)


# --- ADAPTATION DES FORMATS RÉSEAU (BACKEND M3 & ENGINE M2) ---
def parse_state_payload(raw_state: dict):
    """Convertit le format smartexit/state du Backend (M3) vers le format unifié du Dashboard."""
    zones_raw = raw_state.get("zones", [])
    if isinstance(zones_raw, dict):
        zones_list = []
        for zid, info in zones_raw.items():
            zones_list.append({
                "zone_id": zid,
                "count": info.get("count", 0),
                "pmr_count": info.get("pmr_count", 0),
                "entries": info.get("entries", 0),
                "exits": info.get("exits", 0),
            })
    else:
        zones_list = zones_raw

    status_map = {
        "disponible": "available",
        "encombree": "congested",
        "bloquee": "blocked",
        "available": "available",
        "congested": "congested",
        "blocked": "blocked",
    }
    if "exits_status" in raw_state:
        exits_status = {k: status_map.get(v, v) for k, v in raw_state["exits_status"].items()}
    elif "sorties" in raw_state:
        exits_status = {
            sid: status_map.get(sinfo.get("statut", "available"), "available")
            for sid, sinfo in raw_state["sorties"].items()
        }
    else:
        exits_status = {"S1": "available", "S2": "available", "S3": "available"}

    return zones_list, exits_status


def extract_routes_from_mqtt(raw_routes: dict, zone_focus: str):
    """Lit les messages publiés par engine_service.py sur smartexit/engine/routes/standard et pmr."""
    std_msg = raw_routes.get("standard")
    pmr_msg = raw_routes.get("pmr")
    if not (isinstance(std_msg, dict) and isinstance(pmr_msg, dict)):
        return None

    std_list = std_msg.get("itineraires", [])
    pmr_list = pmr_msg.get("itineraires", [])
    std_item = next((i for i in std_list if i.get("zone_depart") == zone_focus), None)
    pmr_item = next((i for i in pmr_list if i.get("zone_depart") == zone_focus), None)

    if std_item and pmr_item:
        return {
            "standard": normalize_route(std_item, zone_focus, 1.2),
            "pmr": normalize_route(pmr_item, zone_focus, 0.5),
        }
    return None


def get_zone_capacity(zone_id: str) -> int:
    cfg_path = os.path.join(ROOT_DIR, "engine", "stadium_config.json")
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return int(data["zones"][zone_id]["capacite"])
    except Exception:
        return STADIUM_CONFIG["capacite_zone"]


def get_zone_status(zone_id: str, count: int):
    cap = get_zone_capacity(zone_id)
    pct = (count / cap) * 100 if cap > 0 else 0
    if pct >= STADIUM_CONFIG["seuil_rouge"]:
        return pct, cap, "Rouge", "#E53935"
    elif pct >= STADIUM_CONFIG["seuil_orange"]:
        return pct, cap, "Orange", "#FB8C00"
    return pct, cap, "Vert", "#43A047"


def normalize_route(route_obj, default_zone: str, speed: float):
    if not isinstance(route_obj, dict):
        return {"path": [default_zone], "distance": 0, "eta_sec": 0}
    path = route_obj.get("chemin") or route_obj.get("path") or [default_zone]
    distance = route_obj.get("distance_m") or route_obj.get("distance") or 0
    eta = route_obj.get("temps_s") or route_obj.get("eta_sec")
    if eta is None:
        eta = round(distance / speed) if distance else 0
    return {"path": path, "distance": distance, "eta_sec": eta}


def build_stadium_map(zones_data: list, exits_status: dict, routes: dict):
    fig = go.Figure()

    # 1. Liaisons structurelles du stade
    edges = [
        ("A", "S1"), ("A", "S2"), ("B", "S2"), ("B", "S3"),
        ("C", "S1"), ("C", "S3"), ("D", "S2"), ("D", "S3"),
        ("C", "A"), ("C", "B"), ("D", "A"), ("D", "B"),
    ]
    for u, v in edges:
        fig.add_trace(go.Scatter(
            x=[MAP_COORDS[u]["x"], MAP_COORDS[v]["x"]],
            y=[MAP_COORDS[u]["y"], MAP_COORDS[v]["y"]],
            mode="lines",
            line=dict(color="#CBD5E1", width=2, dash="dot"),
            hoverinfo="none",
            showlegend=False,
        ))

    # 2. Itinéraire Standard (VERT)
    std_path = [n for n in routes["standard"]["path"] if n in MAP_COORDS]
    if len(std_path) >= 2:
        fig.add_trace(go.Scatter(
            x=[MAP_COORDS[n]["x"] for n in std_path],
            y=[MAP_COORDS[n]["y"] for n in std_path],
            mode="lines+markers",
            name=f"Standard ({routes['standard']['eta_sec']} s)",
            line=dict(color="#16A34A", width=6),
            marker=dict(size=10),
        ))

    # 3. Itinéraire PMR (BLEU - décalé de +0.14 pour rester visible en parallèle)
    pmr_path = [n for n in routes["pmr"]["path"] if n in MAP_COORDS]
    if len(pmr_path) >= 2:
        fig.add_trace(go.Scatter(
            x=[MAP_COORDS[n]["x"] + 0.14 for n in pmr_path],
            y=[MAP_COORDS[n]["y"] + 0.14 for n in pmr_path],
            mode="lines+markers",
            name=f"PMR Accessible ({routes['pmr']['eta_sec']} s)",
            line=dict(color="#1D4ED8", width=6),
            marker=dict(size=10),
        ))

    # 4. Nœuds des 4 Tribunes (A, B, C, D)
    for z in zones_data:
        zid = z["zone_id"]
        if zid not in MAP_COORDS:
            continue
        pct, cap, label, color = get_zone_status(zid, z["count"])
        fig.add_trace(go.Scatter(
            x=[MAP_COORDS[zid]["x"]],
            y=[MAP_COORDS[zid]["y"]],
            mode="markers+text",
            marker=dict(size=54, color=color, line=dict(width=2.5, color="white")),
            text=[f"<b>{zid}</b><br>{pct:.0f}%"],
            textposition="middle center",
            textfont=dict(color="white", size=12),
            name=f"Zone {zid} ({z['pmr_count']} PMR)",
            hovertemplate=(
                f"<b>{MAP_COORDS[zid]['label']}</b><br>"
                f"Effectif : {z['count']} / {cap}<br>"
                f"Occupation : {pct:.1f}% ({label})<br>"
                f"PMR présents : {z['pmr_count']}<extra></extra>"
            ),
        ))

    # 5. Nœuds des 3 Sorties (S1, S2, S3)
    status_colors = {"available": "#0D9488", "congested": "#EA580C", "blocked": "#1E293B"}
    for sid, status in exits_status.items():
        if sid not in MAP_COORDS:
            continue
        fig.add_trace(go.Scatter(
            x=[MAP_COORDS[sid]["x"]],
            y=[MAP_COORDS[sid]["y"]],
            mode="markers+text",
            marker=dict(size=38, symbol="square", color=status_colors.get(status, "#64748B")),
            text=[f"<b>{sid}</b>"],
            textposition="middle center",
            textfont=dict(color="white", size=11),
            name=f"{sid} ({status.upper()})",
        ))

    fig.update_layout(
        title="Plan dynamique d'évacuation — Stade Prince Moulay Abdellah",
        xaxis=dict(visible=False, range=[-3.0, 4.4]),
        yaxis=dict(visible=False, range=[-4.3, 4.3]),
        plot_bgcolor="#F8FAFC",
        height=550,
        margin=dict(l=10, r=10, t=45, b=90),
        legend=dict(orientation="h", yanchor="top", y=-0.02, xanchor="center", x=0.5),
    )
    return fig


# --- INTERFACE PRINCIPALE ---
st.title("SmartExit — Supervision & Évacuation Inclusive PMR")
st.caption("Cas d'étude : Stade Prince Moulay Abdellah (Rabat) • Capacité nette : 63 900 places")

with st.sidebar:
    st.header("Contrôle de la simulation")
    mode = st.radio("Source des données", ["Temps réel (Réseau MQTT)", "Démo Locale (Autonome)"])
    zone_focus = st.selectbox("Zone de départ analysée :", ["A", "B", "C", "D"], index=2)
    selected_scenario = st.selectbox("Scénario de test :", list(SCENARIOS.keys()))

    if mode == "Temps réel (Réseau MQTT)":
        broker_ip = st.text_input("IP Broker MQTT", value=DEFAULT_BROKER)
        auto_refresh = st.checkbox("Actualisation auto (5s)", value=True)
        start_mqtt(broker=broker_ip)

        if st.button("Envoyer le scénario sur MQTT", type="primary", use_container_width=True):
            scen_id = SCENARIOS[selected_scenario]["id"]
            if publish_scenario(str(scen_id)):
                st.toast(f"Scénario {scen_id} publié sur smartexit/scenario")
            else:
                st.error("Broker MQTT non connecté.")

        if mqtt_store["connected"]:
            st.success(f"Connecté à {broker_ip}:1883")
        elif mqtt_store["error"]:
            st.warning(mqtt_store["error"])

# --- RÉCUPÉRATION ET NORMALISATION DES DONNÉES ---
if mode == "Temps réel (Réseau MQTT)":
    raw_state = mqtt_store["state"] or SCENARIOS[selected_scenario]["sensor_data"]
    zones_list, exits_status = parse_state_payload(raw_state)
    routes_json = extract_routes_from_mqtt(mqtt_store["routes"], zone_focus)
else:
    zones_list, exits_status = parse_state_payload(SCENARIOS[selected_scenario]["sensor_data"])
    routes_json = None

# Calcul dynamique selon la zone_focus choisie (fonctionne en Réseau ET en Démo Locale)
if routes_json is None and HAS_LOCAL_ENGINE:
    try:
        etat_moteur = {"zones": zones_list, "exits_status": exits_status}
        r_std = LOCAL_ENGINE.calculer_itineraire(zone_focus, "standard", etat_moteur)
        r_pmr = LOCAL_ENGINE.calculer_itineraire(zone_focus, "pmr", etat_moteur)
        routes_json = {
            "standard": normalize_route(r_std, zone_focus, 1.2),
            "pmr": normalize_route(r_pmr, zone_focus, 0.5),
        }
    except Exception:
        routes_json = SCENARIOS[selected_scenario]["routes"]
elif routes_json is None:
    routes_json = SCENARIOS[selected_scenario]["routes"]

# --- ALERTES EN TEMPS RÉEL (F6) ---
alerts = []
for z in zones_list:
    pct, _, _, _ = get_zone_status(z["zone_id"], z["count"])
    if pct >= STADIUM_CONFIG["seuil_rouge"]:
        alerts.append(f"ALERTE SATURATION : Zone {z['zone_id']} à {pct:.1f}% ({z['count']} pers.) — Recalcul immédiat.")

if exits_status.get("S3") == "blocked":
    alerts.append("ALERTE CRITIQUE PMR : Sortie accessible réservée S3 bloquée ! Redirection PMR vers S1.")
elif exits_status.get("S1") == "blocked":
    alerts.append("ALERTE PMR : Sortie accessible S1 bloquée — Bascule vers S3.")

if mode == "Temps réel (Réseau MQTT)" and mqtt_store["alerts"]:
    for net_alert in mqtt_store["alerts"]:
        msg_txt = net_alert.get("message", str(net_alert)) if isinstance(net_alert, dict) else str(net_alert)
        if msg_txt not in alerts:
            alerts.append(f"[Backend] {msg_txt}")

if alerts:
    for a in alerts:
        st.error(a)
else:
    st.success("Situation nominale : aucune saturation ni blocage de sortie accessible.")

# --- KPIS GLOBAUX ---
total_people = sum(z["count"] for z in zones_list)
total_pmr = sum(z["pmr_count"] for z in zones_list)
total_cap = sum(get_zone_capacity(z["zone_id"]) for z in zones_list) or 63900
global_pct = (total_people / total_cap) * 100

k1, k2, k3, k4 = st.columns(4)
k1.metric("Spectateurs dans le stade", f"{total_people:,}".replace(",", " "), f"{global_pct:.1f}% capacité")
k2.metric("Personnes à Mobilité Réduite (PMR)", f"{total_pmr} PMR", "Suivi dédié actif")
k3.metric(
    "Temps évacuation Standard",
    f"{routes_json['standard']['eta_sec']} s",
    f"Via {' → '.join(routes_json['standard']['path'])}",
)
k4.metric(
    "Temps évacuation PMR",
    f"{routes_json['pmr']['eta_sec']} s",
    f"Via {' → '.join(routes_json['pmr']['path'])}",
)

st.divider()

# --- CARTE & TABLEAUX ---
col_map, col_table = st.columns([1.4, 1])

with col_map:
    fig_map = build_stadium_map(zones_list, exits_status, routes_json)
    st.plotly_chart(fig_map, use_container_width=True)

with col_table:
    st.subheader("État par tribune")
    rows = []
    for z in zones_list:
        pct, _, etat, _ = get_zone_status(z["zone_id"], z["count"])
        rows.append({
            "Zone": z["zone_id"],
            "Effectif": z["count"],
            "PMR": z["pmr_count"],
            "Occupation (%)": round(pct, 1),
            "État": etat,
            "Flux net (5s)": z.get("entries", 0) - z.get("exits", 0),
        })
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    st.subheader("État des sorties logiques")
    s_cols = st.columns(3)
    for idx, sid in enumerate(["S1", "S2", "S3"]):
        st_val = exits_status.get(sid, "available")
        badge = "🟢" if st_val == "available" else ("🟠" if st_val == "congested" else "🔴")
        s_cols[idx].info(f"**{sid}** : {badge} {st_val}")

if mode == "Temps réel (Réseau MQTT)" and auto_refresh:
    time.sleep(5)
    st.rerun()
    