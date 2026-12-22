"""Drive the real page in Chrome and compare it with the CSV files read by Python."""
import codecs
import csv
import functools
import io
import json
import re
import sys
import threading
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from build_manifest import build, parse_name

NONMGR = "非擔任主管職務之全時員工薪資資訊"
FIN = "財務報告附註揭露之員工福利(薪資)資訊"


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def hkscs_fallback(error):
    # A few characters (e.g. 0xFBA3) exist only in the HKSCS extension of Big5.
    end = error.start + 2
    return error.object[error.start:end].decode("big5hkscs"), end


codecs.register_error("hkscs", hkscs_fallback)


def read(doc):
    rows = []
    for info in build(ROOT / "data")["files"]:
        if info["doc"] == doc and info["year"] == "114":
            text = (ROOT / "data" / info["file"]).read_bytes().decode("cp950", "hkscs")
            rows += [[info["market"]] + r for r in list(csv.reader(io.StringIO(text)))[1:]]
    return rows


def num(s):
    return float(s.replace(",", "").replace("%", ""))


class SiteTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        manifest = ROOT / "data/manifest.json"
        content = json.dumps(build(ROOT / "data"), ensure_ascii=False, indent=2)
        if not manifest.exists() or manifest.read_text(encoding="utf-8") != content:
            manifest.write_text(content, encoding="utf-8")
        handler = functools.partial(QuietHandler, directory=str(ROOT))
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.pw = sync_playwright().start()
        cls.browser = cls.pw.chromium.launch(channel="chrome")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.page = self.browser.new_page(viewport={"width": 1920, "height": 1000})
        self.page.set_default_timeout(8000)
        self.errors = []
        self.page.on("pageerror", lambda e: self.errors.append(str(e)))
        self.page.goto(f"http://127.0.0.1:{self.server.server_port}/")
        self.page.wait_for_selector("#grid tbody tr")

    def tearDown(self):
        self.page.close()
        self.assertEqual(self.errors, [])

    def all_rows(self):
        return self.page.evaluate("""async () => {
          const s = document.getElementById('scroller'), b = document.querySelector('#grid tbody');
          const total = Number(document.getElementById('status').textContent.match(/[\\d,]+/)[0].replace(',', ''));
          for (const stop = Date.now() + 8000; b.rows.length < total && Date.now() < stop;) {
            s.scrollTop = 0; s.scrollTop = s.scrollHeight;
            s.dispatchEvent(new Event('scroll'));
            await new Promise(r => setTimeout(r));
          }
          return [...b.rows].map(r => [...r.cells].slice(1).map(c => c.textContent));
        }""")

    def check_every_cell(self, doc, width):
        # The page must present official data unchanged apart from separators.
        clean = lambda s: "".join(s.replace(",", "").split())
        expected = {(r[0], r[2]): r for r in read(doc)}
        rows = self.all_rows()
        self.assertEqual(len(rows), len(expected))
        for row in rows:
            raw = expected[row[0], row[2]][:width]
            self.assertEqual([clean(v) for v in row], [clean(v) for v in raw])
        return rows

    def test_nonmanager_table_opens_ranked_by_median(self):
        # The owner scans for jobs from the highest median salary down.
        rows = self.check_every_cell(NONMGR, 32)
        medians = [num(r[9]) for r in rows]
        self.assertEqual(medians, sorted(medians, reverse=True))

    def test_financial_table_keeps_every_cell(self):
        self.page.select_option("#doc", FIN)
        self.page.wait_for_function("document.querySelector('#status').textContent.includes('1,845')")
        rows = self.check_every_cell(FIN, 16)
        salary = [num(r[9]) for r in rows]
        self.assertEqual(salary, sorted(salary, reverse=True))

    def test_missing_values_stay_last_in_both_directions(self):
        # Otherwise companies without data would look like the lowest or highest payers.
        for _ in range(2):
            self.page.locator("th[title*='男性員工薪資-平均數(仟元)-114年'] button").click()
            values = [r[13] for r in self.all_rows()]
            first_missing = values.index("不適用")
            self.assertEqual(first_missing, 209)
            self.assertEqual(set(values[first_missing:]), {"不適用"})

    def test_filters_combine(self):
        self.page.select_option("#market", "上櫃")
        self.page.select_option("#industry", "半導體業")
        self.page.fill("#headcount", "500")
        expected = {r[2] for r in read(NONMGR)
                    if r[0] == "上櫃" and r[1] == "半導體業" and num(r[5]) >= 500}
        self.assertTrue(expected)
        self.assertEqual({r[2] for r in self.all_rows()}, expected)

    def test_header_restores_official_levels(self):
        groups = self.page.locator("th.group").all_inner_texts()
        self.assertEqual(groups, ["非擔任主管職務之全時員工資訊", "非擔任主管職務之全時員工性別薪資資訊",
                                  "同業公司資訊", "薪資統計情形"])
        leaves = self.page.locator("#grid thead tr:nth-child(3) th").all_inner_texts()
        self.assertEqual([t.split("▼")[0].strip() for t in leaves], ["114年", "113年", "調整變動情形(%)"] * 6)

    def test_hiding_a_group_keeps_header_and_body_aligned(self):
        self.page.locator("#groups label", has_text="性別").click()
        self.assertEqual(self.page.locator("#grid tbody tr").first.locator("td").count(), 33 - 12)
        self.assertEqual(self.page.locator("#grid thead tr:nth-child(3) th").count(), 6)

    def test_block_choice_survives_reload_for_its_own_document(self):
        # The owner sets the blocks once; the other report must stay untouched.
        box = lambda name: self.page.get_by_label(name, exact=True)
        self.assertTrue(all(b.is_checked() for b in self.page.locator("#groups input").all()))
        box("同業公司資訊").uncheck()
        self.page.reload()
        self.page.wait_for_selector("#grid tbody tr")
        self.assertFalse(box("同業公司資訊").is_checked())
        self.assertNotIn("同業公司資訊", self.page.locator("th.group").all_inner_texts())
        self.page.select_option("#doc", FIN)
        box("同產業公司").wait_for()
        self.assertEqual(self.page.locator("th.group").all_inner_texts(), ["公司年度資訊", "同產業公司"])

    def test_header_clicks_cycle_descending_ascending_unsorted(self):
        # The third click must bring back the official file order.
        header = self.page.locator("th[title='公司代號'] button")
        codes = lambda: [r[2] for r in self.all_rows()]
        official = [r[2] for r in read(NONMGR)]
        header.click()
        self.assertEqual(codes(), sorted(official, reverse=True))
        header.click()
        self.assertEqual(codes(), sorted(official))
        header.click()
        self.assertEqual(codes(), official)
        self.assertEqual(self.page.locator("th.sorted").count(), 0)

    def test_headcount_highlight_has_two_levels(self):
        # Company size is judged at a glance: 500+ is faint, 1,000+ is strong, nothing else is marked.
        script = """() => [...document.querySelectorAll('#grid tbody tr')].map(row =>
          [...row.cells].slice(1).map(c => ['medium', 'high'].filter(k => c.classList.contains(k)).join()))"""
        for doc, people, count in ((NONMGR, 5, "1,826"), (FIN, 7, "1,845")):
            self.page.select_option("#doc", doc)
            self.page.wait_for_function(f"document.querySelector('#status').textContent.includes('{count}')")
            rows = self.all_rows()
            for row, marks in zip(rows, self.page.evaluate(script)):
                n = num(row[people])
                expected = [""] * len(row)
                expected[people] = "high" if n >= 1000 else "medium" if n >= 500 else ""
                self.assertEqual(marks, expected)

    def test_notes_use_the_same_names_as_the_table(self):
        # Readers look the terms up in the table, so wording must match exactly.
        names = {NONMGR, FIN}
        for doc in (NONMGR, FIN):
            self.page.select_option("#doc", doc)
            count = "1,826" if doc == NONMGR else "1,845"
            self.page.wait_for_function(f"document.querySelector('#status').textContent.includes('{count}')")
            headers = self.page.evaluate("[...document.querySelectorAll('#grid thead th[title]')].map(t => t.title)")
            names |= set(self.page.evaluate("""async names => {
              const { layoutHeaders } = await import('/assets/lib.js');
              return layoutHeaders(names).flatMap(({ group, metric, sub }) => {
                return [group, metric, sub, `${group}-${metric}`, `${group}-${metric}-${sub}`];
              });
            }""", headers))
        text = self.page.locator("#notes").text_content()
        terms = {t for t in re.findall("「([^「」]+)」", text)
                 if re.search(r"員工薪資|員工福利|每股盈餘|公司資訊|%", t)}
        self.assertGreaterEqual(len(terms), 10)
        self.assertEqual(terms - names, set())
        for doc in (NONMGR, FIN):
            self.assertEqual(text.count(doc), text.count(f"「{doc}」"))
        self.assertNotRegex(text, "EPS|財報|勞健保")

    def test_displayed_headers_use_only_csv_wording(self):
        # Official names must not be reworded: the visible levels above each
        # column have to rebuild its CSV name character by character.
        script = """() => {
          const grid = [], out = [];
          [...document.querySelector('#grid thead').rows].forEach((tr, r) => {
            let c = 0;
            for (const th of tr.cells) {
              while (grid[r]?.[c]) c++;
              for (let i = 0; i < th.rowSpan; i++) for (let j = 0; j < th.colSpan; j++)
                (grid[r + i] ??= [])[c + j] = th;
            }
          });
          for (let c = 1; c < grid[0].length; c++) {
            const levels = [...new Set(grid.map(row => row[c]))];
            out.push([levels.at(-1).title, levels.map(th =>
              [th.querySelector('span')?.textContent ?? '', th.querySelector('small')?.textContent ?? ''])]);
          }
          return out;
        }"""
        plain = lambda s: s.replace("-", "")
        for doc in (NONMGR, FIN):
            path = next(i["file"] for i in build(ROOT / "data")["files"] if i["doc"] == doc)
            text = (ROOT / "data" / path).read_bytes().decode("cp950", "hkscs")
            official = [h for h in next(csv.reader(io.StringIO(text))) if h]
            self.page.select_option("#doc", doc)
            count = "1,826" if doc == NONMGR else "1,845"
            self.page.wait_for_function(f"document.querySelector('#status').textContent.includes('{count}')")
            shown = self.page.evaluate(script)
            self.assertEqual(sorted(name for name, _ in shown), sorted(official + ["市場別"]))
            for name, levels in shown:
                if "調整變動情形" in name:
                    # Unit of the parent metric belongs to the year columns; the CSV
                    # leaves the group name out of some change columns.
                    parts = plain("".join(label for label, _ in levels))
                    self.assertTrue(parts.endswith(plain(name)), (name, parts))
                else:
                    parts = "".join(label + unit for label, unit in levels)
                    self.assertEqual(sorted(plain(parts)), sorted(plain(name)))
                    for label, unit in levels:
                        self.assertIn(label, name)
                        self.assertIn(unit, name)

    def test_long_texts_of_one_company_open_and_close_together(self):
        # The explanation and the improvement plan are read as a pair.
        rows = self.page.locator("#grid tbody tr:has(td.long button)")
        state = lambda i: [b.get_attribute("aria-expanded") for b in rows.nth(i).locator("td.long button").all()]
        self.assertEqual(state(0), ["false", "false"])
        rows.nth(0).locator("td.long button").nth(0).click()
        self.assertEqual(state(0), ["true", "true"])
        self.assertEqual(state(1), ["false", "false"])
        rows.nth(0).locator("td.long button").nth(1).click()
        self.assertEqual(state(0), ["false", "false"])

    def test_four_digit_rank_is_not_cut_off(self):
        self.all_rows()
        self.assertTrue(self.page.evaluate(
            "[...document.querySelectorAll('td.rank')].every(c => c.scrollWidth <= c.clientWidth)"))

    # ---------- Cases the current official files do not contain ----------

    def serve(self, files, skipped=()):
        """Reload the page on made-up files: {file name: text, bytes or None for HTTP 404}."""
        def handle(route):
            name = unquote(route.request.url.split("/data/")[1])
            if name == "manifest.json":
                listed = [parse_name(f) for f in files]
                route.fulfill(json={"files": listed, "skipped": list(skipped)})
            elif files[name] is None:
                route.fulfill(status=404)
            else:
                body = files[name]
                route.fulfill(body=body if isinstance(body, bytes) else body.encode("cp950"))
        self.page.route("**/data/**", handle)
        self.page.reload()
        self.page.wait_for_function(
            "!['', '讀取中…'].includes(document.querySelector('#status').textContent)")
        return self.page.locator("#status").text_content()

    HEAD = "產業類別,公司代號,公司名稱,"

    def test_misnamed_files_are_reported_even_without_valid_files(self):
        # A file the owner added must never disappear without a word.
        good = {"S_甲_上市_全部產業_114.csv": self.HEAD + "值\n水泥,1101,台泥,5\n"}
        self.assertIn("壞檔名.csv", self.serve(good, ["壞檔名.csv"]))
        self.assertIn("壞檔名.csv", self.serve({}, ["壞檔名.csv"]))

    def test_failed_download_is_reported(self):
        self.assertIn("讀取失敗", self.serve({"S_甲_上市_全部產業_114.csv": None}))
        self.assertEqual(self.page.locator("#grid tbody tr").count(), 0)

    def test_repeated_company_is_kept_once_and_counted(self):
        # The same code in the other market is a different row, not a repeat.
        text = self.HEAD + "值\n水泥,1101,台泥,5\n"
        status = self.serve({"S_甲_上市_全部產業_114.csv": text, "S_甲_上市_水泥_114.csv": text,
                             "S_甲_上櫃_全部產業_114.csv": text})
        self.assertIn("已略過 1 筆重複公司", status)
        self.assertEqual([r[0] for r in self.all_rows()], ["上市", "上櫃"])

    def test_newest_year_opens_and_utf8_files_are_readable(self):
        row = lambda name: (self.HEAD + f"值\n水泥,1101,{name},5\n")
        self.serve({"S_甲_上市_全部產業_99.csv": row("舊"),
                    "S_甲_上市_全部產業_115.csv": row("新").encode("utf-8-sig"),
                    "S_甲_上市_全部產業_114.csv": row("中")})
        self.assertEqual(self.page.locator("#year option").all_inner_texts(), ["115", "114", "99"])
        self.assertEqual([r[3] for r in self.all_rows()], ["新"])

    def test_default_sort_uses_the_newest_year_wherever_its_column_is(self):
        head = self.HEAD + "資訊-員工薪資-中位數(仟元/人)-113年,資訊-員工薪資-中位數(仟元/人)-114年\n"
        self.serve({"S_甲_上市_全部產業_114.csv": head + "a,1,A,9,1\na,2,B,1,9\n"})
        self.assertEqual([r[3] for r in self.all_rows()], ["B", "A"])

    def test_unknown_column_shows_its_original_name(self):
        self.serve({"S_甲_上市_全部產業_114.csv": self.HEAD + "營收-114年度(仟元)\na,1,A,9\n"})
        self.assertEqual(self.page.locator("#grid thead th[title]").last.inner_text(), "營收-114年度(仟元)")

    def test_long_text_opens_from_anywhere_in_the_cell(self):
        cell = self.page.locator("td.long:has(button)").first
        cell.scroll_into_view_if_needed()
        cell.click(position={"x": 3, "y": 3})
        self.assertEqual(cell.locator("button").get_attribute("aria-expanded"), "true")
        cell.locator("button").click()
        self.assertEqual(cell.locator("button").get_attribute("aria-expanded"), "false")


if __name__ == "__main__":
    unittest.main()
