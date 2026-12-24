"""Configuration propre à la compagnie (backend/config/airline.json), validée au démarrage.

Vérifier un fichier sans démarrer le serveur :
    python -m app.core.airline_config config/airline.json
"""
import json
import re
import sys
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

from pydantic import BaseModel, Field, ValidationError, field_validator, model_validator

DEFAULT_PATH = Path(__file__).resolve().parents[2] / "config" / "airline.json"


class Airline(BaseModel):
    code: str = Field(pattern=r"^[A-Z0-9]{2}$", description="code IATA à 2 caractères")
    numeric: str = Field(pattern=r"^\d{3}$", description="code numérique IATA (plaque bagage)")
    name: str = ""


class Allowance(BaseModel):
    pieces: int = Field(ge=0, le=10)
    max_kg: float = Field(gt=0, le=50)


class Fees(BaseModel):
    extra_piece: float = Field(ge=0)
    overweight: float = Field(ge=0)


class Baggage(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    max_bag_kg: float = Field(gt=0, le=50)
    allowance: Dict[str, Allowance]
    fees: Fees

    @model_validator(mode="after")
    def _allowance_under_max(self):
        for cabin, a in self.allowance.items():
            if a.max_kg > self.max_bag_kg:
                raise ValueError(f"franchise cabine {cabin} ({a.max_kg} kg) > max_bag_kg ({self.max_bag_kg} kg)")
        return self


class Messages(BaseModel):
    originator: str = ""           # adresse Type B de l'émetteur, ex. DFWKOAA ; vide = pas d'en-tête
    recipients: Dict[str, List[str]] = Field(default_factory=dict)
    priority: str = Field(default="QU", pattern=r"^(QU|QD|QK|QS)$")

    @field_validator("originator")
    @classmethod
    def _addr(cls, v: str) -> str:
        if v and not re.fullmatch(r"[A-Z0-9]{7}", v):
            raise ValueError("adresse Type B : 7 caractères (ville 3 + service 2 + compagnie 2), ex. DFWKOAA")
        return v

    @field_validator("recipients")
    @classmethod
    def _addrs(cls, v: Dict[str, List[str]]) -> Dict[str, List[str]]:
        for mtype, addrs in v.items():
            bad = [a for a in addrs if not re.fullmatch(r"[A-Z0-9]{7}", a)]
            if bad:
                raise ValueError(f"destinataires {mtype} invalides : {bad} (7 caractères)")
        return v


class Section(BaseModel):
    cabin: str = Field(pattern=r"^[A-Z]$")
    rows: List[int] = Field(min_length=2, max_length=2, description="[premier, dernier] inclus")
    skip_rows: List[int] = Field(default_factory=list, description="rangs absents (souvent 13)")
    letters: str = Field(pattern=r"^[A-K]{1,10}$")
    aisle_after: str = Field(pattern=r"^[A-K]$")
    exit_rows: List[int] = Field(default_factory=list)
    blocked: List[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _coherent(self):
        first, last = self.rows
        if not 1 <= first <= last <= 99:
            raise ValueError(f"rangs {self.rows} : [premier, dernier] entre 1 et 99")
        if len(set(self.letters)) != len(self.letters) or list(self.letters) != sorted(self.letters):
            raise ValueError(f"lettres '{self.letters}' : sans doublon et dans l'ordre (gauche → droite)")
        if self.aisle_after not in self.letters[:-1]:
            raise ValueError(f"aisle_after '{self.aisle_after}' doit être une lettre de '{self.letters}' (pas la dernière)")
        for r in self.exit_rows + self.skip_rows:
            if not first <= r <= last:
                raise ValueError(f"rang {r} hors de la section {self.rows}")
        if set(self.exit_rows) & set(self.skip_rows):
            raise ValueError("un rang d'issue ne peut pas être un rang absent")
        for s in self.blocked:
            m = re.fullmatch(r"(\d{1,2})([A-K])", s)
            if not m or not first <= int(m.group(1)) <= last or m.group(2) not in self.letters \
                    or int(m.group(1)) in self.skip_rows:
                raise ValueError(f"siège bloqué {s} absent de la section")
        return self

    def row_numbers(self) -> List[int]:
        return [r for r in range(self.rows[0], self.rows[1] + 1) if r not in self.skip_rows]


class Aircraft(BaseModel):
    label: str
    sections: List[Section] = Field(min_length=1)

    @model_validator(mode="after")
    def _no_overlap(self):
        seen: set[int] = set()
        for s in self.sections:
            overlap = seen & set(s.row_numbers())
            if overlap:
                raise ValueError(f"rangs présents dans deux sections : {sorted(overlap)}")
            seen |= set(s.row_numbers())
        return self


class AirlineConfig(BaseModel):
    airline: Airline
    baggage: Baggage
    booking_classes: Dict[str, str] = Field(default_factory=dict,
                                            description="classe de réservation (PNL/ADL) -> cabine")
    exit_row_ineligible_ssr: List[str] = Field(default_factory=list)
    messages: Messages = Field(default_factory=Messages)
    aircraft: Dict[str, Aircraft] = Field(min_length=1)

    @field_validator("aircraft")
    @classmethod
    def _codes(cls, v: Dict[str, Aircraft]) -> Dict[str, Aircraft]:
        bad = [k for k in v if not re.fullmatch(r"[A-Z0-9]{3,4}", k)]
        if bad:
            raise ValueError(f"codes d'appareil invalides : {bad} (code IATA/OACI, ex. B738)")
        return v

    @model_validator(mode="after")
    def _cabins_have_allowance(self):
        cabins = {s.cabin for a in self.aircraft.values() for s in a.sections}
        missing = cabins - set(self.baggage.allowance)
        if missing:
            raise ValueError(f"franchise bagage manquante pour la/les cabine(s) {sorted(missing)}")
        bad = {k: v for k, v in self.booking_classes.items() if len(k) != 1 or v not in cabins}
        if bad:
            raise ValueError(f"booking_classes : classe sur 1 lettre et cabine existante attendues ({bad})")
        return self


class ConfigError(Exception):
    pass


def load(path: str | Path | None = None) -> AirlineConfig:
    p = Path(path) if path else DEFAULT_PATH
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"Fichier de configuration compagnie introuvable : {p}")
    except json.JSONDecodeError as e:
        raise ConfigError(f"{p} : JSON invalide ligne {e.lineno}, colonne {e.colno} : {e.msg}")
    raw = _strip_comments(raw)
    try:
        return AirlineConfig.model_validate(raw)
    except ValidationError as e:
        lines = [f"  - {'.'.join(str(x) for x in err['loc'])} : {err['msg']}" for err in e.errors()]
        raise ConfigError(f"{p} : configuration invalide\n" + "\n".join(lines))


def _strip_comments(v):
    """Les clés commençant par « _ » sont des commentaires."""
    if isinstance(v, dict):
        return {k: _strip_comments(x) for k, x in v.items() if not k.startswith("_")}
    if isinstance(v, list):
        return [_strip_comments(x) for x in v]
    return v


@lru_cache
def get() -> AirlineConfig:
    from app.config import settings
    return load(settings.airline_config or None)


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else None
    try:
        cfg = load(target)
    except ConfigError as e:
        print(e)
        sys.exit(1)
    print(f"OK : {cfg.airline.code} · {len(cfg.aircraft)} appareil(s) : "
          + ", ".join(f"{k} ({sum(len(s.row_numbers()) * len(s.letters) - len(s.blocked) for s in a.sections)} sièges)"
                      for k, a in cfg.aircraft.items()))
