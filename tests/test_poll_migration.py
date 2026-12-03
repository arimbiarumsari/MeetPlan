import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import database


class PollTypeMigrationTest(unittest.TestCase):
    def test_existing_polls_survive_and_time_polls_become_possible(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "old.db"
            old_schema = database.SCHEMA.replace("('location', 'activity', 'time')", "('location', 'activity')")
            connection = sqlite3.connect(path)
            connection.executescript(old_schema)
            connection.executescript(
                """
                INSERT INTO users VALUES ('u1', 'Ani', 'ani@example.com', 'x', '2026-12-01T00:00:00+00:00');
                INSERT INTO events(event_id, organizer_id, name, description, duration_minutes, status, created_at)
                    VALUES ('e1', 'u1', 'Lama', '', 60, 'draft', '2026-12-01T00:00:00+00:00');
                INSERT INTO polls VALUES ('p1', 'e1', 'Tempat', 'location', 'open', '2026-12-01T00:00:00+00:00');
                INSERT INTO poll_options VALUES ('o1', 'p1', 'Kafe');
                INSERT INTO poll_options VALUES ('o2', 'p1', 'Taman');
                INSERT INTO votes VALUES ('p1', 'o1', 'u1', '2026-12-01T00:00:00+00:00');
                """
            )
            connection.commit()
            connection.close()

            previous = os.environ.get("MEETPLAN_DB")
            os.environ["MEETPLAN_DB"] = str(path)
            try:
                database.initialize()
                database.initialize()  # running twice must be harmless
            finally:
                if previous is None:
                    os.environ.pop("MEETPLAN_DB", None)
                else:
                    os.environ["MEETPLAN_DB"] = previous

            connection = sqlite3.connect(path)
            connection.execute("PRAGMA foreign_keys = ON")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM polls").fetchone()[0], 1)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM poll_options").fetchone()[0], 2)
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM votes").fetchone()[0], 1)
            connection.execute("INSERT INTO polls VALUES ('p2', 'e1', 'Waktu', 'time', 'open', '2026-12-01T00:00:00+00:00')")
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
            connection.execute("DELETE FROM polls WHERE poll_id = 'p1'")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM poll_options").fetchone()[0], 0)
            connection.close()


if __name__ == "__main__":
    unittest.main()
