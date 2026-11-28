import unittest
from airport.domain import *
from airport.service import AirportService, CheckInFacade


class Flow(unittest.TestCase):
    def setUp(self):
        self.s = AirportService(); self.f = CheckInFacade(self.s)
        L = self.s.login
        self.agent, self.sec, self.h, self.adm = L("checkin", "demo"), L("security", "demo"), L("handler", "demo"), L("admin", "demo")

    def checkin(self, doc="P1", fl="AI101"):
        b = self.f.check_in(self.agent, "Asha", doc, 20, fl)
        return b["baggage_id"], self.s.login(doc, "demo")

    def to_loaded(self, bid):
        self.s.screen(self.sec, bid, "clear"); self.s.assign(self.h, bid); self.s.load(self.h, bid)

    def test_happy_path(self):
        bid, pax = self.checkin()
        self.assertEqual(self.s.bag(bid).status, Status.SCREENING.value)
        self.to_loaded(bid); self.s.depart(self.h, bid)
        self.s.unload(self.h, bid, "DEL"); self.s.to_claim(self.h, bid); self.s.collect(pax, bid)
        b = self.s.bag(bid)
        self.assertEqual(b.status, Status.DELIVERED.value)
        self.assertGreaterEqual(len(b.tracking["history"]), 8)
        self.assertTrue(self.s.notifications(pax))

    def test_suspicious_then_cleared_and_prohibited(self):
        a, _ = self.checkin("P1"); b, _ = self.checkin("P2")
        self.s.screen(self.sec, a, "suspicious"); self.assertEqual(self.s.bag(a).status, Status.HOLD.value)
        self.s.inspect(self.sec, a, "cleared"); self.assertEqual(self.s.bag(a).status, Status.SORTED.value)
        self.s.screen(self.sec, b, "prohibited"); self.assertEqual(self.s.bag(b).status, Status.CONFISCATED.value)

    def test_full_flight_delays_then_rebook(self):
        ids = [self.checkin(f"X{i}", "6E202")[0] for i in range(3)]   # capacity 2
        for i in ids: self.s.screen(self.sec, i, "clear"); self.s.assign(self.h, i)
        self.assertEqual(self.s.bag(ids[2]).status, Status.DELAYED.value)
        with self.assertRaises(InvalidTransition): self.s.load(self.h, ids[2])

    def test_misroute_and_lost(self):
        bid, pax = self.checkin()
        self.to_loaded(bid); self.s.depart(self.h, bid)
        self.s.unload(self.h, bid, "BOM"); self.assertEqual(self.s.bag(bid).status, Status.MISROUTED.value)
        self.s.investigate(self.sec, bid); self.s.mark_lost(self.sec, bid)
        self.assertEqual(self.s.bag(bid).status, Status.LOST.value)

    def test_report_lost_and_recover(self):
        bid, pax = self.checkin()
        self.to_loaded(bid); self.s.depart(self.h, bid)
        self.s.report_lost(pax, bid); self.s.recover(self.h, bid)
        self.s.collect(pax, bid)
        self.assertEqual(self.s.bag(bid).lost_report["status"], "Recovered")
        self.assertEqual(self.s.bag(bid).status, Status.DELIVERED.value)

    def test_rules(self):
        bid, pax = self.checkin()
        with self.assertRaises(Forbidden): self.s.screen(self.agent, bid, "clear")
        with self.assertRaises(InvalidTransition): self.s.assign(self.h, bid)     # not cleared yet
        with self.assertRaises(DomainError): self.f.check_in(self.agent, "A", "Z", 99, "AI101")
        other = self.s.login(self.checkin("P9")[1].id, "demo")
        with self.assertRaises(Forbidden): self.s.get_baggage(other, bid)
        with self.assertRaises(Forbidden): self.s.login("checkin", "bad")

    def test_report(self):
        self.checkin(); self.assertEqual(self.s.operational_report(self.adm)["total_baggage"], 1)


if __name__ == "__main__": unittest.main()
