"""Run with python -m tests.live_claude. Uses paid calls and demo data only."""
import unittest

from sqlalchemy.orm import Session

from app import models as m
from app.db import Base, make_engine
from app.seed import seed
from app.services import assistant


class ClaudeLive(unittest.TestCase):
    def setUp(self):
        engine = make_engine("sqlite://")
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        self.db = Session(engine, autoflush=False, expire_on_commit=False)
        self.addCleanup(self.db.close)
        seed(self.db)

    def ask(self, message):
        result = assistant.Assistant(self.db, None).handle(message)
        self.assertEqual(result["parser"], "llm", "Request fell back to the offline parser")
        return result

    def test_faculty_window(self):
        result = self.ask("Faculty X cannot teach Monday from 10 AM to noon.")
        self.assertEqual(len(result["constraints"]), 1)
        rule = self.db.get(m.SchedulingConstraint, result["constraints"][0]["id"])
        self.assertEqual(rule.ctype, "faculty_unavailable")
        self.assertEqual(self.db.get(m.Faculty, rule.params["faculty_id"]).name, "Faculty X")
        self.assertEqual((rule.params["day"], rule.params["start"], rule.params["end"]), (0, "10:00", "12:00"))

    def test_batch_break(self):
        result = self.ask("Add a 30-minute break only for batch 882 on Tuesday starting at 11 AM.")
        self.assertEqual(len(result["constraints"]), 1)
        rule = self.db.get(m.SchedulingConstraint, result["constraints"][0]["id"])
        self.assertEqual(rule.ctype, "extra_break")
        self.assertEqual(self.db.get(m.Batch, rule.params["batch_id"]).code, "882")
        self.assertEqual((rule.params["days"], rule.params["start"], rule.params["end"]), ([1], "11:00", "11:30"))

    def test_multiple_actions(self):
        result = self.ask("Batch 883 must have no classes after 3 PM. Then list all rules.")
        self.assertEqual([a["type"] for a in result["parsed"]], ["add_constraint", "list_constraints"])
        self.assertEqual(result["parsed"][0]["time"], "15:00")
        self.assertIn("Active rules", result["reply"])

    def test_explanation(self):
        explanation = assistant.llm_explain("Room 403 is double-booked.", {
            "room": "403", "fixes": ["Move one class to room 404."]})
        self.assertTrue(explanation, "No provider explanation returned")
        self.assertIn("403", explanation)
        self.assertIn("404", explanation)


if __name__ == "__main__":
    if not assistant._llm_available():
        raise SystemExit("Live tests require Anthropic credentials and LLM_ENABLED enabled.")
    unittest.main(verbosity=2)
