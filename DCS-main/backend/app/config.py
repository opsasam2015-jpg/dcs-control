from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    mongo_uri: str = "mongodb://localhost:27017/?replicaSet=rs0"
    mongo_db: str = "dcs"
    redis_url: str = "redis://localhost:6379/0"
    sabre_mock: bool = True
    sabre_base_url: str = "https://api.cert.platform.sabre.com"
    sabre_token: str = ""
    lock_ttl_seconds: int = 60
    auth_secret: str = "dev-only-change-me"   # AUTH_SECRET : à remplacer en production (valeur longue et aléatoire)
    token_ttl_hours: int = 12
    app_env: str = "development"              # APP_ENV=production : contrôles de sécurité au démarrage
    airline_config: str = ""                  # AIRLINE_CONFIG : chemin du fichier compagnie (défaut config/airline.json)

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()
