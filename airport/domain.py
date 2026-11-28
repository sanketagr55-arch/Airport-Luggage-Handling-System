"""Domain layer: entities, State pattern, Observer events, Staff factory."""
import hashlib, itertools
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Optional


class DomainError(Exception): pass
class InvalidTransition(DomainError): pass
class Forbidden(DomainError): pass
class NotFound(DomainError): pass


class Status(str, Enum):
    REGISTERED = "Registered"
    SCREENING = "Security Screening"
    HOLD = "Security Hold"
    CONFISCATED = "Confiscated"
    SORTED = "Sorted for Flight"
    DELAYED = "Delayed"
    LOADED = "Loaded onto Aircraft"
    IN_TRANSIT = "In Transit"
    UNLOADED = "Unloaded at Destination"
    MISROUTED = "Misrouted"
    CLAIM = "Baggage Claim"
    DELIVERED = "Delivered to Passenger"
    INVESTIGATION = "Lost Baggage Investigation"
    LOST = "Marked as Lost"


# ---------- State pattern: one state object per lifecycle state -------------
class BaggageState:
    name: Status
    allowed: tuple = ()

    def can_go(self, target: Status) -> bool:
        return target in self.allowed


S = Status
_TABLE = {
    S.REGISTERED: (S.SCREENING,),
    S.SCREENING: (S.SORTED, S.HOLD),
    S.HOLD: (S.SORTED, S.CONFISCATED),
    S.SORTED: (S.LOADED, S.DELAYED, S.INVESTIGATION),
    S.DELAYED: (S.SORTED, S.INVESTIGATION),
    S.LOADED: (S.IN_TRANSIT, S.INVESTIGATION),
    S.IN_TRANSIT: (S.UNLOADED, S.MISROUTED, S.INVESTIGATION),
    S.UNLOADED: (S.CLAIM, S.MISROUTED, S.INVESTIGATION),
    S.MISROUTED: (S.INVESTIGATION,),
    S.CLAIM: (S.DELIVERED, S.INVESTIGATION),
    S.INVESTIGATION: (S.CLAIM, S.LOST),
    S.CONFISCATED: (), S.DELIVERED: (), S.LOST: (),
}
STATES = {
    st: type(st.name.title().replace("_", "") + "State", (BaggageState,),
             {"name": st, "allowed": nxt})()
    for st, nxt in _TABLE.items()
}


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------- Entities --------------------------------------------------------
@dataclass
class Passenger:
    passenger_id: str
    name: str
    document: str


@dataclass
class Flight:
    flight_number: str
    destination: str
    departure_time: str
    capacity: int
    assigned: list = field(default_factory=list)

    @property
    def available(self) -> bool:
        return len(self.assigned) < self.capacity


@dataclass
class Baggage:
    baggage_id: str
    passenger_id: str
    weight: float
    destination: str
    flight_number: str
    status: str = Status.REGISTERED.value
    location: str = "Check-in"
    tag: dict = field(default_factory=dict)          # BaggageTag (composition)
    tracking: dict = field(default_factory=dict)     # BaggageTracking (composition)
    screening: dict = field(default_factory=dict)    # SecurityScreening + ManualInspection
    lost_report: Optional[dict] = None               # LostBaggageReport
    claim: dict = field(default_factory=dict)        # BaggageClaim

    def transition(self, target: Status, location: str, actor: str, note: str = ""):
        cur = STATES[Status(self.status)]
        if not cur.can_go(target):
            raise InvalidTransition(f"Cannot move from '{self.status}' to '{target.value}'")
        self.status = target.value
        if location:
            self.location = location
        t = self.tracking
        t["current_status"], t["last_updated"] = self.status, now()
        t.setdefault("history", []).append(
            {"time": t["last_updated"], "status": self.status,
             "location": self.location, "by": actor, "note": note})

    @classmethod
    def from_dict(cls, d): return cls(**d)


# ---------- Actors: abstract Staff + specialisations + Factory Method -------
class Actor:
    role = ""; permissions: frozenset = frozenset()
    def __init__(self, ident, name): self.id, self.name = ident, name


class Staff(Actor):
    permissions = frozenset({"view_all"})
    def __init__(self, ident, name, password_hash=""):
        super().__init__(ident, name); self._pw = password_hash

    @staticmethod
    def hash_pw(pw: str) -> str: return hashlib.sha256(pw.encode()).hexdigest()
    def authenticate(self, pw: str) -> bool: return self._pw == self.hash_pw(pw)


class AirportStaff(Staff):
    role = "airport_staff"; permissions = Staff.permissions | {"register"}

class SecurityInvestigationStaff(Staff):
    role = "security"; permissions = Staff.permissions | {"screen", "inspect", "investigate", "mark_lost"}

class BaggageHandlingStaff(Staff):
    role = "handler"
    permissions = Staff.permissions | {"assign", "load", "depart", "unload", "to_claim", "rebook", "recover"}

class AirportAdministrator(Staff):
    role = "admin"; permissions = Staff.permissions | {"monitor", "report"}

class PassengerActor(Actor):
    role = "passenger"; permissions = frozenset({"track", "report_lost", "collect"})


class StaffFactory:
    _roles = {c.role: c for c in (AirportStaff, SecurityInvestigationStaff,
                                  BaggageHandlingStaff, AirportAdministrator)}
    @classmethod
    def create(cls, role, ident, name, pw_hash=""):
        if role not in cls._roles: raise DomainError(f"Unknown staff role: {role}")
        return cls._roles[role](ident, name, pw_hash)


# ---------- Observer: status-change events ----------------------------------
class EventBus:
    def __init__(self): self._subs = []
    def subscribe(self, fn): self._subs.append(fn)
    def publish(self, event: dict):
        for fn in self._subs: fn(event)
