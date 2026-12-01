"""Report safety regression tests against the bundled real snapshot."""
import copy
import importlib.util
import io
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import types
import unittest
from contextlib import redirect_stdout, closing
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('report_tool', ROOT / 'scripts/doubao.py')
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class ReportSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.old_db = tool.DB
        tool.DB = str(Path(cls.temp.name) / 'real.db')
        with closing(tool.conn()) as con:
            cls.real_cat = tool.fetch_cat(con, 1000009871)

    @classmethod
    def tearDownClass(cls):
        tool.DB = cls.old_db
        cls.temp.cleanup()

    def test_raw_text_is_escaped(self):
        payload = '<img src=x onerror="alert(1)">'
        cat = copy.deepcopy(self.real_cat)
        cat['cat']['path'] = payload
        cat['dims'][0]['name'] = payload
        cat['dims'][0]['qs'][0] = payload
        with patch.object(tool, 'sibling_quotes', return_value=([], 0, [])):
            html = tool.build_html(payload, [cat], payload, payload)
        self.assertNotIn(payload, html)
        self.assertIn('&lt;img', html)
        self.assertIn('sandbox', html)

    def test_markdown_links_restrict_schemes(self):
        for url in ('javascript:alert%281%29', 'data:text/html,hello', 'vbscript:hello', '//example.com', '\\example.com'):
            with self.subTest(url=url):
                self.assertNotIn('<a ', tool.md2html('[test](' + url + ')'))
        for url in ('https://example.com', 'http://example.com', 'mailto:a@example.com', '#local', 'notes/page.html'):
            with self.subTest(url=url):
                self.assertIn('<a ', tool.md2html('[test](' + url + ')'))

    def test_automatic_analysis_stays_within_evidence(self):
        text = tool.auto_insight([self.real_cat], ['高筋'])
        for unsupported in ('买家第一问', '没有取舍余地', '不会往下翻', '直接伤成交', '等于在豆包里隐身'):
            self.assertNotIn(unsupported, text)
        self.assertIn('不代表搜索量', text)
        self.assertIn('保留', text)

    def test_brief_explains_denominator(self):
        args = types.SimpleNamespace(cat='1000009871', product='高筋面粉', focus='', out=None)
        with redirect_stdout(io.StringIO()) as output:
            tool.cmd_brief(args)
        self.assertIn('分母', output.getvalue())
        self.assertNotIn('检索入口', output.getvalue())

    def test_conn_rebuilds_after_real_source_changes(self):
        # A whitespace-only source change keeps every real record unchanged.
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            raw = base / 'data/raw/data.json'
            raw.parent.mkdir(parents=True)
            original = (ROOT / 'data/raw/data.json').read_bytes()
            raw.write_bytes(original)
            db = base / 'data/local.db'
            with patch.object(tool, 'BASE', str(base)), patch.object(tool, 'DB', str(db)):
                c = tool.conn(); c.close()
                raw.write_bytes(original + b'\n')
                c = tool.conn()
                actual = c.execute("SELECT v FROM meta WHERE k='source_sha256'").fetchone()[0]
                c.close()
                self.assertEqual(actual, hashlib.sha256(raw.read_bytes()).hexdigest())


if __name__ == '__main__':
    unittest.main()
