# -*- coding: utf-8 -*-
"""
SmartExit - Membre 5 : simulateur d'evacuation + benchmark.

Ce programme simule l'evacuation du stade, pas a pas (1 pas = 5 secondes).
Il fait tourner les 4 scenarios du groupe avec 2 strategies :
  - "smartexit" : la notre (itineraire adapte, profil PMR protege,
                  capacite reservee pour les PMR sur la sortie S3).
  - "classique" : sorties au plus court, aucun profil PMR, aucune reserve.
A la fin, il produit le tableau comparatif (resultats_benchmark.csv et .md).

Le graphe et les capacites sont lus dans les fichiers communs du groupe
(stadium_graph.json et stadium_config.json) : aucune valeur n'est recopiee
en dur ici, sauf les 2 hypotheses de debit ci-dessous.

Hypotheses de simulation (a annoncer comme telles dans le rapport) :
  - DEBIT_SORTIE  : une sortie laisse passer 120 personnes par pas de 5 s
                    (moitie moins si elle est "congested").
  - DEBIT_COULOIR : un groupe en marche fait avancer 400 personnes par pas
                    vers sa sortie (les gens marchent, ils ne se teleportent pas).
"""

import csv
import json
import math
from pathlib import Path

DOSSIER = Path(__file__).parent
TICK_S = 5                # 1 pas de simulation = 5 secondes simulees
DEBIT_SORTIE = 120        # personnes par pas et par sortie
DEBIT_COULOIR = 400      # personnes par pas et par groupe en marche

# ---------------------------------------------------------------- fichiers
with open(DOSSIER / "stadium_config.json", encoding="utf-8") as f:
    CONFIG = json.load(f)
with open(DOSSIER / "stadium_graph.json", encoding="utf-8") as f:
    GRAPHE = json.load(f)

ZONES = ["A", "B", "C", "D"]
SORTIES = ["S1", "S2", "S3"]
CAPACITE_ZONE = {z: CONFIG["zones"][z]["capacite"] for z in ZONES}
CAPACITE_SORTIE = {s: CONFIG["sorties"][s]["capacite"] for s in SORTIES}
RESERVE_PMR_S3 = CONFIG["sorties"]["S3"]["reserve_pmr"]     # 576 places
VITESSE = {"standard": CONFIG["vitesses_m_s"]["standard"],  # 1,2 m/s
           "pmr": CONFIG["vitesses_m_s"]["pmr"]}            # 0,5 m/s

# ------------------------------------------------------- graphe et Dijkstra
# Les couloirs du fichier commun deviennent des aretes dans les 2 sens.
ARETES = {}
for c in GRAPHE["couloirs"]:
    ARETES.setdefault(c["de"], []).append((c["vers"], c))
    ARETES.setdefault(c["vers"], []).append((c["de"], c))


def couloir_entre(zone, sortie):
    """Retourne le couloir direct zone -> sortie (ou None)."""
    for voisin, c in ARETES.get(zone, []):
        if voisin == sortie:
            return c
    return None


def dijkstra(depart, pmr):
    """Plus courtes distances depuis `depart` vers tous les noeuds.

    Si pmr = True, on interdit les couloirs non accessibles
    (escaliers ou trop etroits) : c'est le filtre PMR de l'innovation B.
    Retourne un dictionnaire {noeud: distance_en_metres}.
    """
    dist = {n: math.inf for n in GRAPHE["noeuds"]}
    dist[depart] = 0
    visites = set()
    while True:
        # Noeud non visite avec la plus petite distance.
        courant, dmin = None, math.inf
        for n, d in dist.items():
            if n not in visites and d < dmin:
                courant, dmin = n, d
        if courant is None:
            break
        visites.add(courant)
        for voisin, c in ARETES.get(courant, []):
            if pmr and not c["accessible_pmr"]:
                continue                      # interdit aux PMR
            nd = dmin + c["distance"]
            if nd < dist[voisin]:
                dist[voisin] = nd
    return dist


def sortie_la_plus_proche(zone, pmr):
    """La sortie la plus proche (c'est 'l'itineraire initial' de reference)."""
    dist = dijkstra(zone, pmr)
    candidates = [(dist[s], s) for s in SORTIES if dist[s] < math.inf]
    return min(candidates)[1] if candidates else None


# ---------------------------------------------------------------- scenarios
# Les effectifs de depart sont ceux de l'exemple du contrat de donnees
# (DATA_CONTRACT.md) : A 12 000, B 11 000, C 13 000, D 10 000 personnes.
BASE = {"A": (12000, 100), "B": (11000, 120), "C": (13000, 90), "D": (10000, 110)}
TOUT_DISPO = {"S1": "available", "S2": "available", "S3": "available"}

SCENARIOS = {
    "1": {"nom": "Foule normale",
          "effectifs": dict(BASE),
          "sorties": dict(TOUT_DISPO)},
    "2": {"nom": "Zone C saturee",
          "effectifs": {**BASE, "C": (14500, 90)},   # C = 91 % -> rouge
          "sorties": dict(TOUT_DISPO)},
    "3": {"nom": "Sortie S3 bloquee",
          "effectifs": dict(BASE),
          "sorties": {**TOUT_DISPO, "S3": "blocked"}},
    "4": {"nom": "S1 et S2 encombrees, pression sur S3",
          "effectifs": dict(BASE),
          "sorties": {**TOUT_DISPO, "S1": "congested", "S2": "congested"}},
}


# ------------------------------------------------------------- affectation
def debit_effectif(sortie, etats):
    """Debit reel d'une sortie selon son etat."""
    if etats[sortie] == "blocked":
        return 0
    if etats[sortie] == "congested":
        return DEBIT_SORTIE // 2
    return DEBIT_SORTIE


def affecter_smartexit(effectifs, etats):
    """Choisit une sortie pour chaque groupe (zone x profil).

    Regles SmartExit :
      - les PMR sont affectes EN PREMIER (priorite) ;
      - un PMR ne prend que des couloirs accessibles ;
      - une sortie bloquee est exclue, une sortie encombree coute plus cher ;
      - le cout = temps de marche + attente estimee a la sortie ;
      - sur S3, la foule standard ne peut pas depasser
        (capacite - reserve PMR) : le reste est redirige ailleurs.
    Retourne (groupes, alertes). Chaque groupe est un dictionnaire.
    """
    groupes, alertes = [], []
    file_assignee = {s: 0 for s in SORTIES}      # personnes deja envoyees
    std_vers_s3 = 0
    plafond_std_s3 = CAPACITE_SORTIE["S3"] - RESERVE_PMR_S3   # 20 724

    # Ordre : d'abord tous les PMR, ensuite la foule standard.
    taches = [(z, "pmr") for z in ZONES] + [(z, "standard") for z in ZONES]
    for zone, profil in taches:
        total, pmr = effectifs[zone]
        nombre = pmr if profil == "pmr" else total - pmr
        if nombre == 0:
            continue
        dist = dijkstra(zone, pmr=(profil == "pmr"))
        meilleur, meilleur_cout = None, math.inf
        for s in SORTIES:
            if etats[s] == "blocked" or dist[s] == math.inf:
                continue
            if profil == "standard" and s == "S3" \
                    and std_vers_s3 + nombre > plafond_std_s3:
                # La reserve PMR serait mangee : on refuse S3 pour ce groupe.
                if s == min((dist[x], x) for x in SORTIES
                            if etats[x] != "blocked")[1]:
                    alertes.append(("RESERVE_PMR_MENACEE", "S3"))
                continue
            cout = dist[s] / VITESSE[profil] \
                + file_assignee[s] / debit_effectif(s, etats) * TICK_S
            if cout < meilleur_cout:
                meilleur, meilleur_cout = s, cout
        groupes.append({"zone": zone, "profil": profil, "effectif": nombre,
                        "sortie": meilleur,
                        "distance": dist[meilleur] if meilleur else None,
                        "vitesse": VITESSE[profil]})
        if meilleur:
            file_assignee[meilleur] += nombre
            if profil == "standard" and meilleur == "S3":
                std_vers_s3 += nombre

    # Alertes de situation (detectees des le premier snapshot, delai 0).
    for z in ZONES:
        if effectifs[z][0] / CAPACITE_ZONE[z] * 100 >= 85:
            alertes.append(("ZONE_SATUREE", z))
    for s in SORTIES:
        if etats[s] == "blocked":
            alertes.append(("SORTIE_BLOQUEE", s))
            if CONFIG["sorties"][s]["accessible_pmr"]:
                alertes.append(("SORTIE_ACCESSIBLE_BLOQUEE", s))
    return groupes, alertes


def affecter_classique(effectifs, etats):
    """Strategie classique : la sortie la plus proche, point.

    Aucun profil PMR (les PMR sont traites comme tout le monde, escaliers
    compris, vitesse standard), aucune capacite reservee, la congestion
    est ignoree. Seule une sortie bloquee force la deuxieme plus proche.
    """
    groupes = []
    for zone in ZONES:
        total, pmr = effectifs[zone]
        dist = dijkstra(zone, pmr=False)        # aucun filtre PMR
        choix = None
        for _, s in sorted((dist[s], s) for s in SORTIES):
            if etats[s] != "blocked":
                choix = s
                break
        for profil, nombre in (("pmr", pmr), ("standard", total - pmr)):
            if nombre == 0:
                continue
            groupes.append({"zone": zone, "profil": profil,
                            "effectif": nombre, "sortie": choix,
                            "distance": dist[choix],
                            "vitesse": VITESSE["standard"]})  # meme vitesse
    return groupes, []                           # aucune alerte


# -------------------------------------------------------------- simulation
def simuler(effectifs, etats, strategie):
    """Fait evacuer le stade, pas par pas. Retourne les indicateurs."""
    if strategie == "smartexit":
        groupes, alertes = affecter_smartexit(effectifs, etats)
    else:
        groupes, alertes = affecter_classique(effectifs, etats)

    # Etat de chaque groupe : encore dans la zone / en file a la sortie / sorti.
    for g in groupes:
        g["restant"] = g["effectif"]     # encore dans la zone
        g["file"] = 0                    # arrives a la sortie, en attente
        g["sortis"] = 0
        if g["sortie"] is None:
            g["pas"] = None              # aucun itineraire : bloque
        else:
            # Nombre de pas pour marcher jusqu'a la sortie.
            g["pas"] = math.ceil(g["distance"] / (g["vitesse"] * TICK_S))

    total_personnes = sum(g["effectif"] for g in groupes)
    non_evacues = sum(g["effectif"] for g in groupes if g["sortie"] is None)
    a_evacuer = total_personnes - non_evacues

    occ_max_zone = {z: effectifs[z][0] / CAPACITE_ZONE[z] * 100 for z in ZONES}
    file_max_sortie = {s: 0 for s in SORTIES}
    temps_total, temps_pmr = None, None
    tick = 0
    while True:
        # 1) Les groupes marchent : apres leur temps de marche, ils
        #    arrivent a la sortie par paquets de DEBIT_COULOIR.
        for g in groupes:
            if g["sortie"] is not None and tick >= g["pas"] and g["restant"] > 0:
                paquet = min(g["restant"], DEBIT_COULOIR)
                g["restant"] -= paquet
                g["file"] += paquet
        # 2) Chaque sortie laisse sortir jusqu'a son debit.
        for s in SORTIES:
            budget = debit_effectif(s, etats)
            presents = [g for g in groupes if g["sortie"] == s and g["file"] > 0]
            if strategie == "smartexit":
                presents.sort(key=lambda g: g["profil"] != "pmr")  # PMR d'abord
            for g in presents:
                if budget <= 0:
                    break
                n = min(g["file"], budget)
                g["file"] -= n
                g["sortis"] += n
                budget -= n
            file_max_sortie[s] = max(file_max_sortie[s],
                                     sum(g["file"] for g in groupes
                                         if g["sortie"] == s))
        # 3) Mesures.
        for z in ZONES:
            dedans = sum(g["restant"] for g in groupes if g["zone"] == z)
            occ_max_zone[z] = max(occ_max_zone[z],
                                  dedans / CAPACITE_ZONE[z] * 100)
        sortis_total = sum(g["sortis"] for g in groupes)
        sortis_pmr = sum(g["sortis"] for g in groupes if g["profil"] == "pmr")
        total_pmr = sum(g["effectif"] for g in groupes if g["profil"] == "pmr")
        pmr_bloques = sum(g["effectif"] for g in groupes
                          if g["profil"] == "pmr" and g["sortie"] is None)
        if temps_pmr is None and sortis_pmr == total_pmr - pmr_bloques \
                and pmr_bloques == 0:
            temps_pmr = (tick + 1) * TICK_S
        if sortis_total >= a_evacuer:
            temps_total = (tick + 1) * TICK_S
            break
        tick += 1
        if tick > 100000:                # securite anti-boucle infinie
            raise RuntimeError("Simulation trop longue")

    # Personnes redirigees = envoyees ailleurs que vers leur sortie
    # la plus proche pour leur profil.
    redirigees = 0
    pmr_via_escaliers = 0
    for g in groupes:
        proche = sortie_la_plus_proche(g["zone"],
                                       pmr=(g["profil"] == "pmr"
                                            and strategie == "smartexit"))
        if g["sortie"] is not None and g["sortie"] != proche:
            redirigees += g["effectif"]
        if g["profil"] == "pmr" and g["sortie"] is not None:
            c = couloir_entre(g["zone"], g["sortie"])
            if c is not None and not c["accessible_pmr"]:
                pmr_via_escaliers += g["effectif"]

    return {
        "temps_total_s": temps_total,
        "temps_pmr_s": temps_pmr,
        "occupation_max_zone_pct": round(max(occ_max_zone.values()), 1),
        "file_max_sortie": max(file_max_sortie.values()),
        "redirigees": redirigees,
        "nb_alertes": len(alertes),
        "alertes": alertes,
        "non_evacues": non_evacues,
        "pmr_via_escaliers": pmr_via_escaliers,
        "groupes": groupes,
    }


def formater_temps(secondes):
    """180 -> '3 min 00 s'. None -> 'non termine'."""
    if secondes is None:
        return "non termine"
    return f"{secondes // 60} min {secondes % 60:02d} s"


# -------------------------------------------------------------------- main
def main():
    lignes = []
    for num, sc in SCENARIOS.items():
        for strategie in ("smartexit", "classique"):
            r = simuler(sc["effectifs"], sc["sorties"], strategie)
            lignes.append({"scenario": num, "nom": sc["nom"],
                           "strategie": strategie, **r})
            print(f"Scenario {num} ({sc['nom']}) - {strategie:9s} : "
                  f"total {formater_temps(r['temps_total_s'])}, "
                  f"PMR {formater_temps(r['temps_pmr_s'])}, "
                  f"redirigees {r['redirigees']}, "
                  f"alertes {r['nb_alertes']}, "
                  f"non evacues {r['non_evacues']}, "
                  f"PMR via escaliers {r['pmr_via_escaliers']}")

    # Fichier CSV (pour Excel et pour le rapport).
    with open(DOSSIER / "resultats_benchmark.csv", "w", newline="",
              encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["scenario", "nom", "strategie", "temps_total_s",
                    "temps_pmr_s", "occupation_max_zone_pct",
                    "file_max_sortie", "redirigees", "nb_alertes",
                    "non_evacues", "pmr_via_escaliers"])
        for l in lignes:
            w.writerow([l["scenario"], l["nom"], l["strategie"],
                        l["temps_total_s"], l["temps_pmr_s"],
                        l["occupation_max_zone_pct"], l["file_max_sortie"],
                        l["redirigees"], l["nb_alertes"], l["non_evacues"],
                        l["pmr_via_escaliers"]])

    # Fichier Markdown (tableau pret pour le rapport).
    with open(DOSSIER / "resultats_benchmark.md", "w", encoding="utf-8") as f:
        f.write("# SmartExit - Resultats du benchmark (Membre 5)\n\n")
        f.write("Memes scenarios, memes indicateurs, deux strategies. "
                "Hypotheses : debit de sortie 120 personnes / 5 s "
                "(moitie si encombree), debit de couloir 400 personnes / 5 s "
                "et par groupe, vitesses 1,2 m/s (standard) et 0,5 m/s (PMR).\n\n")
        f.write("| Scenario | Strategie | Temps total | Temps PMR | "
                "Occupation max zone | File max a une sortie | "
                "Personnes redirigees | Alertes | Non evacues | "
                "PMR via escaliers |\n")
        f.write("|---|---|---|---|---|---|---|---|---|---|\n")
        for l in lignes:
            f.write(f"| {l['scenario']} - {l['nom']} | {l['strategie']} | "
                    f"{formater_temps(l['temps_total_s'])} | "
                    f"{formater_temps(l['temps_pmr_s'])} | "
                    f"{l['occupation_max_zone_pct']} % | "
                    f"{l['file_max_sortie']} | {l['redirigees']} | "
                    f"{l['nb_alertes']} | {l['non_evacues']} | "
                    f"{l['pmr_via_escaliers']} |\n")
    print("\nFichiers ecrits : resultats_benchmark.csv et resultats_benchmark.md")


if __name__ == "__main__":
    main()
