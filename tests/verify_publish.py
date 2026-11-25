"""Check the static payload before it is transferred to GitHub Pages."""
import json
from pathlib import Path
import re


def main():
    root = Path(__file__).resolve().parents[1]
    docs = root / "docs"
    public_files = {p.relative_to(docs).as_posix() for p in docs.rglob("*") if p.is_file()}
    allowed = {"index.html", "alzza.html", "data/pyeongtaek.geojson", "third-party-notices.txt"}
    assert {"index.html", "alzza.html"} <= public_files <= allowed, public_files - allowed
    page = (docs / "alzza.html").read_text(encoding="utf-8")
    match = re.search(r'<script id="data" type="application/json">(.*?)</script>', page)
    assert match, "대시보드 데이터 블록 없음"
    payload = json.loads(match.group(1))
    fields = {"name", "district", "code", "road", "lot", "large", "group", "category", "original",
              "status", "opened", "closed", "lon", "lat", "source", "coord_quality"}
    assert set(payload["columns"]) == fields, "공개용 필드 불일치"
    assert payload["rows"], "공개용 레코드 없음"
    contacts = re.compile(r"\b01[016789][- .]?\d{3,4}[- .]?\d{4}\b|[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
    private_sources = {"broker"}
    source_index = payload["columns"].index("source")
    for table in (payload["rows"], payload["stores"]):
        for row in table:
            assert len(row) == len(fields) and row[source_index] not in private_sources, "미승인 공개 레코드"
            assert not any(contacts.search(row[payload["columns"].index(field)]) for field in ("name", "lot", "road"))
    print(f"공개용 파일 {len(public_files)}개, 공개 레코드 {len(payload['rows']) + len(payload['stores']):,}건 검증")


if __name__ == "__main__":
    main()
