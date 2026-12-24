"""Contrôles au démarrage : en production, on refuse de démarrer plutôt que de tourner mal configuré."""
from app.core import airline_config

DEFAULT_SECRET = "dev-only-change-me"
MIN_SECRET_LEN = 32


def problems(settings) -> tuple[list[str], list[str]]:
    """(erreurs bloquantes, avertissements)."""
    errors, warnings = [], []
    try:
        airline_config.get()
    except airline_config.ConfigError as e:
        errors.append(str(e))
    prod = settings.app_env.lower() == "production"
    weak = settings.auth_secret == DEFAULT_SECRET or len(settings.auth_secret) < MIN_SECRET_LEN
    if weak:
        msg = (f"AUTH_SECRET absent ou trop court (minimum {MIN_SECRET_LEN} caractères). "
               f"Générez-en un : python -m app.admin gen-secret")
        (errors if prod else warnings).append(msg)
    if prod and settings.sabre_mock:
        warnings.append("SABRE_MOCK=true en production : les acceptations ne sont pas transmises à l'hôte.")
    return errors, warnings
