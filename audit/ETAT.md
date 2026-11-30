# ÉTAT - mis à jour le 30-11-2026 vers 08:30 UTC

## Lots

| Lot | État | Preuve | Prochaine action |
|---|---|---|---|
| 0 | FERMÉ | `audit/RAPPORT_LOT0.md` | - |
| 1 | Corrections codées et testées, non déployées (289e74d) : scellement après passage du flux, complément d'un jour scellé trop tôt, pause des métaux, lecture des fichiers scellés après purge | `tests/test_ticks_fixes.py`, D-019 | Après déploiement : `astra ticks complement` sur les 17, 18, 25 et 29-11 ; preuves sur 5 jours (23 au 27-11) dans `audit/lot1/preuves/` ; vérification par un agent distinct |
| 2 | FERMÉ (16ad0e3) | `audit/lot2/VERIFICATION_3.md` | 19 tests en quarantaine (D-014) à reprendre |
| 3 | Premier test INVALIDE (fiche n° 1 close en ABANDONNEE le 30-11). Second design codé et testé, non déployé | `tests/test_rollover_v2.py`, D-019 | Vérification indépendante en cours (`audit/lot3/VERIFICATION.md`). Au déploiement, le worker lance seul la fiche « univers complet » ; relever son résultat dans le registre |
| 4 | FERMÉ, avec une réserve | `audit/lot4/VERIFICATION_2.md` | Fermer une vraie position par l'arrêt d'urgence, au LOT 5 |
| 5 à 9 | Non commencés | - | Selon l'ordre de marche du mandat |

## Production

- **Release :** 6bb0717 (serveur MT5 configurable). La release 289e74d est prête sur le serveur mais pas déployée ; sa suite passe (1 453 tests, 20 en quarantaine).
- **Compte :** MetaQuotes-Demo (114765880). Le trading DEMO est actif depuis le 16-11 (D-015, D-016).
- **Bascule City Traders Imperium (D-020) :** préparée, pas active. Le terminal MT5 du serveur ne connaît pas `citytradersimperium-real` (aucune entrée dans `servers.dat`, aucune tentative de connexion). Les drop-ins `zz-cti.conf.disabled` et le mot de passe saisi par le propriétaire (`/etc/astra/mt5-demo.cred.cti`) sont gardés. Voir BESOINS B-003.
- **Jetons d'agent :** n° 7 et n° 8, valables jusqu'au 28-02-2027 (D-018).
- **Résultat DEMO au 27-11 :** -2 131,68 USD depuis le 28-10 ; +308,83 USD depuis le 16-11. Fonds propres : 97 868,32 USD.
- **Limites :** `/etc/astra-risk/mt5-risk.json` (0,1 % au stop). Le veilleur d'urgence est actif.

## Blocages

Voir `BESOINS.md` : B-001 (compte démo chez un vrai courtier), B-002 (séparation des limites), B-003 (installateur MT5 de City Traders Imperium).
