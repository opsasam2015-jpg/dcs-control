from typing import Dict, List, Literal, Optional
from pydantic import BaseModel, Field


class Bag(BaseModel):
    tag_number: str
    weight_kg: float
    status: Literal["TAGGED", "LOADED", "OFFLOADED"] = "TAGGED"
    excess_paid: float = 0


class Passenger(BaseModel):
    pax_id: str
    pnr: str
    last_name: str
    first_name: str
    eticket: str
    cabin: str = "Y"
    seat: Optional[str] = None
    acceptance_status: Literal["BOOKED", "CKIN", "BOARDED", "CANCELLED", "OFFLOADED"] = "BOOKED"
    boarded_at: Optional[str] = None
    ssr: List[str] = Field(default_factory=list)        # services spéciaux (WCHR, CHLD…)
    onward: Optional[dict] = None                        # correspondance (pour le PTM)
    seq_number: Optional[str] = None
    apis_verified: bool = False
    nationality: Optional[str] = None
    passport_number: Optional[str] = None
    passport_expiry: Optional[str] = None
    bags: List[Bag] = Field(default_factory=list)


class Seat(BaseModel):
    zone: str = "0B"
    cabin: str = "Y"
    status: Literal["AVAILABLE", "LOCKED", "OCCUPIED", "BLOCKED"] = "AVAILABLE"
    pax_id: Optional[str] = None
    exit_row: bool = False
    kind: Literal["window", "aisle", "middle"] = "middle"
    aisle_after: str = "C"


class FlightDoc(BaseModel):
    id: str = Field(alias="_id")
    flight_number: str
    departure_date: str
    origin: str
    destination: str
    aircraft_type: str = "B738"
    status: Literal["OPEN", "CLOSED", "DEPARTED"] = "OPEN"
    seat_map: Dict[str, Seat] = Field(default_factory=dict)
    seat_map_version: int = 0
    passengers: List[Passenger] = Field(default_factory=list)

    model_config = {"populate_by_name": True}


class TravelDocument(BaseModel):
    """Données lues dans la MRZ du passeport (pont CUPPS)."""
    last_name: str = Field(min_length=1)
    first_name: str = ""
    passport_number: str = Field(min_length=1, max_length=20)
    nationality: str = Field(pattern=r"^[A-Z]{3}$")
    expiry: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


class CheckinRequest(BaseModel):
    pax_id: str
    requested_seat: str
    document: Optional[TravelDocument] = None


class EquipmentChangeRequest(BaseModel):
    aircraft_type: str
    apply: bool = False  # False : simulation seulement, rien n'est modifié


class CheckinResponse(BaseModel):
    status: str
    seat: str
    seq_number: str
    pectab: str
