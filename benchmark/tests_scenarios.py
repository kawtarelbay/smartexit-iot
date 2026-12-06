# -*- coding: utf-8 -*-
"""
SmartExit - Membre 5 : tests des 4 scenarios.

Ces tests verifient les RESULTATS ATTENDUS du plan du groupe (section 9),
pas seulement que le code tourne :
  - un PMR n'est jamais envoye vers un couloir non accessible ;
  - une sortie bloquee n'est jamais utilisee ;
  - la zone saturee declenche son alerte ;
  - la sortie accessible bloquee declenche l'alerte speciale PMR ;
  - la capacite reservee PMR sur S3 n'est jamais depassee ;
  - la strategie classique, elle, envoie bien des PMR dans les escaliers
    (c'est exactement le defaut que SmartExit corrige).

Lancement : python3 tests_scenarios.py
"""

import evacuation_simulator as es

ECHECS = []


def verifier(condition, message):
    """Affiche OK ou ECHEC et memorise les echecs."""
    print(("  OK   " if condition else "  ECHEC") + " " + message)
    if not condition:
        ECHECS.append(message)


def std_vers_s3(resultat):
    """Nombre de personnes standard envoyees vers S3 dans un resultat."""
    return sum(g["effectif"] for g in resultat["groupes"]
               if g["profil"] == "standard" and g["sortie"] == "S3")


print("Scenario 1 - Foule normale")
r = es.simuler(es.SCENARIOS["1"]["effectifs"], es.SCENARIOS["1"]["sorties"],
               "smartexit")
verifier(r["non_evacues"] == 0, "tout le monde est evacue")
verifier(r["pmr_via_escaliers"] == 0, "aucun PMR vers un escalier")
verifier(r["temps_pmr_s"] is not None,
         "le temps d'evacuation PMR est mesure separement")

print("Scenario 2 - Zone C saturee")
r = es.simuler(es.SCENARIOS["2"]["effectifs"], es.SCENARIOS["2"]["sorties"],
               "smartexit")
verifier(("ZONE_SATUREE", "C") in r["alertes"],
         "alerte ZONE_SATUREE declenchee pour la zone C")
verifier(r["occupation_max_zone_pct"] >= 85,
         "occupation maximale >= 85 % (zone rouge)")
verifier(r["non_evacues"] == 0, "tout le monde est evacue malgre la saturation")

print("Scenario 3 - Sortie S3 bloquee")
r = es.simuler(es.SCENARIOS["3"]["effectifs"], es.SCENARIOS["3"]["sorties"],
               "smartexit")
verifier(all(g["sortie"] != "S3" for g in r["groupes"]),
         "aucun groupe n'utilise la sortie bloquee S3")
verifier(("SORTIE_ACCESSIBLE_BLOQUEE", "S3") in r["alertes"],
         "alerte speciale SORTIE_ACCESSIBLE_BLOQUEE declenchee")
verifier(r["pmr_via_escaliers"] == 0,
         "aucun PMR n'est renvoye vers un escalier")
verifier(r["non_evacues"] == 90,
         "les 90 PMR de la zone C sont signales non evacues "
         "(leur seul couloir accessible menait a S3)")

print("Scenario 4 - S1 et S2 encombrees, pression sur S3")
r = es.simuler(es.SCENARIOS["4"]["effectifs"], es.SCENARIOS["4"]["sorties"],
               "smartexit")
plafond = es.CAPACITE_SORTIE["S3"] - es.RESERVE_PMR_S3
verifier(std_vers_s3(r) <= plafond,
         f"foule standard vers S3 <= {plafond} (reserve PMR protegee)")
verifier(r["non_evacues"] == 0, "tout le monde est evacue")

print("Strategie classique - le defaut que SmartExit corrige")
r = es.simuler(es.SCENARIOS["1"]["effectifs"], es.SCENARIOS["1"]["sorties"],
               "classique")
verifier(r["pmr_via_escaliers"] > 0,
         "la strategie classique envoie des PMR vers des escaliers "
         f"({r['pmr_via_escaliers']} personnes) : elle ignore l'accessibilite")
verifier(r["nb_alertes"] == 0, "la strategie classique ne declenche aucune alerte")

print()
if ECHECS:
    print(f"{len(ECHECS)} test(s) en echec.")
    raise SystemExit(1)
print("Tous les tests passent.")
