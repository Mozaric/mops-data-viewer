"""Scan data/ and write data/manifest.json, the file list read by the web page."""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def parse_name(filename):
    """Split source_doc_market_industry_year.csv; return None if it does not fit."""
    parts = Path(filename).stem.split("_")
    if len(parts) < 5 or not all(parts) or not parts[-1].isdigit():
        return None
    return {
        "file": filename,
        "source": parts[0],
        "doc": "_".join(parts[1:-3]),
        "market": parts[-3],
        "industry": parts[-2],
        "year": parts[-1],
    }


def build(data_dir):
    files, skipped = [], []
    for path in sorted(Path(data_dir).iterdir()):
        if path.name.startswith(".") or path.suffix.lower() != ".csv":
            continue
        info = parse_name(path.name)
        if info:
            files.append(info)
        else:
            skipped.append(path.name)
    return {"files": files, "skipped": skipped}


if __name__ == "__main__":
    manifest = build(DATA)
    (DATA / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for name in manifest["skipped"]:
        print(f"::warning::Skipped file with unexpected name: {ascii(name)}")
    print(f"Listed {len(manifest['files'])} files, skipped {len(manifest['skipped'])}")
