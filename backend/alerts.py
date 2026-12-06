"""Systeme d'alertes (fonctionnalite F6).

Regle anti-spam : une alerte n'est emise que lors d'un CHANGEMENT d'etat
(vert -> orange, orange -> rouge, disponible -> bloquee...), pas a chaque message.
"""
from dataclasses import dataclass, field

CRITIQUE, AVERTISSEMENT, INFO = "critique", "avertissement", "info"

# Normalisation des statuts de sortie : le contrat JSON dit "blocked",
# le cahier des charges dit "bloquee". On accepte les deux.
STATUTS_SORTIE = {
    "disponible": "disponible", "available": "disponible", "free": "disponible",
    "open": "disponible", "ok": "disponible",
    "encombree": "encombree", "encombrée": "encombree", "congested": "encombree", "busy": "encombree",
    "bloquee": "bloquee", "bloquée": "bloquee", "blocked": "bloquee", "closed": "bloquee",
}


def normaliser_statut(statut: str) -> str:
    s = str(statut).strip().lower()
    if s not in STATUTS_SORTIE:
        raise ValueError(f"Statut de sortie inconnu : {statut!r}")
    return STATUTS_SORTIE[s]


def calcul_occupation(count: int, capacite: int) -> float:
    """Occupation (%) = Personnes / Capacite x 100 (formule commune du projet)."""
    return round(count / capacite * 100, 1)


def etat_zone(count: int, capacite: int, seuils: dict) -> str:
    """Compare en entiers (count*100 vs seuil*capacite) : pas d'erreur d'arrondi.
    Ex. zone de 15 975 : 13 578 -> orange (84,996 %), 13 579 -> rouge (fiche technique, section 5)."""
    if count * 100 >= seuils["rouge"] * capacite:
        return "rouge"
    if count * 100 >= seuils["orange"] * capacite:
        return "orange"
    return "vert"


@dataclass
class Alerte:
    type: str
    severite: str
    cible: str
    message: str
    pmr: bool = False

    def to_dict(self) -> dict:
        return {"type": self.type, "severite": self.severite, "cible": self.cible,
                "message": self.message, "pmr": self.pmr}


@dataclass
class AlertManager:
    graph: dict
    _etat_zones: dict = field(default_factory=dict)
    _statut_sorties: dict = field(default_factory=dict)
    _reserve_menacee: dict = field(default_factory=dict)

    def reset(self):
        self._etat_zones.clear()
        self._statut_sorties.clear()
        self._reserve_menacee.clear()

    # -- zones ------------------------------------------------------------------
    def evaluer_zone(self, zone: str, count: int, pmr_count: int, occupation: float, etat: str) -> list:
        precedent = self._etat_zones.get(zone, "vert")
        self._etat_zones[zone] = etat
        if etat == precedent:
            return []
        z = self.graph["zones"][zone]
        nom = f"Zone {zone} ({z['nom']})"
        alertes = []
        if etat == "rouge":
            alertes.append(Alerte("ZONE_SATUREE", CRITIQUE, zone,
                                  f"{nom} saturee : {occupation:.0f} % ({count}/{z['capacite']}). Recalcul des itineraires."))
            if z.get("type") == "couloir":
                alertes.append(Alerte("COULOIR_PMR_SATURE", CRITIQUE, zone,
                                      f"Couloir PMR sature : {nom}. Rediriger la foule standard pour liberer le passage.",
                                      pmr=True))
            if pmr_count > 0:
                alertes.append(Alerte("PMR_EN_ZONE_SATUREE", CRITIQUE, zone,
                                      f"{pmr_count} PMR presents dans {nom} saturee : prioriser leur evacuation.",
                                      pmr=True))
        elif etat == "orange":
            if precedent == "vert":
                alertes.append(Alerte("ZONE_CHARGEE", AVERTISSEMENT, zone,
                                      f"{nom} chargee : {occupation:.0f} %. Preparation d'une redirection."))
            else:  # rouge -> orange
                alertes.append(Alerte("ZONE_EN_BAISSE", INFO, zone, f"{nom} repasse a {occupation:.0f} % (orange)."))
        else:  # retour au vert
            alertes.append(Alerte("ZONE_NORMALE", INFO, zone, f"{nom} revenue a la normale ({occupation:.0f} %)."))
        return alertes

    # -- sorties ----------------------------------------------------------------
    def evaluer_sortie(self, sortie: str, statut: str) -> list:
        precedent = self._statut_sorties.get(sortie, "disponible")
        self._statut_sorties[sortie] = statut
        if statut == precedent:
            return []
        s = self.graph["sorties"][sortie]
        nom = f"Sortie {sortie} ({s['nom']})"
        accessible = s.get("accessible_pmr", False)
        if statut == "bloquee":
            alertes = [Alerte("SORTIE_BLOQUEE", CRITIQUE, sortie, f"{nom} bloquee : exclue des itineraires.")]
            if accessible:
                alertes.append(Alerte("SORTIE_ACCESSIBLE_BLOQUEE", CRITIQUE, sortie,
                                      f"Sortie accessible bloquee : {nom}. Trouver une autre sortie accessible pour les PMR.",
                                      pmr=True))
            return alertes
        if statut == "encombree":
            return [Alerte("SORTIE_ENCOMBREE", AVERTISSEMENT, sortie,
                           f"{nom} encombree : flux a repartir.", pmr=accessible)]
        return [Alerte("SORTIE_DISPONIBLE", INFO, sortie, f"{nom} de nouveau disponible.")]

    # -- capacite reservee PMR (innovation B) -----------------------------------
    def evaluer_reserve_pmr(self, flux_standard: dict) -> list:
        """flux_standard = {"S3": 72, ...} : personnes standard dirigees vers chaque sortie (envoye par le moteur)."""
        alertes = []
        for sortie, flux in (flux_standard or {}).items():
            s = self.graph["sorties"].get(sortie)
            if not s or not s.get("reserve_pmr"):
                continue
            limite = s["capacite"] - s["reserve_pmr"]
            menacee = flux >= limite
            if menacee and not self._reserve_menacee.get(sortie):
                alertes.append(Alerte("RESERVE_PMR_MENACEE", AVERTISSEMENT, sortie,
                                      f"{flux} personnes standard dirigees vers {sortie} (limite {limite}) : "
                                      f"rediriger la foule standard pour proteger les {s['reserve_pmr']} places PMR.",
                                      pmr=True))
            self._reserve_menacee[sortie] = menacee
        return alertes
