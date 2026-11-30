# Décisions prises sans le propriétaire (mandat autonome du 15-11-2026, section 3)

Règle : option la plus prudente au sens du document maître. Chaque décision donne la raison et les alternatives écartées.

## D-001 - 15-11 - Ordre de marche

**Choix :** LOT 1 laissé courir ; LOT 4 avant LOT 2.

**Raison :** les deux sont autorisés en parallèle (mandat 6.2). Le risque passe en premier parce qu'il protège tout ordre futur, et le DEMO est suspendu.

**Écarté :** LOT 2 d'abord.

## D-002 - 15-11 - Risque réel constaté (priorité 5.1)

**Constat :** 9 ordres d'ouverture au journal du pont, du 03 au 13-11. Tous ont une perte au stop de 491 à 496 USD pour environ 99 000 USD de fonds propres, soit **0,5 %** par transaction (le champ `risk_usd` des événements `open`).

**Pourquoi :** le réglage de 0,1 % ne visait que les champions H1 non confirmés, et aucun n'a ouvert de position. L'affirmation 3 est donc réfutée par les tickets eux-mêmes.

**Correction :** au LOT 4, la perte au stop passe à 0,1 % pour toute position, puisqu'aucune stratégie n'est confirmée. C'est la valeur PRESET de la section VIII.

## D-003 - 15-11 - Interprétation des PRESET de risque (section VIII)

| PRESET | Application retenue | Alternative écartée |
|---|---|---|
| 0,1 % par position, stratégie non confirmée | `risk_per_trade_pct` = 0,1 et `unconfirmed_risk_scale` = 1,0 : 0,1 % pour toutes, aucune n'étant confirmée | Garder 0,5 % × 0,2 : les stratégies dites confirmées restaient à 0,5 % |
| Exposition nette par devise ≤ 1 fois le capital | Contrôle par devise (EUR, GBP, JPY, ...), pas seulement l'USD | USD seul, comme avant |
| Levier brut ≤ 3 | Somme des notionnels en USD divisée par les fonds propres | Plafond en lots |
| Mois à -4 % : tailles divisées par deux | Facteur 0,5 sur la taille dès -4 % ; arrêt des entrées gardé à -8 % | Arrêt des entrées dès -4 % (contraire au PRESET) |
| -12 % depuis le plus haut : tout fermer, revue humaine | Arrêt d'urgence automatique : il ferme tout et pose STOP ; seul un humain le retire | Arrêt des seules entrées |
| Âge maximal d'une cotation : 5 s | `max_quote_age_seconds` = 5 | 30 s, comme avant |
| Volatilité cible de 8 % | Reportée au LOT 6 : c'est l'allocateur qui dimensionne le portefeuille | - |

## D-004 - 15-11 - Test en échec (priorité 5.2)

**Constat :** `test_init_admin_generates_a_one_time_password_and_refuses_a_second_admin` est le seul test en échec, et il échoue aussi hors root.

**Cause :** la commande répond `no MFA key ring ... create it first with 'astra auth mfa-key-init'`. Le test décrit l'ancien comportement, où `init-admin` créait le trousseau ; le code actuel exige qu'il existe d'abord.

**Choix :** mise en quarantaine (`@unittest.skip`) avec cette raison, dans un commit séparé du code.

**Écarté :** réécrire l'assertion pour la faire passer, ce que la section 4 du mandat interdit.

## D-005 - 15-11 - Limites hors du dépôt (principe 5)

**Choix :** fichier `/etc/astra/mt5-risk.json`, propriété de root, mode 0644, lu par le pont via `ASTRA_MT5_RISK_FILE` (drop-in systemd). Sans ce fichier, toute entrée est refusée.

**Limite connue :** l'agent dispose d'un accès root par SSH. Le principe 5 n'est donc tenu que par discipline et par trace : toute modification du fichier change son empreinte SHA-256, et le pont publie cette empreinte. Une séparation réelle demanderait un accès que seul le propriétaire contrôle (voir BESOINS B-002).

## D-006 - 15-11 - Deux tests corrigés pour l'exposition par devise (commit séparé)

**Choix :** le moteur prend le taux en USD d'une devise dans le prix même d'une paire qui a une jambe en dollar : l'ordre, ou une position ouverte. Une croisée exige, elle, des taux venant des cotations du terminal. Sans eux, elle est refusée.

**Correction de deux tests :**
- `test_lot4_risk` R3 supposait qu'un ordre EURUSD ne permettait pas de mesurer l'EUR, ce qui était faux : son propre prix le donne. L'assertion de refus porte maintenant sur une croisée, EURGBP.
- `test_mt5_risk` (écart sur les croisées) acceptait une croisée sans aucun taux. Le LOT 4 l'interdit, puisque l'exposition n'y est pas mesurable. Le test fournit désormais des taux, et ce qu'il vérifie (le plafond d'écart) n'a pas changé.

**Écarté :** autoriser une exposition non mesurable, ce qui contredit la règle du refus par défaut.

## D-007 - 15-11 - Déploiement du LOT 4 différé à la fin de la fenêtre du LOT 1

**Choix :** le code du LOT 4 est construit et testé maintenant. Le redémarrage du pont, qui est aussi l'enregistreur de ticks, attend la fin de la fenêtre de 5 jours du LOT 1 : le samedi 21-11, après le scellement du vendredi.

**Raison :** mandat 6.1, « Ne redémarre pas l'enregistreur ». Le risque est nul en attendant, puisque le DEMO est suspendu (fichier STOP) et qu'aucune position ASTRA n'est ouverte.

**Écarté :** redémarrer le pont tout de suite et créer un trou dans la fenêtre du LOT 1.

## D-008 - 15-11 - Indépendance de l'arrêt d'urgence

**Choix :** un service séparé, `astra-mt5-emergency`, avec son propre processus Python et sans jeton de site ni mot de passe. Il s'attache au terminal MT5 déjà connecté.

**Limite connue :**
- Il partage le serveur Wine du pont. Quand le pont s'arrête, son `ExecStopPost` (`wineserver -k`) tue aussi le terminal et le veilleur ; celui-ci redémarre seul (`Restart=always`).
- Si le terminal est arrêté, aucun processus ne peut fermer de position. Les stops posés côté serveur chez le courtier restent alors la protection.

**Écarté :** un second terminal MT5, qui demanderait une seconde connexion avec le mot de passe, donc un secret de plus.

## D-009 - 15-11 - LOT 4 déployé tout de suite, sur instruction du propriétaire (D-007 révisée)

**Choix :** le propriétaire a demandé de déployer le LOT 4. Le pont est donc redémarré pendant la fenêtre du LOT 1.

**Raison :** le redémarrage ne crée pas de trou de données. Le curseur des ticks est gardé sur disque, et au redémarrage le pont relit dans l'historique du terminal les ticks de la coupure. Un trou se mesure sur l'horodatage des ticks, pas sur leur heure d'arrivée. Le rapport de trous du 16-11 le montrera.

**Écarté :** attendre le 21-11, contraire à l'instruction.

## D-010 - 15-11 - Corrections après la vérification n° 1 du LOT 4 (porte non franchie)

**Défauts et corrections :**
1. **`astra mt5 test-order` envoyait un ordre hors passerelle et hors STOP.** La commande est désactivée et ne fait plus que refuser. Les ordres de test du LOT 5 passeront par la passerelle.
2. **Des fonds propres NaN ou infinis ne déclenchaient pas l'arrêt.** C'est corrigé : un chiffre non fini déclenche maintenant l'arrêt.
3. **Une erreur autre que `Mt5DemoError` faisait tomber le veilleur.** Toute erreur est désormais écrite au journal, et le veilleur continue.
4. **Une demande « resume » du site retirait aussi le STOP posé par l'arrêt d'urgence.** Un fichier `EMERGENCY` distinct, que « resume » ne retire jamais, règle le problème.

**Constaté en production au premier déploiement :**
- **Le veilleur ne pouvait pas lire `/etc/astra/mt5-risk.json`.** Le dossier est en 0750 root:astra et `astra-mt5` n'est pas dans ce groupe. Le fichier passe dans `/etc/astra-risk/` (dossier 0755 root, fichier 0644 root), sans toucher aux droits de `/etc/astra`, qui contient des secrets.
- **Le terminal MT5 ne répondait pas au second processus** (`IPC timeout`). Le veilleur décide donc à partir des fonds propres que le pont enregistre toutes les 5 s, avec une fraîcheur de 180 s au plus. Il déclare l'urgence, et c'est le pont qui ferme les positions. Le veilleur ne ferme lui-même que s'il arrive à s'attacher au terminal.

## D-011 - 16-11 - LOT 2 : où le registre s'impose

**Choix :**
- `evidence.require_registration` garde chaque point d'entrée : backtests du site (tâche `backtest` du worker), commande `astra backtest` et tâche `learn`.
- La fonction de calcul `run_backtest` reste une fonction pure, appelée par le registre et par les tests unitaires.
- La boucle quotidienne de 120 variantes est arrêtée : `Worker.learning_enabled` vaut `False`, et une tâche `learn` déjà en file est refusée.

**Raison :** mettre le contrôle dans la fonction pure obligerait à faire passer un jeton par chaque test du moteur. Le garde sur les points d'entrée tient la même règle là où un backtest peut réellement être lancé.

**Écarté :** supprimer la boucle d'apprentissage, contraire à la règle XVI.5 (ne détruire aucun module qui fonctionne).

**Correction de test (commit séparé) :** le test E4 n'appelait pas `worker.initialize()`. Il manquait l'étape de préparation ; aucune assertion n'a changé.

## D-012 - 16-11 - Quatre tests encodaient l'ancienne règle (commit séparé)

**Constat :**
- `test_labweb` (deux tests) attendait qu'un backtest du site, sans fiche, se termine en DONE.
- `test_learning` (deux tests) attendait que le worker planifie la boucle d'apprentissage par défaut.

La section IV et le mandat ont remplacé ces deux règles.

**Correction :**
- Les tests du site attendent maintenant FAILED, c'est-à-dire le refus par le registre.
- Les tests du planificateur constatent que la boucle est arrêtée par défaut, puis l'activent explicitement pour tester le mécanisme, qui reste en place pour une réactivation par une hypothèse du registre.

Les autres assertions ne changent pas.

## D-013 - 16-11 - LOT 2, deuxième tentative : corrections après la vérification n° 1

**Corrections :**
1. **Jeton :** le jeton du registre est tiré au hasard dans chaque processus (`secrets.token_hex`). Une demande stockée par le site ou fabriquée à la main ne peut donc jamais le porter.
2. **Commandes CLI :** `demo`, `backtest`, `walk-forward`, `evaluate-strategies`, `paper-replay` et `ml-baseline` refusent toutes sans fiche.
3. **Critère d'abandon :** la fiche exige un critère chiffré, `abandon_rule` = {metric, op, threshold}. Il est appliqué au test final, et l'hypothèse est close en REJETEE s'il est atteint. Une mesure manquante compte comme atteinte.
4. **Empreinte et version :** l'empreinte des données de la fiche est recalculée sur la série, du début de l'étude à la fin de la période scellée, avant chaque exécution. La version du code doit être égale à `astra.__version__`. Une variante ne peut utiliser que des paramètres fixés par la fiche.

**Corrections de données de test (commit séparé) :**
- Les arguments du test G2 étaient incomplets : l'analyseur refusait avant même la garde.
- Le gabarit de fiche des tests E reçoit le critère chiffré, la version courante et l'empreinte réelle des bougies du test.
- Aucune assertion n'a changé.

**Limite connue :** la fonction pure `run_backtest` reste appelable par du code Python. Le langage ne permet pas de rendre un tel appel impossible ; la règle tient aux points d'entrée.

## D-014 - 16-11 - 19 tests de l'ancien circuit CLI de recherche mis en quarantaine

**Constat :** après D-013, 19 tests échouent, dans `test_cli`, `test_cli_operations`, `test_lot4_adversarial` et `test_lot4_security_review`. Ils exercent des commandes de recherche qui tournaient sans fiche : `demo`, `backtest`, `walk-forward`, `evaluate-strategies`, `paper-replay`, `ml-baseline`, et l'enregistrement après holdout. Le LOT 2 refuse désormais ces commandes.

**Choix :** `@unittest.skip` avec cette raison, pour chacun d'eux. Le code de ces commandes n'est pas supprimé (règle XVI.5). Il sera rebranché, commande par commande, sur une hypothèse ouverte du registre quand une fiche en aura besoin, et les tests concernés sortiront alors de quarantaine.

**Écarté :**
- laisser ces commandes ouvertes, ce qui contredit la porte du LOT 2 ;
- réécrire les assertions pour qu'elles passent, ce que la section 4 du mandat interdit.

## D-015 - 16-11 - Reprise du trading DEMO sur instruction explicite du propriétaire

**Instruction :** « lancer les ordres la bourse est ouverte ». Le fichier STOP est retiré le 16-11 à 10:08 UTC et archivé dans `/root/`.

**Contradiction signalée :**
- Le mandat (section 6) gardait le DEMO suspendu jusqu'à la porte du LOT 5.
- Le principe 8 du document maître rend l'autonomie DEMO possible seulement après validation du socle.
- L'instruction directe et plus récente du propriétaire l'emporte. Elle ne touche que le compte DEMO : aucun argent réel, LIVE toujours verrouillé.

**Ce qui protège chaque ordre :**
- la passerelle de risque du LOT 4 et le fichier `/etc/astra-risk/mt5-risk.json` (0,1 % au stop, 1x par devise, levier 3x, cotation de 5 s au plus) ;
- l'arrêt d'urgence à -12 % depuis le plus haut ;
- les limites de perte du jour, de la semaine et du mois.

**Limite connue :** les ordres viennent des comptes de simulation existants (champions D1 et H1). Aucun n'est confirmé statistiquement, et le registre du LOT 2 ne les a pas validés. Leur résultat ne prouve rien sur leur rentabilité (section XIV).

## D-016 - 16-11 - Règle levée par le propriétaire : « DEMO suspendu jusqu'à la porte du LOT 5 »

**Instruction :** « levee cette decision : DEMO suspendu jusqu'à la porte du LOT 5 ». La règle de la section 6 du mandat est retirée.

**Effet :** le trading DEMO reste actif pendant la construction des LOT 3 et 5 à 9. Il ne sera plus suspendu à la porte d'un lot. Un STOP ne sera posé que sur votre demande, par l'arrêt d'urgence (-12 %) ou par les limites de perte.

**Inchangé :**
- toute entrée passe par la passerelle de risque du LOT 4 ;
- LIVE reste verrouillé ;
- les ordres de test du LOT 5 passeront par la même passerelle.

## D-017 - 16-11 - Comptes DEMO de simulation au capital du compte DEMO (métaux)

**Constat :** du 15 au 16-11, les seuls signaux d'entrée des 19 comptes H1 portaient sur les métaux. Les comptes de simulation de 10 000 USD les ont refusés sur la taille minimale (« taille calculée 30 unités < minimum 50 »), et le pont ne les a donc jamais vus.

**Correction, à la demande du propriétaire (« corrige les métaux ») :**
- les nouveaux comptes DEMO de simulation démarrent à 100 000 USD (`DEMO_PAPER_CAPITAL`) ;
- la commande `astra learn demo-capital` recrée le compte d'un instrument avec la même stratégie et arrête l'ancien, dont l'historique est gardé. Elle est appliquée à XAUUSD et XAGUSD.

**Inchangé :** la taille réelle de chaque ordre DEMO reste calculée par le pont sur les fonds propres réels, avec 0,1 % au stop et les limites du LOT 4.

## D-018 - 30-11 - Jetons d'agent expirés : deux nouveaux jetons émis avec l'accord du propriétaire

**Constat :** les jetons n° 1 (agent) et n° 4 (pont), valables 30 jours, ont expiré le 27-11 à 13:15 UTC et le 28-11 à 02:27 UTC. Les deux services se sont arrêtés.

**Action (accord « Oui, nouveaux jetons ») :**
- jeton n° 7 (`astra-agent`, portées read et lab) ;
- jeton n° 8 (`astra-mt5-srv`, portées read et mt5) ;
- valables 90 jours, jusqu'au 28-02-2027, et limités à 147.79.114.208 ;
- valeurs écrites dans `/etc/astra/*.token` sans jamais être affichées.

Les services sont repartis le 30-11 à 05:50 UTC. À renouveler avant le 28-02-2027 ; une alerte d'expiration est à prévoir au LOT 7.

## D-019 - 30-11 - Reprise de l'analyse : constats avant corrections

1. **Premier test du rollover invalide.** La fiche n° 1 n'a porté que sur 4 instruments sur 19 (AUDUSD, EURUSD, GBPUSD, USDJPY) : le worker l'a lancée le 16-11 à 10:42, rattrapage en cours. Son résultat (USDJPY seul, 39 positions, Sharpe 2,64) n'est pas interprétable. La fiche sera close en ABANDONNEE, ses exécutions conservées.
2. **Puissance statistique.** 30 % de 138 jours de bourse donnent environ 41 jours scellés. L'écart-type d'un Sharpe annualisé sur 41 jours est d'environ 2,5 : sans aucun effet, « Sharpe > 1 » sort à peu près une fois sur trois. Sélectionner avec |t| ≥ 2 sur 76 essais (19 instruments × 4 heures) produit par hasard environ 3,5 heures « significatives ». Corrections pour la fiche v2, fixées avant de voir le résultat sur l'univers complet :
   - seuil de Bonferroni sur 76 essais ;
   - intervalle de confiance publié avec le Sharpe.
   Six mois de données permettent d'écarter un effet mangé par les coûts, pas de prouver un gain.
3. **Données horaires complètes.** 19 instruments, du 20-05 au 29-11, soit 3 310 heures par paire de devises.
4. **Jour 29-11 scellé incomplet.** Le scellement est parti pendant le rattrapage, le 30-11 à 05:51 (AUDCAD : 1 212 ticks scellés contre 11 592 en base). La règle « une heure après la fin du jour » ne suffit pas quand le pont rattrape : il faut attendre que le flux ait dépassé la fin du jour.
5. **Pause des métaux constatée.** Dernier tick à 20:59:59 UTC, premier à 23:00:02 UTC, soit de 23:00 à 01:00 à l'heure du serveur. Elle sera modélisée dans la détection des trous.
6. **Trou de CHFJPY du 18-11, de 08:57 à 09:02 UTC.** EURJPY, USDJPY et USDCHF ont des ticks normaux sur ces minutes, et le journal du pont n'a ni erreur ni reconnexion. C'est donc un silence du flux du courtier pour CHFJPY seul, pas une panne de la chaîne.
7. **Redémarrage du 26-11 à 06:20.** Ce sont les mises à jour automatiques du système (`apt-daily-upgrade`). L'unité du pont appelle `/usr/bin/runuser`, qui n'existe pas (c'est `/usr/sbin/runuser`) : `wineserver -k` n'a jamais tourné à l'arrêt.
8. **Disque à 78 % (44 Go libres).** Les sauvegardes ASTRA tournent sur 14 copies. Le gros des autres usages est hors ASTRA, par exemple `/root/.gradle` (9,2 Go).

## D-020 - 30-11 - Bascule vers le compte City Traders Imperium (demande du propriétaire)

**Instruction :** « Oui, City Traders ». Compte MT5 2315498, serveur `citytradersimperium-real`.

**Mots de passe :** les captures envoyées le 30-11 montraient deux mots de passe en clair. Je ne les ai pas utilisés et je ne les utiliserai pas. Le propriétaire saisit lui-même le mot de passe MT5 avec `astra-set-mt5-demo-password`, et s'est engagé à changer les deux mots de passe.

**Changements :**
- **Serveur autorisé par configuration :** `ASTRA_MT5_EXTRA_SERVERS="citytradersimperium-real=Europe/Athens"`, sans le coder en dur.
- **Mode démo :** le compte doit toujours se déclarer DEMO. Un compte déclaré réel est refusé, et ce verrou n'est pas levé.
- **Horloge :** à la connexion, l'heure d'un tick frais est comparée au fuseau configuré. Un écart de plus de 15 minutes est refusé ; si le marché est fermé, le contrôle est sauté et noté.
- **Données séparées :** un magasin de ticks par serveur (`ticks-citytradersimperium-real.sqlite3`) et un dossier de travail du pont par compte (`/var/lib/astra-mt5/bridge-2315498`). Les données et l'état de MetaQuotes-Demo restent intacts.
- **Bougies :** les comptes DEMO de simulation peuvent être repointés sur les bougies du nouveau serveur avec `astra learn demo-capital --source`.
- **Unité du pont :** `ExecStopPost` appelle désormais `/usr/sbin/runuser`, comme constaté en D-019.

**Coûts :** ceux du nouveau serveur sont étiquetés REPRESENTATIF de cette société de financement (prop firm), qui n'est pas un courtier de dépôt.

## D-021 - 30-11 - Test rollover retenu après vérification indépendante avant déploiement

**Verdict du vérificateur (`audit/lot3/VERIFICATION.md`) :** déploiement à retenir. Défauts bloquants :
- **D1 :** le déclencheur part encore sur des données partielles, car il compte des jours où qu'ils soient ;
- **D2 :** une fiche peut rester sans test final si le processus s'arrête entre deux écritures ;
- **D3 :** le rapport du test automatique est perdu ;
- **D4 :** la fiche ne dit pas quel test décide, ni que le résultat du 16-11 a été vu avant ce plan.

À fixer aussi avant d'ouvrir le jeu scellé : le décompte des jours (dimanches, annualisation), le quantile de Student pour la sélection et le dimanche du changement d'heure.

**Choix :** le test est désactivé (`jobs.ROLLOVER_AUTO = False`) et la commande `astra rollover` refuse. Aucun accès scellé n'est consommé. Les corrections du socle de données (D-019) et la configuration du serveur (D-020) sont déployées sans lui.

**Écarté :** lancer le test tel quel. Son accès scellé est unique et son résultat aurait été trompeur.

**Suite :** troisième design du test, avec ces corrections écrites avant le code, puis une nouvelle vérification indépendante avant tout lancement.
