# SmartExit — Contrat de données v1.0

Référence : fiche technique *Stade Prince Moulay Abdellah* (section 6). À valider une fois par les 5 membres, puis toute modification = nouvelle version de ce fichier.

## 1. Message capteur (snapshot)

Un message = l'état complet du stade à un instant donné.

- **Topic MQTT** : `smartexit/sensors/snapshot`
- **QoS** : 1 · **retain** : non
- **Fréquence** : un message toutes les 5 secondes simulées
- **Alternative HTTP** : `POST /api/sensors/snapshot`

```json
{
  "timestamp": "2030-06-01T18:00:00+00:00",
  "tick": 0,
  "scenario": "1",
  "zones": [
    {"zone_id": "A", "count": 12000, "pmr_count": 100, "entries": 40, "exits": 15},
    {"zone_id": "B", "count": 11000, "pmr_count": 120, "entries": 35, "exits": 10},
    {"zone_id": "C", "count": 13000, "pmr_count": 90,  "entries": 50, "exits": 20},
    {"zone_id": "D", "count": 10000, "pmr_count": 110, "entries": 30, "exits": 12}
  ],
  "exits_status": {"S1": "available", "S2": "congested", "S3": "available"}
}
```

| Champ | Type | Obligatoire | Règle |
|---|---|---|---|
| `timestamp` | string | oui | ISO 8601 **avec fuseau** (`+00:00`). Heure simulée. |
| `tick` | int ≥ 0 | non | Numéro du pas de simulation (0, 1, 2…). Utile pour le benchmark. |
| `scenario` | string | non | `"1"` à `"4"`, ou `"classique-N"` pour la stratégie de référence. |
| `zones` | liste | oui | Exactement 4 objets : `A`, `B`, `C`, `D`, chacun une seule fois. |
| `zones[].zone_id` | string | oui | `"A"`, `"B"`, `"C"` ou `"D"` (majuscule). |
| `zones[].count` | int ≥ 0 | oui | Personnes présentes dans la zone, PMR compris. |
| `zones[].pmr_count` | int ≥ 0 | oui | PMR présents, avec `pmr_count ≤ count`. Variable dynamique, ce n'est pas 144 fixe. |
| `zones[].entries` | int ≥ 0 | oui | Personnes **entrées** dans la zone pendant le dernier intervalle de 5 s (pas un cumul). |
| `zones[].exits` | int ≥ 0 | oui | Personnes **sorties de la zone** pendant le dernier intervalle de 5 s. Ne pas confondre avec les sorties S1-S3. |
| `exits_status` | objet | oui | Exactement les clés `S1`, `S2`, `S3`. |
| `exits_status.Sx` | string | oui | `available`, `congested` ou `blocked` (minuscules, en anglais). |

Un message qui viole une seule règle est **rejeté en entier** par le backend. Le rejet est écrit dans le journal de l'API, et rien n'est enregistré.

Les capacités, les seuils et le graphe **ne sont pas** dans le message. Chacun les lit dans `stadium_config.json` et `stadium_graph.json`.

## 2. Topics MQTT

| Topic | Publié par | Lu par | Contenu |
|---|---|---|---|
| `smartexit/sensors/snapshot` | Membre 1 (simulator.py) | Backend | Snapshot ci-dessus |
| `smartexit/sensors/zone/<A-D>` | ESP32 Wokwi (option) | Backend | Format court : `{"zone":"A","count":…,"pmr_count":…}` |
| `smartexit/state` (retained) | Backend (Membre 3) | Membres 2, 4 | État agrégé : occupation %, couleur, PMR, sorties |
| `smartexit/engine/routes/<standard,pmr>` | Membre 2 | Backend, Membre 4 | Itinéraires calculés (section 3) |
| `smartexit/signs/<A-D>` | Membre 2 | Panneaux / LED | Flèche à afficher |
| `smartexit/alerts` | Backend | Membre 4, agents | Alerte JSON |
| `smartexit/scenario` | Membre 4 / API | Membre 1, backend | `{"scenario":"2","run_id":"…"}` |
| `smartexit/backend/status` (retained) | Backend | Tous | `{"online": true}` |

## 3. Message itinéraires (moteur → backend / dashboard) — à confirmer par le Membre 2

```json
{
  "itineraires": [
    {"zone_depart": "C", "profil": "pmr", "chemin": ["C", "S3"], "sortie": "S3", "temps_s": 180},
    {"zone_depart": "C", "profil": "standard", "chemin": ["C", "S3"], "sortie": "S3", "temps_s": 75}
  ],
  "flux_standard": {"S1": 9000, "S2": 12000, "S3": 15000}
}
```

`flux_standard` donne le nombre de personnes standard dirigées vers chaque sortie. Le backend s'en sert pour lever `RESERVE_PMR_MENACEE` quand le flux vers S3 atteint ou dépasse `capacite - reserve_pmr`.

## 4. Valeurs d'état calculées (backend)

- Occupation (%) = `count / capacite × 100`
- Vert : moins de 60 % · Orange : de 60 % à moins de 85 % · Rouge : 85 % ou plus
- Pour une zone de 15 975 places : orange à partir de 9 585 personnes, rouge à partir de 13 579.
