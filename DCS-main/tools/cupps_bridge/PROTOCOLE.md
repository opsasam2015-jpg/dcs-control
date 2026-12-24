# Protocole du pont CUPPS (interface ⇄ démon du poste)

L'interface d'acceptation parle à un **démon local** par WebSocket, sur `ws://localhost:9001/cupps`. L'adresse se change avec `VITE_CUPPS_URL` à la construction du frontend. Le démon traduit ces messages vers le matériel réel, via la plateforme CUPPS de l'aéroport, ou les simule (`tools/cupps_sim`).

Chaque message est un objet JSON `{"type": …, …}`. Un message inconnu est ignoré, et la connexion reste ouverte.

## Démon → interface

| type | données | quand |
|---|---|---|
| `MRZ` | `data`: `{last_name, first_name, passport_number, nationality (3 lettres), expiry (AAAA-MM-JJ)}` | un passeport est lu au guichet |
| `BCBP` | `data`: chaîne BCBP IATA Rés. 792, format M, ≥ 58 caractères, commence par `M1` | une carte est lue à la porte |
| `PRINT_ACK` | `data`: `{kind: "ATB"\|"BTP", ok: true, file?}` ou `{kind, ok: false, error}` | réponse à **chaque** impression, en moins de 5 s |

`error` est un texte court lisible par l'agent, par exemple `PAPER OUT`, `PAPER JAM` ou `DEVICE NOT AVAILABLE`.

## Interface → démon

| type | données |
|---|---|
| `PRINT_ATB` | `payload`: flux de la carte d'embarquement (actuellement ZPL ; ITPS/PECTAB en production) |
| `PRINT_BTP` | `payload`: flux de l'étiquette bagage |

## Règles
- Le démon accepte plusieurs connexions (plusieurs onglets) et diffuse `MRZ` et `BCBP` à toutes.
- `PRINT_ACK` est envoyé **à la connexion qui a demandé l'impression**.
- Quand l'impression est impossible, le démon répond `ok: false`. Il ne doit pas se taire : l'interface affiche l'erreur à l'agent.

## Vérifier un démon
```bash
python tools/cupps_bridge/contract_test.py ws://localhost:9001/cupps                    # tout démon
python tools/cupps_bridge/contract_test.py ws://localhost:9001/cupps --sim http://localhost:9001   # + lectures simulées
```

## Brancher la vraie plateforme
`bridge.py` implémente ce protocole et délègue le matériel à un *backend* (`backends/`). Pour la production, il faut compléter `backends/cupps_platform.py`, qui décrit les étapes CUPPS (IATA RP 1797), puis lancer :
```bash
python tools/cupps_bridge/bridge.py --backend cupps_platform
```
