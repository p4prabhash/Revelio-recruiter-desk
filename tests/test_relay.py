import sqlite3
import unittest
from pathlib import Path

from app.agent import Session, handle
from app.config import SENSITIVE_COLUMNS
from app.db import init_app_tables
from app.ingest import load
from app.search import Catalog

DATA = Path("/Users/prabhashchandrajha/Desktop/aniket/revelio")


class RelayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = sqlite3.connect(":memory:")
        cls.conn.row_factory = sqlite3.Row
        init_app_tables(cls.conn)
        load(cls.conn, DATA)
        cls.catalog = Catalog(cls.conn)

    def test_sensitive_columns_are_not_loaded(self):
        cols = [
            row[1]
            for row in self.conn.execute('PRAGMA table_info("revelio_individual_user_202611")')
        ]
        self.assertIn("USER_ID", cols)
        self.assertIn("PRESTIGE", cols)
        for column in SENSITIVE_COLUMNS:
            self.assertNotIn(column, cols)

    def test_java_developers_in_india(self):
        people, interpreted = self.catalog.search_talent("Java developers in India")
        self.assertEqual(interpreted["country"], "India")
        self.assertTrue(people)
        self.assertTrue(any("java" in person["headline"].lower() for person in people))
        self.assertTrue(all(person["country"] == "India" for person in people))

    def test_senior_marketers_united_states(self):
        people, interpreted = self.catalog.search_talent("Senior marketers in the United States")
        self.assertEqual(interpreted["country"], "United States")
        self.assertEqual(interpreted["category"], "Marketing")
        self.assertGreaterEqual(interpreted["seniority_min"], 4)
        self.assertTrue(people)
        self.assertTrue(all(person["country"] == "United States" for person in people))
        self.assertTrue(all(person["seniority"] >= 4 for person in people))
        self.assertTrue(all(person["job_category"] == "Marketing" for person in people))

    def test_connect_logs_outreach_without_inventing_contact(self):
        session = Session()
        result = handle(self.catalog, session, "Connect me with the top Java developer in India", self.conn)
        self.assertEqual(result["intent"], "connect")
        self.assertIn("personal email", result["reply"].lower())
        connection = result["connection"]
        self.assertEqual(connection["status"], "sent")
        self.assertTrue(any(message["sender"] == "recruiter" for message in connection["messages"]))
        blob = " ".join(message["body"] for message in connection["messages"]).lower()
        self.assertNotIn("@", blob)

    def test_dictionary_mentions_user_id_join(self):
        result = handle(self.catalog, Session(), "What data do you have?", self.conn)
        self.assertEqual(result["intent"], "dictionary")
        self.assertIn("USER_ID", result["reply"])


if __name__ == "__main__":
    unittest.main()
