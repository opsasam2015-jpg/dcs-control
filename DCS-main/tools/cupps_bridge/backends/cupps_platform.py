"""Backend de PRODUCTION : plateforme CUPPS de l'aéroport (IATA RP 1797) — À COMPLÉTER.

Prérequis : spécifications CUPPS (version de la plateforme visée), environnement de test du fournisseur
(SITA, Amadeus, Collins…), certification de l'application. Étapes à implémenter, dans l'ordre :

1. Connexion à la plateforme (adresse fournie par la plateforme au poste) et échange XML.
2. Authentification de l'application (AuthenticateRequest) puis choix du niveau d'interface
   (InterfaceLevelsAvailableRequest / InterfaceLevelRequest).
3. Pour chaque périphérique utile — lecteur de documents (passeport), lecteur de codes-barres (porte),
   imprimante de cartes (ATB), imprimante d'étiquettes (BTP) : DeviceAcquireRequest puis DeviceLockRequest.
4. Lectures : sur événement de document présent, ReaderReadRequest ; convertir la réponse
   (données de passeport) en {last_name, first_name, passport_number, nationality, expiry} -> emit("MRZ", …).
   Code-barres lu à la porte -> emit("BCBP", chaîne).
5. Impressions : PrintRequest avec le flux ITPS (PECTAB de la compagnie + données). Le flux ZPL produit
   aujourd'hui par le DCS devra être remplacé par l'ITPS côté serveur (iata_parser.generate_pectab / generate_btp).
   Traduire les erreurs (plus de papier, bourrage…) en (False, "PAPER OUT") pour l'agent.
6. Événements de la plateforme : perte de verrou, périphérique indisponible -> réacquérir ; ByeRequest à l'arrêt.

Tant qu'elles ne sont pas implémentées, ce backend refuse de démarrer (pas de faux succès en production).
"""
from bridge import DeviceBackend


class Backend(DeviceBackend):
    async def start(self, emit) -> None:
        raise NotImplementedError(
            "Backend CUPPS non implémenté : voir les étapes en tête de backends/cupps_platform.py "
            "(nécessite les spécifications CUPPS et l'environnement de test du fournisseur de la plateforme).")

    async def print(self, kind: str, payload: str):
        return False, "CUPPS NOT IMPLEMENTED"
