"""
SmartExit - engine.py (Membre 2 : moteur intelligent, Dijkstra standard + PMR)

Ce que fait le moteur :
  - lit stadium_config.json et stadium_graph.json (aucune valeur en dur)
  - lance Dijkstra DEUX fois par zone : profil standard, puis profil PMR
    (le profil PMR exclut les escaliers, les couloirs non accessibles, les couloirs
     de moins de 1,5 m et, par defaut, les sorties non accessibles)
  - cout d'un couloir  = distance + alpha x congestion de la sortie atteinte
        congestion = poids du statut (available 0, congested 1) + charge / capacite
  - exclut les sorties bloquees
  - repartit la foule standard entre plusieurs sorties (proportionnel a capacite restante / cout)
  - applique la capacite reservee PMR : la foule standard ne peut jamais occuper
    plus de  capacite - max(reserve_pmr, PMR deja dirigees)  sur une sortie
  - estime les temps de trajet des deux profils (distance / vitesse)

Utilisation :
    from engine import Moteur
    moteur = Moteur()
    moteur.calculer_itineraire("C", "pmr", etat)   # etat = contenu de smartexit/state
    moteur.calculer_tout(etat)                      # message complet (contrat v1.0, section 3)

Demo : python engine.py --bloquees S1 --encombrees S2
"""
import heapq
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

BASE = Path(__file__).resolve().parent

ALPHA_DEFAUT = 100.0                                  # poids de la congestion (en metres equivalents)
POIDS_STATUT = {"available": 0.0, "congested": 1.0}   # "blocked" = sortie exclue
PROFILS = ("standard", "pmr")


def charger_json(nom: str) -> dict:
    with open(BASE / nom, encoding="utf-8") as f:
        return json.load(f)


class Moteur:
    def __init__(self, config: Optional[dict] = None, graphe: Optional[dict] = None,
                 alpha: float = ALPHA_DEFAUT, exiger_sortie_accessible: bool = True):
        """
        exiger_sortie_accessible=True : un itineraire PMR doit aussi finir sur une sortie
        marquee accessible_pmr dans stadium_config.json (en plus des couloirs accessibles).
        """
        self.config = config if config is not None else charger_json("stadium_config.json")
        self.graphe = graphe if graphe is not None else charger_json("stadium_graph.json")
        self.alpha = alpha
        self.exiger_sortie_accessible = exiger_sortie_accessible
        self.zones: Dict[str, dict] = self.config["zones"]
        self.sorties: Dict[str, dict] = self.config["sorties"]
        self.vitesse: Dict[str, float] = self.config["vitesses_m_s"]
        self.largeur_min: Dict[str, float] = self.config["largeur_min_m"]
        self.adj: Dict[str, List[dict]] = {}
        for c in self.graphe["couloirs"]:
            self.adj.setdefault(c["de"], []).append(c)
        problemes = self.valider()
        if problemes:
            raise ValueError("Donnees du stade incoherentes : " + " | ".join(problemes))

    # ------------------------------------------------------------------ validation
    def valider(self) -> List[str]:
        p = []
        noeuds = set(self.graphe.get("noeuds", []))
        attendus = set(self.zones) | set(self.sorties)
        if noeuds != attendus:
            p.append(f"noeuds du graphe {sorted(noeuds)} differents des zones et sorties de la config {sorted(attendus)}")
        for c in self.graphe["couloirs"]:
            for cle in ("de", "vers"):
                if c[cle] not in attendus:
                    p.append(f"couloir {c['de']}->{c['vers']} : noeud inconnu '{c[cle]}'")
            if c["vers"] not in self.sorties:
                p.append(f"couloir {c['de']}->{c['vers']} : la destination doit etre une sortie")
            if c.get("distance", 0) <= 0:
                p.append(f"couloir {c['de']}->{c['vers']} : distance invalide")
        for z in self.zones:
            if z not in self.adj:
                p.append(f"zone {z} sans couloir")
        return p

    # ------------------------------------------------------------------ outils
    def _corridor_ok(self, cor: dict, profil: str, statuts: Dict[str, str]) -> bool:
        v = cor["vers"]
        if statuts.get(v, "available") == "blocked":
            return False
        if profil == "pmr":
            if cor["escaliers"] or not cor["accessible_pmr"]:
                return False
            if cor["largeur"] < self.largeur_min["pmr"]:
                return False
            if self.exiger_sortie_accessible and not self.sorties[v].get("accessible_pmr"):
                return False
        elif cor["largeur"] < self.largeur_min["standard"]:
            return False
        return True

    def _congestion(self, sortie: str, statuts: Dict[str, str], charges: Dict[str, int]) -> float:
        base = POIDS_STATUT.get(statuts.get(sortie, "available"), 0.0)
        return base + charges.get(sortie, 0) / self.sorties[sortie]["capacite"]

    def _dijkstra(self, source: str, profil: str, statuts: Dict[str, str],
                  charges: Dict[str, int]) -> Dict[str, dict]:
        """Dijkstra depuis une zone. Retourne, pour chaque sortie atteignable, le meilleur chemin."""
        cout = {source: 0.0}
        dist_m = {source: 0.0}
        prec: Dict[str, str] = {}
        file = [(0.0, source)]
        fini = set()
        while file:
            c, u = heapq.heappop(file)
            if u in fini:
                continue
            fini.add(u)
            if u in self.sorties:        # une sortie est un terminus
                continue
            for cor in self.adj.get(u, []):
                if not self._corridor_ok(cor, profil, statuts):
                    continue
                v = cor["vers"]
                poids = cor["distance"] + self.alpha * self._congestion(v, statuts, charges)
                nc = c + poids
                if v not in cout or nc < cout[v] - 1e-12:
                    cout[v] = nc
                    dist_m[v] = dist_m[u] + cor["distance"]
                    prec[v] = u
                    heapq.heappush(file, (nc, v))
        resultat = {}
        for s in self.sorties:
            if s in fini and s != source:
                chemin = [s]
                while chemin[-1] != source:
                    chemin.append(prec[chemin[-1]])
                resultat[s] = {"cout": cout[s], "distance_m": dist_m[s], "chemin": chemin[::-1]}
        return resultat

    @staticmethod
    def _repartir_proportionnel(n: int, couts: Dict[str, float],
                                restes: Dict[str, int]) -> Tuple[Dict[str, int], int]:
        """Repartit n personnes : poids = capacite restante / cout, plafonne par la capacite restante."""
        alloc = {e: 0 for e in couts}
        restant = n
        while restant > 0:
            actifs = [e for e in couts if restes[e] - alloc[e] > 0]
            if not actifs:
                break
            poids = {e: (restes[e] - alloc[e]) / max(couts[e], 1e-9) for e in actifs}
            total = sum(poids.values())
            parts = {e: min(int(restant * poids[e] / total), restes[e] - alloc[e]) for e in actifs}
            donne = sum(parts.values())
            if donne == 0:               # reste de l'arrondi : une personne a la fois, la sortie la plus attractive
                e = max(actifs, key=lambda x: (poids[x], x))
                parts[e] = 1
                donne = 1
            for e, k in parts.items():
                alloc[e] += k
            restant -= donne
        return alloc, restant

    def _lire_etat(self, etat: Optional[dict]) -> Tuple[Dict[str, dict], Dict[str, str]]:
        """Accepte smartexit/state (zones + sorties) ou un snapshot capteur (zones + exits_status)."""
        if etat is None:
            return ({z: {"count": 0, "pmr_count": 0} for z in self.zones},
                    {s: "available" for s in self.sorties})
        zones = {z["zone_id"]: z for z in etat.get("zones", [])}
        manquantes = [z for z in self.zones if z not in zones]
        if manquantes:
            raise ValueError(f"etat incomplet : zones manquantes {manquantes}")
        if "exits_status" in etat:
            statuts = dict(etat["exits_status"])
        else:
            statuts = {s["sortie"]: s["statut"] for s in etat.get("sorties", [])}
        for s, st in statuts.items():
            if st not in ("available", "congested", "blocked"):
                raise ValueError(f"statut inconnu pour {s} : {st}")
        return zones, statuts

    def _fiche(self, zone: str, profil: str, route: dict, sortie: str, personnes: int,
               repartition: Optional[Dict[str, int]] = None) -> dict:
        fiche = {"zone_depart": zone, "profil": profil, "statut": "ok", "chemin": route["chemin"],
                 "sortie": sortie, "distance_m": route["distance_m"],
                 "temps_s": round(route["distance_m"] / self.vitesse[profil]),
                 "cout": round(route["cout"], 1), "personnes": personnes}
        if repartition is not None:
            fiche["repartition"] = repartition
        return fiche

    def _fiche_vide(self, zone: str, profil: str, personnes: int, raison: str) -> dict:
        return {"zone_depart": zone, "profil": profil, "statut": "aucun_itineraire", "chemin": [],
                "sortie": None, "distance_m": None, "temps_s": None, "cout": None,
                "personnes": personnes, "raison": raison}

    # ------------------------------------------------------------------ planification complete
    def planifier(self, etat: Optional[dict] = None) -> dict:
        zones_etat, statuts = self._lire_etat(etat)
        charges = {s: 0 for s in self.sorties}      # PMR + standard : sert au calcul de congestion
        pmr_charge = {s: 0 for s in self.sorties}
        std_charge = {s: 0 for s in self.sorties}
        itineraires: Dict[Tuple[str, str], dict] = {}
        temps_max = {"standard": 0, "pmr": 0}
        non_assignes = 0

        # 1) PMR d'abord : ils sont lents et prioritaires sur la capacite reservee
        for z in sorted(self.zones):
            n_pmr = zones_etat[z]["pmr_count"]
            routes = self._dijkstra(z, "pmr", statuts, charges)
            if not routes:
                itineraires[(z, "pmr")] = self._fiche_vide(
                    z, "pmr", n_pmr, "aucun couloir accessible vers une sortie ouverte")
                continue
            s = min(routes, key=lambda e: (routes[e]["cout"], e))
            pmr_charge[s] += n_pmr
            charges[s] += n_pmr
            fiche = self._fiche(z, "pmr", routes[s], s, n_pmr)
            itineraires[(z, "pmr")] = fiche
            if n_pmr > 0:
                temps_max["pmr"] = max(temps_max["pmr"], fiche["temps_s"])

        # 2) Standard : zones les plus chargees d'abord
        n_std = {z: max(0, zones_etat[z]["count"] - zones_etat[z]["pmr_count"]) for z in self.zones}
        for z in sorted(self.zones, key=lambda x: (-n_std[x], x)):
            n = n_std[z]
            routes = self._dijkstra(z, "standard", statuts, charges)
            if not routes:
                itineraires[(z, "standard")] = self._fiche_vide(
                    z, "standard", n, "toutes les sorties atteignables sont bloquees")
                non_assignes += n
                continue
            restes = {e: max(0, self.sorties[e]["capacite"]
                             - max(self.sorties[e].get("reserve_pmr", 0), pmr_charge[e]) - std_charge[e])
                      for e in routes}
            couts = {e: routes[e]["cout"] for e in routes}
            alloc, reste_n = self._repartir_proportionnel(n, couts, restes)
            for e, k in alloc.items():
                std_charge[e] += k
                charges[e] += k
            non_assignes += reste_n
            principal = max(routes, key=lambda e: (alloc[e], -couts[e], e))
            repartition = {e: k for e, k in sorted(alloc.items()) if k > 0}
            itineraires[(z, "standard")] = self._fiche(z, "standard", routes[principal], principal, n, repartition)
            for e in repartition:
                temps_max["standard"] = max(temps_max["standard"],
                                            round(routes[e]["distance_m"] / self.vitesse["standard"]))

        return {"itineraires": itineraires, "flux_standard": std_charge, "flux_pmr": pmr_charge,
                "non_assignes": non_assignes, "temps_evacuation_s": temps_max}

    # ------------------------------------------------------------------ API publique
    def calculer_itineraire(self, zone_depart: str, profil: str = "standard",
                            etat: Optional[dict] = None) -> dict:
        """Itineraire d'une zone pour un profil ('standard' ou 'pmr'), compte tenu de l'etat du stade."""
        if zone_depart not in self.zones:
            raise ValueError(f"zone inconnue '{zone_depart}' (attendu : {sorted(self.zones)})")
        if profil not in PROFILS:
            raise ValueError(f"profil inconnu '{profil}' (attendu : {', '.join(PROFILS)})")
        return self.planifier(etat)["itineraires"][(zone_depart, profil)]

    def calculer_tout(self, etat: Optional[dict] = None) -> dict:
        """Message complet moteur -> backend / dashboard (contrat v1.0, section 3)."""
        plan = self.planifier(etat)
        liste = [plan["itineraires"][(z, p)] for z in sorted(self.zones) for p in PROFILS]
        return {"itineraires": liste,
                "flux_standard": dict(plan["flux_standard"]),
                "flux_pmr": dict(plan["flux_pmr"]),
                "non_assignes": plan["non_assignes"],
                "temps_evacuation_s": plan["temps_evacuation_s"]}


# ---------------------------------------------------------------------- demo en ligne de commande
if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="Demo du moteur sur l'exemple du contrat")
    ap.add_argument("--bloquees", default="", help="sorties bloquees, ex. S1,S3")
    ap.add_argument("--encombrees", default="", help="sorties encombrees, ex. S2")
    ap.add_argument("--alpha", type=float, default=ALPHA_DEFAUT)
    args = ap.parse_args()

    moteur = Moteur(alpha=args.alpha)
    statuts = {s: "available" for s in moteur.sorties}
    for s in filter(None, args.bloquees.split(",")):
        statuts[s] = "blocked"
    for s in filter(None, args.encombrees.split(",")):
        statuts[s] = "congested"
    etat = {"zones": [{"zone_id": z, "count": c, "pmr_count": p} for z, c, p in
                      (("A", 12000, 100), ("B", 11000, 120), ("C", 13000, 90), ("D", 10000, 110))],
            "exits_status": statuts}
    print("Sorties :", statuts)
    res = moteur.calculer_tout(etat)
    for it in res["itineraires"]:
        if it["statut"] == "ok":
            extra = f"  repartition={it['repartition']}" if "repartition" in it else ""
            print(f"  {it['zone_depart']} {it['profil']:8s} {'->'.join(it['chemin']):7s} {it['temps_s']:4d} s{extra}")
        else:
            print(f"  {it['zone_depart']} {it['profil']:8s} AUCUN ITINERAIRE ({it['raison']})")
    print("flux_standard :", res["flux_standard"], "| flux_pmr :", res["flux_pmr"])
    print("non assignes  :", res["non_assignes"], "| temps d'evacuation (s) :", res["temps_evacuation_s"])
