# LOT 3 - Vérification indépendante du second plan rollover (avant déploiement)

Branche `serveur-configurable`, HEAD 289e74d, 30-11-2026. Vérificateur : n'a pas écrit ce code.
Fait : lecture de `rollover.py`, du déclencheur (`jobs.py`), du registre (`evidence.py`), de la commande (`cli.py`), des tests ; 28 tests lancés, tous verts (`test_rollover_v2`, `test_lot3_rollover`, `test_lot2_registry`, `test_lot2_fixes`) ; reproductions sur registres temporaires.
Non fait : le registre et le magasin de ticks de production n'ont pas été consultés. Les nombres de jours ci-dessous sont des estimations de calendrier (du 20-05 au 27-11, dimanche à vendredi). Hypothèse commune à 3, D1 et D5 : la table horaire contient des lignes le dimanche soir, ce que soutiennent les 166 jours annoncés et les 3 310 heures de D-019, sans lecture directe.

## Réponses

| # | Question | Avis | Preuve |
|---|---|---|---|
| 1 | Fuite | RÉSERVE | Code propre : découpe chronologique par date UTC (`rollover.py:103-110`), choix sur l'étude seule (`113-128`), seuil tiré du seul nombre d'instruments (`229-230`), « hors échantillon » coupé exactement à la fin des données de la fiche complète (`287-291`, `108`). Mais la période scellée de la fiche complète (environ 01-10 au 27-11, 50 jours) a déjà été ouverte par la fiche n° 1 pour 4 instruments sur environ 38 à 39 de ces jours : le critère « données jamais utilisées » n'est pas tenu par cette fiche. Origine de la fenêtre 20-23 UTC : `study2.py`, période non archivée (`RAPPORT_LOT0.md:15,29`), recouvrement possible non vérifiable. |
| 2 | Prix exécutables | CONFORME | Achat au premier Ask, vente au dernier Bid, et l'inverse à découvert (`72-77`) ; seule mesure finale (`139`). Le milieu ne sert qu'au choix (`80-82`, `121`). Aucune position ne traverse l'instant du rollover. Limite : latence nulle au premier tick de l'heure. |
| 3 | Heure du rollover | RÉSERVE | Tirée du fuseau, jour par jour (`46-50`). Correct sur 14-01 (20 à 23 UTC), 14-07 (19 à 22), ven. 23-10, lun. 26-10, ven. 27-11. Défaut : la fonction prend le minuit qui commence la date UTC, donc celui de la veille au soir ; le dimanche du changement d'heure est décalé d'une heure (25-10-2026 : code 21 UTC, réel 22 UTC ; idem 29-03). Un jour scellé touché. Dimanche : les heures d'ouverture hebdomadaire sont classées décalage 0 et +1 et mêlées aux vrais rollovers (environ 1 observation sur 5) ; vendredi n'a ni 0 ni +1. `ZONE` est une constante (`33`) alors que le serveur devient configurable. Non vérifié : si le rollover réel suit 17:00 New York, les 26 au 30-10 sont décalés d'une heure ; l'heure du pic de `median_spread_pips` sur ces jours le dirait. |
| 4 | Statistiques | RÉSERVE | `bonferroni_z` exact : z(76) = 3,4066, bilatéral, 2 x 76 x (1 - Phi) = 0,05 (`97-100`). Formule de Lo exacte pour des jours indépendants (`149-163`). Sharpe et intervalle : biais pessimiste d'environ 10 %, pas de biais optimiste (D5). Sélection : seuil plus indulgent qu'annoncé (D6). |
| 5 | Déclencheur | NON CONFORME | Tire encore sur données partielles (reproduit, D1). Deux fois : non dans un même worker (titre exact `282`, `285`, drapeau du jour `jobs.py:305-307`, tests v3, v4, o7) ; possible avec deux processus ou la commande manuelle, le titre n'étant pas unique en base. La commande manuelle rouvre les mêmes jours (D8). Voir aussi D2, D9. |
| 6 | Honnêteté de la fiche | RÉSERVE | `prior_exposure` écrit avant l'enregistrement (`214-222`, `231`) ; reproduit avec une fiche du premier plan « (6 mois) » : « fiche n° 1 (Rollover 20-23 UTC (6 mois), OUVERTE) a déjà ouvert la période ... pour ... ». Le rapport distingue `AUCUNE_HEURE_RETENUE` (`239-244`) et porte `conclusive` (`248`). `conclusive` est enregistré avec le résultat, `finding` et `verdict` ne le sont pas, et rien n'est affiché sur le chemin automatique : voir D3. `PISTE_OUVERTE` reste possible avec un intervalle contenant zéro (`247`). |
| 7 | Rejeu | RÉSERVE | Même fonction, `t_min` et `split_at` lus dans la fiche (`198-211`, `254-259`) ; identique sur les mêmes lignes. Limites : voir D7. |
| 8 | Déploiement | À RETENIR | Le déclencheur consomme seul, au premier tour du worker, un accès scellé non rejouable. |

## Défauts

- **D1 (bloquant). Déclenchement sur données partielles.** `277-281` compte des jours, où qu'ils soient. Reproduit : EURUSD 166 jours, GBPUSD 126 jours anciens ; la fiche part, GBPUSD absent de 40 des 50 jours scellés. Aucun contrôle de dernier jour commun ni d'heures par jour. Le seuil 126 compte les dimanches : environ 105 jours de bourse, 4,8 mois.
- **D2 (bloquant). Fiche orpheline.** Enregistrement, STUDY et FINAL sont trois transactions (`232-238`). Un arrêt entre deux, ou une erreur `sqlite3` (non interceptée, `jobs.py:322`), laisse une fiche « univers complet » sans FINAL : `282-283` la tient pour faite, le test n'a jamais lieu et sa borne sert au test suivant (reproduit : retour `None`, puis fiche « hors échantillon » 70 jours plus tard, avec exposition « aucune »). Pas d'unicité du titre en base.
- **D3 (bloquant). Rapport perdu.** `jobs.py:348` jette le retour, rien n'est journalisé. Le résultat enregistré contient `metrics`, `rule`, `uncertainty` (dont `conclusive`) ; ni `finding` ni `verdict`, et aucune commande ne les montre. `astra evidence` (`cli.py:689-697`) affiche seulement « net_sharpe = 0.0 <= 1.0 », y compris quand aucune position n'a été prise. Sans heure retenue, la fiche publie quand même Sharpe 0,0 et un intervalle de ± 4,4 à 4,9 sur des jours non négociés (`140-142`, `158`).
- **D4 (bloquant, car figé par le test). Règle de décision absente.** La fiche garde « Test unique pour trancher » (`176`) alors qu'elle est le deuxième regard et qu'un troisième est programmé. Rien ne dit quelle fiche décide ni quoi faire si elles divergent ; une piste close par la première est retestée 60 jours plus tard. La fiche ne dit pas que le résultat du 16-11 a été vu avant ce plan.
- **D5. Décompte des jours.** `140` compte dimanches et jours sans position, annualisés par racine de 252 (`142`) alors qu'environ 312 jours comptés font une année. Sharpe et erreur type tous deux multipliés par 0,90 (calcul : racine de 252/312 ; les zéros seuls ne biaisent pas le rapport Sharpe sur erreur type, simulation à l'appui), `net_pct_year` sous-estimé d'environ 19 %, `conclusive` inchangé. Un Sharpe réel de 1,0 à 1,11 serait clos à tort. À 50 jours l'erreur type vaut 2,25 : un `PISTE_OUVERTE` n'est concluant qu'au-delà de 4,4.
- **D6. Seuil appliqué à un t.** Quantile normal sur un t calculé avec `pstdev` (`124-126`) : erreur de famille d'environ 7,4 % à 95 observations, 22 % au plancher de 20, au lieu de 5 %.
- **D7. Rejeu fragile.** La découpe à 70 % est recalculée sur les lignes fournies : non identique dès que la table grandit (reproduit avec 10 jours de plus). Pas de contrôle de `data_sha256` ; décalages, part d'étude, plancher 20 et 252 viennent du module ; pas de commande de rejeu ; les lignes horaires peuvent être reconstruites.
- **D8. Commande manuelle.** `cli.py:665-675` : chaque appel crée une fiche et rouvre les mêmes jours, sans coupure du jour en cours ; `--label "univers complet"` préempte le test automatique. Contraire à l'esprit de l'accès unique ; seule trace : `prior_exposure`.
- **D9. Test « hors échantillon » sans données.** Le worker ne lit que le magasin MetaQuotes-Demo (`jobs.py:316`, `ticks.py:187-195`). Si la bascule D-020 déplace l'unique pont vers l'autre serveur (non vérifié), ce magasin ne reçoit plus rien : le seul test sur jours jamais vus ne partira pas, sans message.

## Commits

Ordre formel respecté : f37cbe2 (tests, 07:29:45), 67ba00d, 690a7b8 (code, 07:35:30), fb25a9c (tests), 289e74d (code). 67ba00d précède le code de 3 secondes : l'ordre ne prouve pas l'antériorité de l'écriture. Correction Bonferroni légitime (3,21 était la valeur unilatérale ; 3,41 est plus sévère). Correction du rejeu : assertion inchangée mais stimulus rétréci ; l'ancien stimulus (heure 23:00 non négociée) laisse le rejeu « identique » (reproduit), ce qui montre que le rejeu ne voit pas un changement de données hors heures négociées.

## Changements minimaux avant déploiement

1. Déclencheur : même dernier jour pour tous les instruments attendus et plancher d'heures par jour ; écriture atomique ou reprise d'une fiche sans FINAL ; intercepter `sqlite3.Error`.
2. Fiche : rôle de chaque test (complet = indicatif, période déjà ouverte ; décisif = hors échantillon) et règle en cas de désaccord ; retirer « Test unique » ; mentionner le résultat déjà vu.
3. Enregistrer `finding` et `verdict`, journaliser et afficher le rapport avec `conclusive` ; pas de Sharpe ni d'intervalle quand aucune heure n'est retenue.
4. Fixer avant le test : dimanches (exclus ou déclarés), minuit suivant pour le changement d'heure, annualisation cohérente avec le décompte, quantile de Student.
5. Ensuite : garde sur la commande manuelle ; source des jours du test hors échantillon après D-020.

À défaut, déployer avec l'appel `jobs.py:348` désactivé.

**DÉPLOIEMENT À RETENIR** : D1, D2, D3, D4 bloquants ; D5 et D6 à fixer avant l'accès scellé, car non corrigeables après.
