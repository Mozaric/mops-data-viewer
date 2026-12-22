import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from build_manifest import build


class ManifestTest(unittest.TestCase):
    def test_only_well_named_csv_files_reach_the_page(self):
        # A misnamed file has no document or year to select, so it must be
        # reported instead of silently vanishing.
        with tempfile.TemporaryDirectory() as tmp:
            for name in ["S_a_b_上市_全部產業_113.csv", "bad.csv", ".~lock.x.csv", "note.txt"]:
                Path(tmp, name).touch()
            result = build(tmp)
        self.assertEqual(result["skipped"], ["bad.csv"])
        self.assertEqual(len(result["files"]), 1)
        info = result["files"][0]
        self.assertEqual(
            (info["doc"], info["market"], info["industry"], info["year"]),
            ("a_b", "上市", "全部產業", "113"),
        )


if __name__ == "__main__":
    unittest.main()
