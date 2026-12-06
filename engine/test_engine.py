"""
Tests unitaires du moteur (Membre 2).   Lancer :  python -m unittest test_engine -v
"""
import copy
import unittest

from engine import Moteur, charger_json

CONFIG = charger_json("stadium_config.json")
GRAPHE = charger_json("stadium_graph.json")


def etat(counts=(0, 0, 0, 0), pmr=(0, 0, 0, 0), statuts=None):
    return {"zones": [{"zone_id": z, "count": c, "pmr_count": p} for z, c, p in zip("ABCD", counts, pmr)],
            "exits_status": statuts or {"S1": "available", "S2": "available", "S3": "available"}}


def mini_stade(cap_s2=100, cap_s3=100, reserve=30):
    """Stade minimal = exemple du PDF : S3 (100 places, 30 reservees), S2 (100 places)."""
    config = {
        "seuils": {"orange": 60, "rouge": 85}, "vitesses_m_s": {"standard": 1.2, "pmr": 0.5},
        "largeur_min_m": {"standard": 1.0, "pmr": 1.5},
        "zones": {"A": {"capacite": 1000}},
        "sorties": {"S2": {"accessible_pmr": False, "capacite": cap_s2, "reserve_pmr": 0},
                    "S3": {"accessible_pmr": True, "capacite": cap_s3, "reserve_pmr": reserve}},
    }
    graphe = {"noeuds": ["A", "S2", "S3"], "couloirs": [
        {"de": "A", "vers": "S3", "distance": 50, "largeur": 3.0, "escaliers": False, "accessible_pmr": True},
        {"de": "A", "vers": "S2", "distance": 120, "largeur": 3.0, "escaliers": False, "accessible_pmr": True}]}
    return Moteur(config=config, graphe=graphe)


def etat_mini(count, pmr=0, statuts=None):
    return {"zones": [{"zone_id": "A", "count": count, "pmr_count": pmr}],
            "exits_status": statuts or {"S2": "available", "S3": "available"}}


class TestDonnees(unittest.TestCase):
    def test_donnees_du_stade_coherentes(self):
        self.assertEqual(Moteur().valider(), [])

    def test_graphe_incoherent_refuse(self):
        g = copy.deepcopy(GRAPHE)
        g["couloirs"].append({"de": "A", "vers": "S9", "distance": 10, "largeur": 2, "escaliers": False, "accessible_pmr": True})
        with self.assertRaises(ValueError):
            Moteur(graphe=g)


class TestItineraires(unittest.TestCase):
    def setUp(self):
        self.m = Moteur()

    def test_signature_et_cles(self):
        r = self.m.calculer_itineraire("C", "standard", etat())
        for cle in ("zone_depart", "profil", "chemin", "sortie", "temps_s"):
            self.assertIn(cle, r)

    def test_exemple_du_contrat_C_vers_S3(self):
        std = self.m.calculer_itineraire("C", "standard", etat((0, 0, 1000, 0)))
        pmr = self.m.calculer_itineraire("C", "pmr", etat((0, 0, 1000, 0), (0, 0, 10, 0)))
        self.assertEqual(std["chemin"], ["C", "S3"])
        self.assertEqual(std["temps_s"], 75)      # 90 m / 1,2 m/s
        self.assertEqual(pmr["chemin"], ["C", "S3"])
        self.assertEqual(pmr["temps_s"], 180)     # 90 m / 0,5 m/s

    def test_pmr_jamais_par_escaliers_ni_couloir_non_accessible(self):
        interdits = {(c["de"], c["vers"]) for c in GRAPHE["couloirs"] if c["escaliers"] or not c["accessible_pmr"]}
        for statuts in ({}, {"S1": "blocked"}, {"S2": "congested"}, {"S3": "blocked"}):
            e = etat((5000, 5000, 5000, 5000), (50, 50, 50, 50),
                     {"S1": "available", "S2": "available", "S3": "available", **statuts})
            for z in "ABCD":
                r = self.m.calculer_itineraire(z, "pmr", e)
                if r["statut"] == "ok":
                    self.assertNotIn((z, r["sortie"]), interdits)

    def test_pmr_respecte_largeur_minimale(self):
        g = copy.deepcopy(GRAPHE)
        for c in g["couloirs"]:
            if (c["de"], c["vers"]) == ("C", "S3"):
                c["largeur"] = 1.4              # trop etroit pour un fauteuil
        m = Moteur(graphe=g)
        self.assertEqual(m.calculer_itineraire("C", "pmr", etat((0, 0, 10, 0)))["statut"], "aucun_itineraire")
        self.assertEqual(m.calculer_itineraire("C", "standard", etat((0, 0, 10, 0)))["statut"], "ok")

    def test_pmr_peut_etre_plus_long_que_standard(self):
        e = etat((0, 0, 1000, 0), (0, 0, 10, 0))
        self.assertGreater(self.m.calculer_itineraire("C", "pmr", e)["temps_s"],
                           self.m.calculer_itineraire("C", "standard", e)["temps_s"])

    def test_sortie_bloquee_exclue(self):
        e = etat((12000, 0, 0, 0), statuts={"S1": "blocked", "S2": "available", "S3": "available"})
        r = self.m.calculer_itineraire("A", "standard", e)
        self.assertEqual(r["sortie"], "S2")
        self.assertNotIn("S1", r["repartition"])

    def test_toutes_sorties_bloquees(self):
        e = etat((100, 0, 0, 0), statuts={"S1": "blocked", "S2": "blocked", "S3": "blocked"})
        for profil in ("standard", "pmr"):
            r = self.m.calculer_itineraire("A", profil, e)
            self.assertEqual(r["statut"], "aucun_itineraire")
            self.assertIsNone(r["sortie"])

    def test_sortie_encombree_penalisee(self):
        calme = self.m.planifier(etat((12000, 0, 0, 0)))["flux_standard"]
        encombre = self.m.planifier(etat((12000, 0, 0, 0), statuts={"S1": "available", "S2": "congested", "S3": "available"}))["flux_standard"]
        self.assertLess(encombre["S2"], calme["S2"])

    def test_alpha_nul_ignore_la_congestion(self):
        m0 = Moteur(alpha=0)
        a = m0.planifier(etat((12000, 0, 0, 0)))["flux_standard"]
        b = m0.planifier(etat((12000, 0, 0, 0), statuts={"S1": "available", "S2": "congested", "S3": "available"}))["flux_standard"]
        self.assertEqual(a, b)

    def test_zone_ou_profil_inconnus(self):
        with self.assertRaises(ValueError):
            self.m.calculer_itineraire("Z", "standard")
        with self.assertRaises(ValueError):
            self.m.calculer_itineraire("A", "enfant")

    def test_etat_incomplet_refuse(self):
        with self.assertRaises(ValueError):
            self.m.calculer_itineraire("A", "standard", {"zones": [{"zone_id": "A", "count": 1, "pmr_count": 0}], "exits_status": {}})

    def test_sans_etat_etat_neutre(self):
        self.assertEqual(self.m.calculer_itineraire("A", "standard")["statut"], "ok")

    def test_deterministe(self):
        e = etat((12000, 11000, 13000, 10000), (100, 120, 90, 110), {"S1": "blocked", "S2": "congested", "S3": "available"})
        self.assertEqual(self.m.calculer_tout(e), self.m.calculer_tout(e))

    def test_accepte_le_format_de_smartexit_state(self):
        e = {"zones": [{"zone_id": z, "count": 100, "pmr_count": 5} for z in "ABCD"],
             "sorties": [{"sortie": s, "statut": "available"} for s in ("S1", "S2", "S3")]}
        self.assertEqual(self.m.calculer_itineraire("A", "standard", e)["statut"], "ok")


class TestRepartitionEtReserve(unittest.TestCase):
    def test_conservation_des_personnes(self):
        m = Moteur()
        for statuts in ({}, {"S1": "blocked"}, {"S2": "congested"}, {"S3": "blocked"}):
            e = etat((12000, 11000, 13000, 10000), (100, 120, 90, 110),
                     {"S1": "available", "S2": "available", "S3": "available", **statuts})
            plan = m.planifier(e)
            total_std = sum(z["count"] - z["pmr_count"] for z in e["zones"])
            self.assertEqual(sum(plan["flux_standard"].values()) + plan["non_assignes"], total_std, statuts)

    def test_la_foule_repartie_entre_plusieurs_sorties(self):
        r = Moteur().calculer_itineraire("A", "standard", etat((12000, 0, 0, 0)))
        self.assertGreaterEqual(len(r["repartition"]), 2)

    def test_exemple_du_pdf_reserve_30_sur_100(self):
        """S3 : 100 places dont 30 reservees. La foule standard ne depasse jamais 70 sur S3."""
        m = mini_stade()
        plan = m.planifier(etat_mini(170))
        self.assertEqual(plan["flux_standard"]["S3"], 70)
        self.assertEqual(plan["flux_standard"]["S2"], 100)
        self.assertEqual(plan["non_assignes"], 0)

    def test_au_dela_de_la_capacite_personnes_non_assignees(self):
        plan = mini_stade().planifier(etat_mini(200))
        self.assertEqual(plan["flux_standard"]["S3"], 70)
        self.assertEqual(plan["non_assignes"], 30)

    def test_redirection_vers_S2_quand_S3_approche_de_70(self):
        plan = mini_stade().planifier(etat_mini(100))
        self.assertLessEqual(plan["flux_standard"]["S3"], 70)
        self.assertEqual(sum(plan["flux_standard"].values()), 100)

    def test_pmr_au_dela_de_la_reserve_reduisent_la_place_standard(self):
        plan = mini_stade().planifier(etat_mini(200, pmr=40))      # 40 PMR sur S3 > reserve 30
        self.assertEqual(plan["flux_pmr"]["S3"], 40)
        self.assertEqual(plan["flux_standard"]["S3"], 60)          # 100 - 40

    def test_la_reserve_protege_la_sortie_du_stade_reel(self):
        m = Moteur()
        e = etat((12000, 11000, 13000, 10000), (100, 120, 90, 110),
                 {"S1": "blocked", "S2": "available", "S3": "available"})
        plan = m.planifier(e)
        self.assertLessEqual(plan["flux_standard"]["S3"], 21300 - 576)


class TestLimitesDuModele(unittest.TestCase):
    """Ces tests documentent des limites de DONNEES (graphe + config), pas des bugs du code."""

    def test_pmr_zones_B_et_D_sans_itineraire_avec_la_config_actuelle(self):
        m = Moteur()
        e = etat((100, 100, 100, 100), (5, 5, 5, 5))
        self.assertEqual(m.calculer_itineraire("B", "pmr", e)["statut"], "aucun_itineraire")
        self.assertEqual(m.calculer_itineraire("D", "pmr", e)["statut"], "aucun_itineraire")

    def test_si_S2_etait_accessible_B_et_D_auraient_un_itineraire(self):
        c = copy.deepcopy(CONFIG)
        c["sorties"]["S2"]["accessible_pmr"] = True
        m = Moteur(config=c)
        e = etat((100, 100, 100, 100), (5, 5, 5, 5))
        self.assertEqual(m.calculer_itineraire("B", "pmr", e)["sortie"], "S2")
        self.assertEqual(m.calculer_itineraire("D", "pmr", e)["sortie"], "S2")

    def test_S3_bloquee_zone_C_pmr_sans_issue(self):
        e = etat((100, 100, 100, 100), (5, 5, 5, 5), {"S1": "available", "S2": "available", "S3": "blocked"})
        self.assertEqual(Moteur().calculer_itineraire("C", "pmr", e)["statut"], "aucun_itineraire")


if __name__ == "__main__":
    unittest.main()
