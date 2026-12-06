# SmartExit - Resultats du benchmark (Membre 5)

Memes scenarios, memes indicateurs, deux strategies. Hypotheses : debit de sortie 120 personnes / 5 s (moitie si encombree), debit de couloir 400 personnes / 5 s et par groupe, vitesses 1,2 m/s (standard) et 0,5 m/s (PMR).

| Scenario | Strategie | Temps total | Temps PMR | Occupation max zone | File max a une sortie | Personnes redirigees | Alertes | Non evacues | PMR via escaliers |
|---|---|---|---|---|---|---|---|---|---|
| 1 - Foule normale | smartexit | 15 min 35 s | 3 min 25 s | 81.4 % | 17400 | 9890 | 1 | 0 | 0 |
| 1 - Foule normale | classique | 17 min 05 s | 1 min 20 s | 81.4 % | 18810 | 0 | 0 | 0 | 110 |
| 2 - Zone C saturee | smartexit | 15 min 35 s | 3 min 25 s | 90.8 % | 17400 | 9890 | 2 | 0 | 0 |
| 2 - Zone C saturee | classique | 18 min 10 s | 1 min 20 s | 90.8 % | 19930 | 0 | 0 | 0 | 110 |
| 3 - Sortie S3 bloquee | smartexit | 18 min 30 s | non termine | 81.4 % | 20000 | 22800 | 2 | 90 | 0 |
| 3 - Sortie S3 bloquee | classique | 18 min 35 s | 9 min 35 s | 81.4 % | 20090 | 23000 | 0 | 0 | 90 |
| 4 - S1 et S2 encombrees, pression sur S3 | smartexit | 30 min 10 s | 3 min 30 s | 81.4 % | 19200 | 9890 | 1 | 0 | 0 |
| 4 - S1 et S2 encombrees, pression sur S3 | classique | 17 min 50 s | 1 min 20 s | 81.4 % | 18810 | 0 | 0 | 0 | 110 |
