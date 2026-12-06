# dashboard/mock_data.py

STADIUM_CONFIG = {
    "capacite_zone": 15975,  # 63 900 places nettes / 4 zones (Stade Prince Moulay Abdellah)
    "seuil_orange": 60.0,
    "seuil_rouge": 85.0,
    "vitesse_standard": 1.2,
    "vitesse_pmr": 0.5,
}

MAP_COORDS = {
    "A": {"x": 0.0, "y": 2.0, "label": "Zone A — Tribune Nord"},
    "B": {"x": 0.0, "y": -2.0, "label": "Zone B — Tribune Sud"},
    "C": {"x": 2.0, "y": 0.0, "label": "Zone C — Tribune Est"},
    "D": {"x": -2.0, "y": 0.0, "label": "Zone D — Tribune Ouest"},
    "S1": {"x": 0.0, "y": 3.6, "label": "S1 Nord (PMR OK)", "pmr_ok": True},
    "S2": {"x": 0.0, "y": -3.6, "label": "S2 Sud (Non PMR)", "pmr_ok": False},
    "S3": {"x": 3.6, "y": 0.0, "label": "S3 Est (Réserve PMR)", "pmr_ok": True},
}

SCENARIOS = {
    "Scénario 1 : Foule normale": {
        "id": 1,
        "sensor_data": {
            "timestamp": "2030-06-01T18:00:00+00:00",
            "zones": [
                {"zone_id": "A", "count": 7500, "pmr_count": 60, "entries": 20, "exits": 15},
                {"zone_id": "B", "count": 6800, "pmr_count": 50, "entries": 18, "exits": 12},
                {"zone_id": "C", "count": 8100, "pmr_count": 70, "entries": 25, "exits": 10},
                {"zone_id": "D", "count": 5200, "pmr_count": 40, "entries": 15, "exits": 14},
            ],
            "exits_status": {"S1": "available", "S2": "available", "S3": "available"},
        },
        "routes": {
            "standard": {"path": ["C", "S3"], "distance": 90, "eta_sec": 75},
            "pmr": {"path": ["C", "S3"], "distance": 90, "eta_sec": 180},
        },
    },
    "Scénario 2 : Zone saturée (>= 85%)": {
        "id": 2,
        "sensor_data": {
            "timestamp": "2030-06-01T18:15:00+00:00",
            "zones": [
                {"zone_id": "A", "count": 14200, "pmr_count": 110, "entries": 60, "exits": 10},
                {"zone_id": "B", "count": 9800, "pmr_count": 75, "entries": 30, "exits": 15},
                {"zone_id": "C", "count": 11500, "pmr_count": 90, "entries": 40, "exits": 12},
                {"zone_id": "D", "count": 6000, "pmr_count": 45, "entries": 15, "exits": 20},
            ],
            "exits_status": {"S1": "congested", "S2": "available", "S3": "available"},
        },
        "routes": {
            "standard": {"path": ["A", "S2"], "distance": 120, "eta_sec": 100},
            "pmr": {"path": ["A", "S1"], "distance": 80, "eta_sec": 160},
        },
    },
    "Scénario 3 : Sortie accessible S3 bloquée": {
        "id": 3,
        "sensor_data": {
            "timestamp": "2030-06-01T18:20:00+00:00",
            "zones": [
                {"zone_id": "A", "count": 8500, "pmr_count": 65, "entries": 10, "exits": 25},
                {"zone_id": "B", "count": 9000, "pmr_count": 80, "entries": 12, "exits": 20},
                {"zone_id": "C", "count": 13800, "pmr_count": 120, "entries": 5, "exits": 10},
                {"zone_id": "D", "count": 7200, "pmr_count": 55, "entries": 10, "exits": 18},
            ],
            "exits_status": {"S1": "available", "S2": "available", "S3": "blocked"},
        },
        "routes": {
            "standard": {"path": ["C", "S1"], "distance": 130, "eta_sec": 108},
            "pmr": {"path": ["C", "A", "S1"], "distance": 210, "eta_sec": 420},
        },
    },
    "Scénario 4 : Protection capacité réservée PMR": {
        "id": 4,
        "sensor_data": {
            "timestamp": "2030-06-01T18:25:00+00:00",
            "zones": [
                {"zone_id": "A", "count": 11000, "pmr_count": 95, "entries": 20, "exits": 15},
                {"zone_id": "B", "count": 12500, "pmr_count": 105, "entries": 25, "exits": 10},
                {"zone_id": "C", "count": 13650, "pmr_count": 130, "entries": 30, "exits": 12},
                {"zone_id": "D", "count": 10200, "pmr_count": 85, "entries": 15, "exits": 15},
            ],
            "exits_status": {"S1": "congested", "S2": "congested", "S3": "available"},
        },
        "routes": {
            "standard": {"path": ["C", "B", "S2"], "distance": 180, "eta_sec": 150},
            "pmr": {"path": ["C", "S3"], "distance": 90, "eta_sec": 180},
        },
    },
}