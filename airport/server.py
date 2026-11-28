"""Presentation layer: JSON API + static single-page UI (stdlib only)."""
import json, re, secrets, sys
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from .domain import DomainError, Forbidden, NotFound
from .persistence import Repository
from .service import AirportService, CheckInFacade

STATIC = Path(__file__).resolve().parent.parent / "static"
ACTIONS = {"screen": "result", "inspect": "outcome", "assign": "flight_number", "rebook": "flight_number",
           "load": None, "depart": None, "unload": "airport", "to_claim": None, "report_lost": None,
           "investigate": None, "recover": None, "mark_lost": None, "collect": None}


def make_handler(svc: AirportService):
    facade, sessions = CheckInFacade(svc), {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _send(self, code, obj, ctype="application/json"):
            body = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
            self.send_response(code); self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

        def _actor(self):
            a = sessions.get(self.headers.get("Authorization", "").replace("Bearer ", ""))
            if not a: raise Forbidden("Please log in")
            return a

        def do_GET(self):
            if not self.path.startswith("/api/"):
                return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
            self._run(self._get)

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            self.body = json.loads(self.rfile.read(n) or b"{}")
            self._run(self._post)

        def _run(self, fn):
            try: self._send(200, fn())
            except Forbidden as e: self._send(403, {"error": str(e)})
            except NotFound as e: self._send(404, {"error": str(e)})
            except DomainError as e: self._send(400, {"error": str(e)})
            except Exception as e: self._send(500, {"error": f"Server error: {e}"})

        def _get(self):
            p = self.path.split("?")[0]
            if p == "/api/flights": return svc.repo.all("flight")
            a = self._actor()
            if p == "/api/me": return {"id": a.id, "name": a.name, "role": a.role}
            if p == "/api/baggage": return svc.list_baggage(a)
            if p == "/api/notifications": return svc.notifications(a)
            if p == "/api/report": return svc.operational_report(a)
            m = re.fullmatch(r"/api/baggage/([\w-]+)", p)
            if m: return svc.get_baggage(a, m.group(1))
            raise NotFound("Unknown endpoint")

        def _post(self):
            p = self.path
            if p == "/api/login":
                a = svc.login(self.body.get("username", ""), self.body.get("password", ""))
                tok = secrets.token_hex(16); sessions[tok] = a
                return {"token": tok, "id": a.id, "name": a.name, "role": a.role}
            a = self._actor()
            if p == "/api/checkin":
                b = self.body
                return facade.check_in(a, b.get("name"), b.get("document"), b.get("weight"), b.get("flight_number"))
            m = re.fullmatch(r"/api/baggage/([\w-]+)/(\w+)", p)
            if m and m.group(2) in ACTIONS:
                arg = ACTIONS[m.group(2)]
                args = [self.body.get(arg)] if arg else []
                return asdict(getattr(svc, m.group(2))(a, m.group(1), *args))
            raise NotFound("Unknown endpoint")
    return H


def main(port=8000, db="airport.db"):
    svc = AirportService(Repository(db))
    print(f"Airport Luggage Handling System running at http://localhost:{port}")
    ThreadingHTTPServer(("", port), make_handler(svc)).serve_forever()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8000)
