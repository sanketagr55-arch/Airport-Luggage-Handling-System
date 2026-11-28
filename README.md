# Airport Luggage Handling System

Working implementation of the OOAD case study (CSE556, RIT Bangalore). Python 3.9+, **no external dependencies**.

## Run
    python run.py            # http://localhost:8000  (SQLite file: airport.db)
    python -m unittest discover -s tests -t .

## Demo logins (password `demo`)
| User | Role | Can do |
|---|---|---|
| `checkin` | AirportStaff | verify passenger, register bag, generate tag |
| `security` | SecurityInvestigationStaff | screen, manual inspection, investigate, mark lost |
| `handler` | BaggageHandlingStaff | assign/rebook flight, load, depart, unload, claim, recover |
| `admin` | AirportAdministrator | monitor + operational report |
| *document no.* | Passenger | track, report lost, collect (exists after check-in) |

## Demo scenarios
1. **Normal:** checkin → security (clear) → handler (assign, load, depart, unload at DEL, send to claim) → passenger collects.
2. **Security hold:** screen as *Suspicious*, then inspect as Cleared / Prohibited (confiscated).
3. **Delay:** AI101 holds 3 bags, 6E202/UK303 hold 2; a full flight sets the bag to *Delayed*, then *Rebook*.
4. **Misroute:** unload at a code ≠ destination → *Misrouted* → security investigates → *Mark lost*.
5. **Lost & recovered:** passenger *Report lost* → handler *Recover* → passenger collects.

## Report → code mapping
| Report section | File |
|---|---|
| Domain layer (Baggage, tag, tracking, screening, Flight, Staff hierarchy) | `airport/domain.py` |
| State pattern (lifecycle from state chart, §5.6) | `domain.py` – `STATES`, `Baggage.transition` |
| Factory Method (Staff roles) | `domain.py` – `StaffFactory` |
| Observer (passenger notices, staff queue) | `domain.py` – `EventBus`; `service.py` – `PassengerNotifier`, `StaffWorkQueue` |
| Facade (check-in workflow) | `service.py` – `CheckInFacade` |
| Application layer, role authorization, validation rules (§9.2–9.3) | `service.py` – `AirportService` |
| Persistence layer | `airport/persistence.py` |
| Presentation layer (API + role-aware UI) | `airport/server.py`, `static/index.html` |
