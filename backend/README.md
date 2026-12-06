# SmartExit - Backend (Membre 3 : communication et backend)

Broker MQTT + API FastAPI + base de logs SQLite + alertes.
Modèle : Stade Prince Moulay Abdellah, Rabat (fiche technique v1.0) : 4 tribunes de 15 975 places, sorties S1/S2/S3.

## Démarrage rapide
```bash
pip install -r requirements.txt
mosquitto -v                      # ou : docker compose up mosquitto
uvicorn api:app --reload          # http://localhost:8000/docs
python fake_sensors.py --scenario 2
pytest -v                         # 20 tests
```
Tout en Docker : `docker compose up --build`

## Format des données
Voir **DATA_CONTRACT.md** (exemple : `sensor_data.json`).
Un snapshot = tout le stade, publié sur `smartexit/sensors/snapshot` toutes les 5 s simulées.

## Topics MQTT
| Topic | Publié par | Lu par |
|---|---|---|
| smartexit/sensors/snapshot | Membre 1 (simulator.py) | backend |
| smartexit/sensors/zone/{A-D} | ESP32 Wokwi (option) | backend |
| smartexit/state (retained) | backend | Membre 2 (moteur), Membre 4 (dashboard) |
| smartexit/engine/routes/{standard,pmr} | Membre 2 | backend, dashboard |
| smartexit/signs/{zone} | Membre 2 | panneaux (LED Wokwi) |
| smartexit/alerts | backend | dashboard, agents |
| smartexit/scenario | dashboard / API | simulateur, backend |
| smartexit/backend/status (retained) | backend | tous |

## Fichiers de configuration communs
- `stadium_config.json` : capacités, seuils, vitesses, sorties. Repris de la fiche ; la capacité des sorties et la réserve PMR de S3 sont des hypothèses à valider.
- `stadium_graph.json` : les 8 liaisons de la fiche (section 4).
