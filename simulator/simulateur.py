
import json
import random
import time
from datetime import datetime, timezone
from pathlib import Path

# =====================================================
# 1. CHEMINS DES FICHIERS
# =====================================================

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent

GRAPH_FILE = PROJECT_DIR / "stadium_graph.json"

DATA_DIR = SCRIPT_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)

OUTPUT_FILE = DATA_DIR / "sensor_data.json"


# =====================================================
# 2. CHARGEMENT DU GRAPHE
# =====================================================

if not GRAPH_FILE.exists():
    raise FileNotFoundError(
        f"Fichier introuvable : {GRAPH_FILE}"
    )

with open(GRAPH_FILE, "r", encoding="utf-8") as file:
    stadium = json.load(file)

zones_config = stadium["zones"]
exits_config = stadium["exits"]

print("Stade charge :", stadium["stadium"]["name"])


# =====================================================
# 3. INITIALISATION DES ZONES
# =====================================================

zones_state = {}

for zone in zones_config:
    zone_id = zone["id"]
    capacity = zone["capacity"]
    pmr_capacity = zone["pmr_places_estimated"]

    initial_count = random.randint(
        int(capacity * 0.30),
        int(capacity * 0.60)
    )

    initial_pmr = random.randint(
        0,
        min(pmr_capacity, initial_count)
    )

    zones_state[zone_id] = {
        "zone_id": zone_id,
        "capacity": capacity,
        "pmr_capacity": pmr_capacity,
        "count": initial_count,
        "pmr_count": initial_pmr
    }


# =====================================================
# 4. INITIALISATION DES SORTIES
# =====================================================

exits_state = {
    exit_data["id"]: exit_data["status"]
    for exit_data in exits_config
}


# =====================================================
# 5. CHOIX DU SCENARIO
# =====================================================

print("\n========================================")
print("       SMARTEXIT - SIMULATEUR IOT")
print("========================================")
print("1. Situation normale")
print("2. Forte affluence")
print("3. Saturation de la zone A")
print("4. Sortie S1 bloquee")
print("5. Congestion de la sortie S2")

scenario = input("\nChoisissez un scenario (1-5) : ").strip()

if scenario not in ["1", "2", "3", "4", "5"]:
    print("Choix invalide : scenario normal selectionne.")
    scenario = "1"


# Configuration initiale des scenarios

if scenario == "2":
    for state in zones_state.values():
        state["count"] = int(state["capacity"] * 0.80)

elif scenario == "3":
    state = zones_state["A"]
    state["count"] = int(state["capacity"] * 0.95)

elif scenario == "4":
    exits_state["S1"] = "blocked"

elif scenario == "5":
    exits_state["S2"] = "congested"


# =====================================================
# 6. MISE A JOUR DES ZONES
# =====================================================

def update_zones():

    for zone_id, state in zones_state.items():

        current_count = state["count"]
        capacity = state["capacity"]

        # Flux demandes selon le scenario
        if scenario == "2":
            requested_entries = random.randint(5, 25)
            requested_exits = random.randint(0, 5)

        elif scenario == "3" and zone_id == "A":
            requested_entries = random.randint(10, 25)
            requested_exits = random.randint(0, 3)

        else:
            requested_entries = random.randint(0, 15)
            requested_exits = random.randint(0, 10)

        # Calcul des flux reels acceptes
        actual_entries = min(
            requested_entries,
            capacity - current_count
        )

        actual_exits = min(
            requested_exits,
            current_count
        )

        # Mise a jour du nombre total de personnes
        new_count = (
            current_count
            + actual_entries
            - actual_exits
        )

        state["count"] = new_count

        # Simulation des flux PMR
        pmr_capacity = state["pmr_capacity"]
        current_pmr = state["pmr_count"]

        pmr_entries = min(
            random.randint(0, 2),
            actual_entries,
            pmr_capacity - current_pmr
        )

        pmr_exits = min(
            random.randint(0, 1),
            actual_exits,
            current_pmr
        )

        new_pmr = current_pmr + pmr_entries - pmr_exits

        state["pmr_count"] = max(
            0,
            min(new_pmr, pmr_capacity, new_count)
        )


# =====================================================
# 7. GENERATION DU JSON AU FORMAT BACKEND
# =====================================================

def generate_sensor_data():

    zones_data = []

    for zone_id, state in zones_state.items():

        # Generer les flux pour ce cycle
        # Les valeurs sont stockees par update_zones()
        zones_data.append({
            "zone_id": zone_id,
            "count": state["count"],
            "pmr_count": state["pmr_count"],
            "entries": state["entries"],
            "exits": state["exits"]
        })

    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "zones": zones_data,
        "exits_status": exits_state
    }


# =====================================================
# 8. MISE A JOUR AVEC CONSERVATION DES FLUX
# =====================================================

def update_zones_with_flows():

    for zone_id, state in zones_state.items():

        current_count = state["count"]
        capacity = state["capacity"]

        if scenario == "2":
            requested_entries = random.randint(5, 25)
            requested_exits = random.randint(0, 5)

        elif scenario == "3" and zone_id == "A":
            requested_entries = random.randint(10, 25)
            requested_exits = random.randint(0, 3)

        else:
            requested_entries = random.randint(0, 15)
            requested_exits = random.randint(0, 10)

        actual_entries = min(
            requested_entries,
            capacity - current_count
        )

        actual_exits = min(
            requested_exits,
            current_count
        )

        state["count"] = (
            current_count + actual_entries - actual_exits
        )

        # Flux PMR : ils restent inclus dans les flux totaux
        current_pmr = state["pmr_count"]
        pmr_capacity = state["pmr_capacity"]

        pmr_entries = min(
            random.randint(0, 2),
            actual_entries,
            pmr_capacity - current_pmr
        )

        pmr_exits = min(
            random.randint(0, 1),
            actual_exits,
            current_pmr
        )

        state["pmr_count"] = max(
            0,
            min(
                current_pmr + pmr_entries - pmr_exits,
                pmr_capacity,
                state["count"]
            )
        )

        # Enregistrer les flux effectivement realises
        state["entries"] = actual_entries
        state["exits"] = actual_exits


# =====================================================
# 9. BOUCLE PRINCIPALE
# =====================================================

print("\nScenario selectionne :", scenario)
print("Simulation demarree.")
print("Actualisation toutes les 2 secondes.")
print("Appuyez sur CTRL + C pour arreter.\n")

try:

    while True:

        update_zones_with_flows()

        sensor_data = generate_sensor_data()

        # Ecriture du JSON
        with open(OUTPUT_FILE, "w", encoding="utf-8") as file:
            json.dump(
                sensor_data,
                file,
                indent=4,
                ensure_ascii=False
            )

        # Affichage dans PowerShell
        print("\n" + "=" * 55)
        print("Timestamp :", sensor_data["timestamp"])

        for zone in sensor_data["zones"]:

            print(
                f"Zone {zone['zone_id']} | "
                f"Personnes : {zone['count']} | "
                f"PMR : {zone['pmr_count']} | "
                f"Entrees : {zone['entries']} | "
                f"Sorties : {zone['exits']}"
            )

        print("\nEtat des sorties :")

        for exit_id, status in exits_state.items():
            print(f"{exit_id} : {status}")

        print("\nJSON actualise :", OUTPUT_FILE)

        time.sleep(2)

except KeyboardInterrupt:

    print("\nSimulation arretee.")
    print("Dernieres donnees conservees dans sensor_data.json.")
