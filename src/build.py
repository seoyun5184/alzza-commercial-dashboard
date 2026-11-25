from collections import Counter
import csv
import html
import io
import json
import logging
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from plotly.offline import get_plotlyjs

from .analysis import counts, spatial, standardize
from .collect import ROOT, now, write

PUBLIC = ("name", "district", "code", "road", "lot", "large", "group", "category", "original",
          "status", "opened", "closed", "lon", "lat", "source", "coord_quality")
LABELS = dict(zip(
    ("id",) + PUBLIC + ("address_district", "license_id", "registration_id", "sido", "city", "area", "x", "y",
              "crs", "x5179", "y5179", "basis", "collected", "updated"),
    ("사업장 고유번호", "사업장명", "법정읍면동", "법정동코드", "도로명주소", "지번주소", "대분류", "중분류",
     "소분류", "원본 업종", "영업상태", "인허가일자", "폐업일자", "경도", "위도", "출처", "좌표검증",
     "주소상 읍면동", "인허가 관리번호", "중개사무소 등록번호", "시도", "시군구", "사업장면적",
     "원본 X", "원본 Y", "원본 좌표계", "분석 X", "분석 Y", "자료 기준일", "수집일", "기관 레코드 갱신일")))
STEM = "평택시_전체상권정보"
PERSONAL_CONTACT = re.compile(r"(?:\b01[016789][- .]?\d{3,4}[- .]?\d{4}\b)|(?:[\w.+-]+@[\w.-]+\.[A-Za-z]{2,})")


def web_row(row):
    return [PERSONAL_CONTACT.sub("", row[key]) if key in {"name", "road", "lot"} else row.get(key, "")
            for key in PUBLIC]


def csv_safe(value):
    return "'" + value if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")) else value


def csv_file(path, rows, columns):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(LABELS.get(key, key) for key in columns)
    writer.writerows([csv_safe(row.get(key)) for key in columns] for row in rows)
    write(path, stream.getvalue().encode("utf-8-sig"))


def excel(path, rows, sources):
    book = Workbook()
    sheet = book.active
    sheet.title = "사업장"
    columns = list(LABELS)
    sheet.append([LABELS[key] for key in columns])
    for row in rows:
        sheet.append([csv_safe(row.get(key)) for key in columns])
    meta = book.create_sheet("자료 출처")
    meta.append(["자료", "평택 원본 건수", "기준일", "수집일", "기관 갱신일", "출처"])
    for source in sources:
        meta.append([source.get(key) for key in ("name", "count", "basis", "collected", "updated", "page")])
    for tab in book:
        tab.freeze_panes = "A2"
        tab.auto_filter.ref = tab.dimensions
        for cell in tab[1]:
            cell.fill = PatternFill("solid", fgColor="17243E")
            cell.font = Font(color="FFFFFF", bold=True)
            tab.column_dimensions[get_column_letter(cell.column)].width = (
                55 if "주소" in str(cell.value) or cell.value == "출처" else 24)
    book.save(path)
    reloaded = load_workbook(path, read_only=True)
    try:
        if reloaded["사업장"].max_row != len(rows) + 1:
            raise ValueError("Excel 행 수 검증 실패")
    finally:
        reloaded.close()


def region_stats(rows, areas, codes):
    categories = sorted({r["category"] for r in rows})
    districts = sorted(set(areas) | {r["district"] or "미분류" for r in rows})
    counter = Counter((r["district"] or "미분류", r["category"]) for r in rows if r["status"] == "영업")
    stats = []
    for name in districts:
        industry = {category: counter[name, category] for category in categories}
        total = sum(industry.values())
        area = areas.get(name)
        stats.append(dict(district=name, code=codes.get(name, ""), 영업사업장=total, 면적_km2=area,
                          영업사업장_km2=round(total / area, 2) if area else None, **industry))
    return sorted(stats, key=lambda row: -row["영업사업장"]), categories


def snapshot_comparison(rows):
    file = ROOT / "data/processed/previous.json"
    current = {r["id"]: r["status"] for r in rows}
    previous = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    comparison = ({"추가 ID": len(current.keys() - previous.keys()),
                   "제외 ID": len(previous.keys() - current.keys()),
                   "상태 변경": sum(previous[k] != current[k] for k in previous.keys() & current.keys())}
                  if previous else None)
    return current, comparison


def chart_assets(stage, stats, summary, licenses, end_date):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib import font_manager

    font = next((name for name in ("Malgun Gothic", "Noto Sans CJK KR", "NanumGothic")
                 if any(name == f.name for f in font_manager.fontManager.ttflist)), None)
    if not font:
        return
    plt.rcParams.update({"font.family": font, "axes.unicode_minus": False})
    names = [row["district"] for row in stats[:10]][::-1]
    values = [row["영업사업장"] for row in stats[:10]][::-1]
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    ax.barh(names, values, color="#6554C0")
    ax.set(xlabel="영업 인허가 (건)", title="평택시 법정 읍면동별 영업 현황")
    ax.bar_label(ax.containers[0], padding=4)
    ax.margins(x=.15)
    fig.savefig(stage / "지역별_영업현황.png", dpi=150)
    plt.close(fig)
    if licenses and end_date:
        months = pd.period_range(end=pd.Period(end_date, freq="M"), periods=12, freq="M").astype(str)
        events = {field: Counter(r[field][:7] for r in licenses if r[field] and r[field] <= end_date)
                  for field in ("opened", "closed")}
        fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
        ax.plot(months, [events["opened"][month] for month in months], label="신규 인허가", color="#168048", marker="o")
        ax.plot(months, [events["closed"][month] for month in months], label="폐업", color="#bd2838", marker="o", linestyle="--")
        ax.set(title=f"평택시 월별 신규 인허가·폐업 · {end_date}까지의 기록", ylabel="이벤트 (건)")
        ax.tick_params(axis="x", labelrotation=35)
        ax.legend()
        fig.savefig(stage / "월별_개업폐업.png", dpi=150)
        plt.close(fig)
    fig, ax = plt.subplots(figsize=(12, 6.3), facecolor="#17243e")
    ax.set_axis_off()
    fig.text(.09, .78, "ALZZA AI", fontsize=22, color="#a9a1f5", weight="bold")
    fig.text(.09, .60, "평택시 상권 빅데이터 분석", fontsize=31, color="white", weight="bold")
    fig.text(.09, .37, f"영업 사업장 {summary.get('영업', 0):,}건", fontsize=24, color="#77e0cc")
    fig.text(.09, .19, f"행정안전부 지방행정 인허가 · 대시보드 생성 {now()[:10]}", fontsize=13, color="white")
    fig.savefig(stage / "블로그_대표이미지.png", dpi=140, facecolor=fig.get_facecolor())
    plt.close(fig)


def dashboard(payload):
    template = (ROOT / "assets/dashboard.html").read_text(encoding="utf-8")
    javascript = (ROOT / "assets/dashboard.js").read_text(encoding="utf-8")
    style = (ROOT / "assets/dashboard.css").read_text(encoding="utf-8")
    vendors = ""
    for path in sorted((ROOT / "assets/vendor").glob("*")):
        if path.suffix not in {".css", ".js"}:
            continue
        tag = "style" if path.suffix == ".css" else "script"
        vendors += f"<{tag}>" + path.read_text(encoding="utf-8") + f"</{tag}>\n"
    data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    return (template.replace("{{CSS}}", style).replace("{{VENDORS}}", vendors)
            .replace("{{PLOTLY}}", get_plotlyjs().replace("</script", "<\\/script"))
            .replace("{{JS}}", javascript).replace("{{DATA}}", data))


def build():
    rows, sources, duplicates = standardize()
    licenses = [r for r in rows if r["source"] != "stores"]
    primary = licenses or rows
    if not primary:
        raise ValueError("수집하거나 가져온 평택시 사업장 자료가 없습니다")
    points, borders, geojson, areas = spatial(rows)
    codes = dict(zip(borders.district, borders.code)) if borders is not None else {}
    stats, categories = region_stats(primary, areas, codes)
    status = dict(Counter(r["status"] for r in primary))
    quality = dict(Counter(r["coord_quality"] for r in primary))
    if sum(row["영업사업장"] for row in stats) != status.get("영업", 0):
        raise ValueError("지역별 집계 합계 불일치")
    if sum(counts(primary).values()) != status.get("영업", 0):
        raise ValueError("업종별 집계 합계 불일치")
    target = [r for r in rows if "알짜공인중개사" in r["name"].replace(" ", "")]
    address = [r for r in rows if "비전2로317" in r["road"].replace(" ", "")]
    current, change = snapshot_comparison(rows)
    generated = now()
    attempt_path = ROOT / "logs/collection.json"
    attempt = json.loads(attempt_path.read_text(encoding="utf-8")) if attempt_path.exists() else {}
    supplemental = [r for r in rows if r["source"] == "stores"]
    comparison_totals = {"인허가 현황 영업 건수": sum(r["status"] == "영업" for r in licenses),
                         "공단 상가 스냅샷 건수": len(supplemental)} if supplemental and licenses else None
    payload = dict(updated=generated, sources=sources, quality=quality, duplicates=duplicates,
                   status=status, categories=categories, areas=areas, geojson=geojson,
                   search={"사무소명 검색": len(target), "비전2로 317 검색": len(address)},
                   comparison=change, attempt=attempt, boundary_source=(
                       "국가공간정보포털(V-World) 2023-07-29 배포본 · kr-admin-geojson 가공"
                       if (ROOT / "data/boundaries/pyeongtaek.geojson").exists() else
                       "사용자 제공 법정동 경계" if borders is not None else "미확보"),
                   columns=list(PUBLIC), labels={key: LABELS[key] for key in PUBLIC},
                   rows=[web_row(row) for row in primary],
                   stores=[web_row(row) for row in supplemental] if licenses else [],
                   coverage_comparison=comparison_totals)
    # Publication is gated separately. Only the restricted field list enters either HTML.
    output = ROOT / "output"
    output.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=output) as directory:
        stage = Path(directory)
        for name in ("csv", "excel", "gpkg", "reports", "charts"):
            (stage / name).mkdir()
        csv_file(stage / "csv" / f"{STEM}.csv", rows, LABELS)
        csv_file(stage / "csv/평택시_법정동별_상권종합집계.csv", stats,
                 ["district", "code", "영업사업장", "면적_km2", "영업사업장_km2", *categories])
        for filename, records in (
            ("평택시_신규개업", [r for r in licenses if r["opened"]]),
            ("평택시_폐업현황", [r for r in licenses if r["closed"]]),
            ("평택시_좌표오류검토", [r for r in rows if r["coord_quality"] != "정상"]),
        ):
            csv_file(stage / "csv" / f"{filename}.csv", records, LABELS)
        excel(stage / "excel" / f"{STEM}.xlsx", rows, sources)
        with (stage / "csv" / f"{STEM}.csv").open(encoding="utf-8-sig", newline="") as handle:
            if sum(1 for _ in csv.reader(handle)) != len(rows) + 1:
                raise ValueError("CSV 행 수 검증 실패")
        for name, subset in ((STEM, points), ("평택시_일반음식점", points[points.source == "general"] if len(points) else points),
                             ("평택시_카페커피숍", points[points.category == "카페·커피숍"] if len(points) else points),
                             ("평택시_부동산중개업", points[points.source == "broker"] if len(points) else points)):
            if len(subset):
                gpkg_file(stage / "gpkg" / f"{name}.gpkg", subset)
        if len(points):
            reference = points[(points.source == "stores") & (points.category == "부동산중개업")]
            if len(reference):
                gpkg_file(stage / "gpkg/평택시_부동산중개업_공단참고.gpkg", reference)
        if borders is not None:
            frame = pd.DataFrame(stats).drop(columns=["district", "면적_km2"])
            frame = frame[frame.code != ""].drop_duplicates("code")
            gpkg_file(stage / "gpkg/평택시_법정동별_상권종합집계.gpkg", borders.merge(frame, on="code", how="left"))
        report_data = {key: payload[key] for key in ("updated", "sources", "quality", "status", "duplicates",
                                                      "search", "comparison", "attempt", "boundary_source",
                                                      "coverage_comparison")}
        write(stage / "reports/quality.json", json.dumps(report_data, ensure_ascii=False, indent=2))
        source_rows = "".join("<tr>" + "".join(f"<td>{html.escape(str(source.get(key) or '미확보'))}</td>"
                                               for key in ("name", "count", "basis", "updated", "collected", "method"))
                              + "</tr>" for source in sources)
        metrics = {**status, **quality, "중복 제거": duplicates, **payload["search"]}
        metric_rows = "".join(f"<li>{html.escape(name)} <strong>{value:,}건</strong></li>"
                              for name, value in metrics.items())
        boundary_label = html.escape(payload["boundary_source"])
        write(stage / "reports/데이터_품질검증보고서.html",
              '<!doctype html><html lang="ko"><meta charset="utf-8"><title>데이터 품질검증</title>'
              '<meta name="viewport" content="width=device-width,initial-scale=1">'
              '<style>body{font:16px system-ui;padding:3vw;color:#17243e;background:#f4f6fa}'
              '.table{overflow:auto}table{border-collapse:collapse;background:white}'
              'th,td{text-align:left;border:1px solid #dce2ee;padding:10px}'
              'th{background:#17243e;color:white}</style>'
              f"<h1>평택시 상권 데이터 품질검증</h1><p>생성 {html.escape(generated)}</p>"
              "<h2>자료별 평택시 수록 건수</h2><div class='table'><table><thead><tr>"
              "<th>자료</th><th>건수</th><th>기준일</th><th>기관 갱신</th><th>수집</th><th>방식</th>"
              f"</tr></thead><tbody>{source_rows}</tbody></table></div>"
              f"<h2>인허가 및 좌표 검증</h2><p>법정동 경계 {boundary_label}</p><ul>{metric_rows}</ul>"
              "<p>검색 결과는 수록 자료의 범위에 한정됩니다. 인허가와 공단 자료의 업종·기준일·집계 단위는 서로 다릅니다.</p></html>")
        latest = [source.get("basis") or source.get("updated") for source in sources
                  if source["type"] == "license" and source["count"] is not None]
        end_date = min((value for value in latest if value), default=generated[:10])
        chart_assets(stage / "charts", stats, status, licenses, end_date)
        best = stats[0]
        write(stage / "reports/네이버블로그_게시초안.md",
              f"# 평택시 상권 인허가 현황\n\n영업 기록 {status.get('영업', 0):,}건을 집계했습니다. "
              f"지역별로는 {best['district']}이 {best['영업사업장']:,}건으로 가장 많았습니다. "
              "정확한 수록 범위와 갱신일은 대시보드의 데이터 품질 메뉴에서 확인할 수 있습니다.\n\n"
              "법정 읍면동과 업종을 선택해 현황을 비교하고, 지도에서 점포를 찾아보세요. "
              "게시할 때 대표 이미지에 승인된 GitHub Pages 주소를 연결합니다.\n")
        page = dashboard(payload)
        for file in stage.glob("*/*"):
            write(output / file.parent.name / file.name, file.read_bytes())
        write(ROOT / "alzza.html", page)
        write(ROOT / "docs/alzza.html", page)
        if geojson:
            write(ROOT / "docs/data/pyeongtaek.geojson", json.dumps(geojson, ensure_ascii=False))
        write(ROOT / "data/processed/previous.json", json.dumps(current, ensure_ascii=False))
    logging.info("빌드 검증 완료. 영업 %d건, 전체 분석 %d건", status.get("영업", 0), len(primary))


def gpkg_file(path, frame):
    import pyogrio
    pyogrio.write_dataframe(frame, path, layer="commercial", driver="GPKG")
    info = pyogrio.read_info(path)
    if info["crs"] != "EPSG:5179" or info["features"] != len(frame):
        raise ValueError(f"GeoPackage 검증 실패: {path.name}")
