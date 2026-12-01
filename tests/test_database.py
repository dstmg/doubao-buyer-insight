from contextlib import closing
import hashlib
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_db

class DatabaseTests(unittest.TestCase):
    def test_real_data_counts_and_source_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = pathlib.Path(tmp) / "test.db"
            result = build_db.build(str(ROOT / "data/raw/data.json"), str(db))
            self.assertEqual(result["q"], 142647)
            self.assertEqual(result["cats"], 2425)
            with closing(sqlite3.connect(db)) as con:
                stored = con.execute("SELECT v FROM meta WHERE k='source_sha256'").fetchone()[0]
            self.assertEqual(stored, hashlib.sha256((ROOT / "data/raw/data.json").read_bytes()).hexdigest())

    def test_bad_input_keeps_existing_database(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = pathlib.Path(tmp)
            db = tmp / "old.db"
            build_db.build(str(ROOT / "data/raw/data.json"), str(db))
            original = db.read_bytes()
            data = json.loads((ROOT / "data/raw/data.json").read_text(encoding="utf-8"))
            data["cats"][0] = data["cats"][0][:1]
            bad = tmp / "bad.json"
            bad.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                build_db.build(str(bad), str(db))
            self.assertEqual(db.read_bytes(), original)
            self.assertEqual(list(tmp.glob(".doubao-*")), [])

if __name__ == "__main__":
    unittest.main()
