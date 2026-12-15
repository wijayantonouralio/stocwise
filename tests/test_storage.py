import os
import tempfile
import unittest

from stockguard.storage import Database


class StorageTests(unittest.TestCase):
    def test_connection_context_closes_sqlite_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Database(os.path.join(directory, "stockguard.db"))
            database.initialize()
            connection = database.connect()
            with connection:
                connection.execute("SELECT 1")
            with self.assertRaises(Exception):
                connection.execute("SELECT 1")


if __name__ == "__main__":
    unittest.main()
