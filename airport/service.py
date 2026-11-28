"""Application layer: use-case coordination, validation, authorization, Facade."""
import uuid
from dataclasses import asdict
from .domain import *
from .persistence import Repository

HOME = "BLR"   # origin airport of this demo
MAX_KG = 32.0


class PassengerNotifier:                       # Observer 1: passenger view
    def __init__(self, repo, bus): self.repo = repo; bus.subscribe(self.on_event)
    def on_event(self, e):
        n = {"passenger_id": e["passenger_id"], "time": now(),
             "message": f"Bag {e['baggage_id']}: {e['from']} -> {e['to']}"}
        self.repo.put("notification", uuid.uuid4().hex, n)


class StaffWorkQueue:                          # Observer 2: staff workflow
    def __init__(self, bus): self.queue = []; bus.subscribe(self.queue.append)


class AirportService:
    def __init__(self, repo: Repository = None, bus: EventBus = None):
        self.repo = repo or Repository()
        self.bus = bus or EventBus()
        self.notifier = PassengerNotifier(self.repo, self.bus)
        self.work_queue = StaffWorkQueue(self.bus)
        if not self.repo.count("flight"): self._seed()

    # ---- seed data -------------------------------------------------------
    def _seed(self):
        for f in (Flight("AI101", "DEL", "09:30", 3), Flight("6E202", "BOM", "11:00", 2),
                  Flight("UK303", "MAA", "14:15", 2)):
            self.repo.put("flight", f.flight_number, asdict(f))
        for role, user, name in (("airport_staff", "checkin", "Check-in Agent"),
                                 ("security", "security", "Security Officer"),
                                 ("handler", "handler", "Baggage Handler"),
                                 ("admin", "admin", "Administrator")):
            self.repo.put("staff", user, {"id": user, "role": role, "name": name,
                                          "pw": Staff.hash_pw("demo")})

    # ---- helpers ---------------------------------------------------------
    @staticmethod
    def need(actor, perm):
        if perm not in actor.permissions:
            raise Forbidden(f"Role '{actor.role}' may not perform '{perm}'")

    def bag(self, bid) -> Baggage:
        d = self.repo.get("baggage", bid)
        if not d: raise NotFound(f"Baggage {bid} not found")
        return Baggage.from_dict(d)

    def flight(self, fn) -> Flight:
        d = self.repo.get("flight", fn)
        if not d: raise NotFound(f"Flight {fn} not found")
        return Flight(**d)

    def _save(self, b): self.repo.put("baggage", b.baggage_id, asdict(b))

    def _move(self, b, target, actor, loc=None, note=""):
        prev = b.status
        b.transition(target, loc, actor.name, note)
        self._save(b)
        self.bus.publish({"baggage_id": b.baggage_id, "passenger_id": b.passenger_id,
                          "from": prev, "to": b.status, "note": note})
        return b

    # ---- authentication --------------------------------------------------
    def login(self, username, password) -> Actor:
        s = self.repo.get("staff", username)
        if s:
            st = StaffFactory.create(s["role"], s["id"], s["name"], s["pw"])
            if st.authenticate(password): return st
        elif password == "demo":                      # passengers: document no. / "demo"
            p = self.repo.get("passenger", username)
            if p: return PassengerActor(p["passenger_id"], p["name"])
        raise Forbidden("Invalid credentials")

    # ---- use cases -------------------------------------------------------
    def screen(self, actor, bid, result):
        self.need(actor, "screen"); b = self.bag(bid)
        if result not in ("clear", "suspicious", "prohibited"):
            raise DomainError("result must be clear, suspicious or prohibited")
        b.screening = {"screening_id": "SC-" + bid, "date": now(), "result": result, "inspection": None}
        if result == "clear":
            return self._move(b, Status.SORTED, actor, "Sorting area", "Screening clear")
        if result == "suspicious":
            return self._move(b, Status.HOLD, actor, "Inspection room", "Manual inspection required")
        b.screening["inspection"] = "prohibited"
        self._move(b, Status.HOLD, actor, "Inspection room", "Prohibited item detected")
        return self._move(b, Status.CONFISCATED, actor, "Security vault", "Prohibited item confiscated")

    def inspect(self, actor, bid, outcome):
        self.need(actor, "inspect"); b = self.bag(bid)
        if outcome == "cleared":
            b.screening["inspection"] = "cleared"
            return self._move(b, Status.SORTED, actor, "Sorting area", "Cleared after manual inspection")
        if outcome == "prohibited":
            b.screening["inspection"] = "prohibited"
            return self._move(b, Status.CONFISCATED, actor, "Security vault", "Prohibited item confiscated")
        raise DomainError("outcome must be cleared or prohibited")

    def assign(self, actor, bid, flight_number=None):
        self.need(actor, "assign"); b = self.bag(bid)
        if b.status != Status.SORTED.value:
            raise InvalidTransition("Only cleared (sorted) baggage can be assigned to a flight")
        f = self.flight(flight_number or b.flight_number)
        if f.destination != b.destination:
            raise DomainError(f"Flight {f.flight_number} does not fly to {b.destination}")
        if not f.available:
            return self._move(b, Status.DELAYED, actor, "Sorting area", f"Flight {f.flight_number} full")
        f.assigned.append(bid); self.repo.put("flight", f.flight_number, asdict(f))
        b.flight_number = f.flight_number; self._save(b)
        b.tracking["note"] = f"Assigned to {f.flight_number}"; self._save(b)
        return b

    def rebook(self, actor, bid, flight_number):
        self.need(actor, "rebook"); b = self.bag(bid)
        b.flight_number = flight_number
        self._move(b, Status.SORTED, actor, "Sorting area", f"Rebooked on {flight_number}")
        return self.assign(actor, bid, flight_number)

    def _assigned(self, b):
        return b.baggage_id in self.flight(b.flight_number).assigned

    def load(self, actor, bid):
        self.need(actor, "load"); b = self.bag(bid)
        if b.status == Status.SORTED.value and not self._assigned(b):
            raise DomainError("Assign the baggage to a flight with capacity before loading")
        return self._move(b, Status.LOADED, actor, f"Aircraft {b.flight_number}", "Loaded")

    def depart(self, actor, bid):
        self.need(actor, "depart")
        return self._move(self.bag(bid), Status.IN_TRANSIT, actor, "In flight", "Departed")

    def unload(self, actor, bid, airport):
        self.need(actor, "unload"); b = self.bag(bid); airport = (airport or "").upper()
        if not airport: raise DomainError("airport code required")
        if airport != b.destination:
            return self._move(b, Status.MISROUTED, actor, airport, f"Unloaded at {airport}, expected {b.destination}")
        return self._move(b, Status.UNLOADED, actor, airport, "Unloaded at destination")

    def to_claim(self, actor, bid):
        self.need(actor, "to_claim"); b = self.bag(bid)
        if b.location != b.destination:                       # claim verifies destination
            return self._move(b, Status.INVESTIGATION, actor, None, "Destination mismatch at claim")
        b.claim = {"claim_id": "CL-" + bid, "area": f"{b.destination} Belt 1", "delivery": "Awaiting collection"}
        return self._move(b, Status.CLAIM, actor, b.claim["area"], "Sent to claim area")

    def report_lost(self, actor, bid):
        self.need(actor, "report_lost"); b = self.bag(bid)
        if b.passenger_id != actor.id: raise Forbidden("Not your baggage")
        return self._open_report(b, actor, "Reported lost by passenger")

    def investigate(self, actor, bid):                        # for misrouted bags
        self.need(actor, "investigate")
        return self._open_report(self.bag(bid), actor, "Investigation opened")

    def _open_report(self, b, actor, note):
        if b.lost_report is None:
            b.lost_report = {"report_id": "LR-" + b.baggage_id, "date": now(), "status": "Open"}
        return self._move(b, Status.INVESTIGATION, actor, None, note)

    def recover(self, actor, bid, location=None):
        self.need(actor, "recover"); b = self.bag(bid)
        b.lost_report["status"] = "Recovered"
        b.location = b.destination; b.tracking["history"].append(
            {"time": now(), "status": b.status, "location": b.destination, "by": actor.name,
             "note": "Baggage located and retrieved"})
        b.claim = {"claim_id": "CL-" + bid, "area": f"{b.destination} Belt 1", "delivery": "Awaiting collection"}
        return self._move(b, Status.CLAIM, actor, b.claim["area"], "Recovered, sent to claim area")

    def mark_lost(self, actor, bid):
        self.need(actor, "mark_lost"); b = self.bag(bid)
        if b.lost_report: b.lost_report["status"] = "Closed - Lost"
        return self._move(b, Status.LOST, actor, None, "Marked as lost")

    def collect(self, actor, bid):
        self.need(actor, "collect"); b = self.bag(bid)
        if b.passenger_id != actor.id: raise Forbidden("Not your baggage")
        if not b.claim.get("area", "").startswith(b.destination):
            raise DomainError("Destination verification failed at claim")
        b.claim["delivery"] = "Collected"
        return self._move(b, Status.DELIVERED, actor, b.claim.get("area"), "Collected by passenger")

    # ---- queries ---------------------------------------------------------
    def list_baggage(self, actor):
        bags = self.repo.all("baggage")
        if actor.role == "passenger":
            bags = [b for b in bags if b["passenger_id"] == actor.id]
        return bags

    def get_baggage(self, actor, bid):
        b = self.bag(bid)
        if actor.role == "passenger" and b.passenger_id != actor.id: raise Forbidden("Not your baggage")
        return asdict(b)

    def notifications(self, actor):
        return [n for n in self.repo.all("notification") if n["passenger_id"] == actor.id][-20:]

    def operational_report(self, actor):
        self.need(actor, "report")
        bags = self.repo.all("baggage"); by = {}
        for b in bags: by[b["status"]] = by.get(b["status"], 0) + 1
        rep = {"generated": now(), "total_baggage": len(bags), "by_status": by,
               "open_lost_reports": sum(1 for b in bags if b["lost_report"] and b["lost_report"]["status"] == "Open"),
               "flights": [{"flight": f["flight_number"], "to": f["destination"],
                            "loaded": len(f["assigned"]), "capacity": f["capacity"]} for f in self.repo.all("flight")]}
        self.repo.put("report", uuid.uuid4().hex, rep)
        return rep


class CheckInFacade:
    """Facade: one entry point for the whole check-in workflow."""
    def __init__(self, svc: AirportService): self.svc = svc

    def check_in(self, actor, name, document, weight, flight_number):
        s = self.svc; s.need(actor, "register")
        name, document = (name or "").strip(), (document or "").strip()
        if not name or not document: raise DomainError("Passenger name and document are required (verification failed)")
        try: weight = float(weight)
        except (TypeError, ValueError): raise DomainError("Invalid baggage weight")
        if not 0 < weight <= MAX_KG: raise DomainError(f"Weight must be between 0 and {MAX_KG} kg")
        f = s.flight(flight_number)
        if not s.repo.get("passenger", document):
            s.repo.put("passenger", document, asdict(Passenger(document, name, document)))
        bid = f"BG{s.repo.count('baggage') + 1:04d}"
        b = Baggage(bid, document, weight, f.destination, f.flight_number)
        b.tag = {"tag_id": "TG-" + bid, "issue_date": now(), "barcode": "*" + bid + "*"}
        b.tracking = {"tracking_id": "TR-" + bid, "last_updated": now(),
                      "current_status": b.status, "history": [
                          {"time": now(), "status": b.status, "location": "Check-in", "by": actor.name,
                           "note": "Baggage registered and tag generated"}]}
        s._save(b)
        s._move(b, Status.SCREENING, actor, "Security screening", "Forwarded to screening")
        return asdict(b)
