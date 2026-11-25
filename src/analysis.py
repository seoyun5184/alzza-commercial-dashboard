from collections import Counter
import json
import math
import re

import geopandas as gpd
import pandas as pd
from pyproj import Transformer

from .collect import ROOT, SOURCES, get_source

FIELDS = json.loads((ROOT / "config/field_mapping.json").read_text(encoding="utf-8"))
INDUSTRIES = json.loads((ROOT / "config/industry_mapping.json").read_text(encoding="utf-8"))
CLASSIFY = {raw: category for category, names in INDUSTRIES.items() for raw in names}
NAME = re.compile(r"평택시\s+([가-힣0-9]+[읍면동])(?=\s|$)")
PRIORITY = {"죽백동", "비전동", "용이동", "동삭동", "고덕동", "소사동", "도일동", "세교동", "지제동"}


def standardize():
    records, sources, duplicates = [], [], 0
    for key, source in SOURCES.items():
        rows, meta = get_source(key)
        if not rows:
            sources.append(dict(key=key, count=None, **source))
            continue
        kind = source["type"]
        observed = max((str(row.get("데이터갱신시점") or "")[:10].replace("-", "")[:8]
                        for row in rows), default="")
        if len(observed) == 8 and observed.isdigit():
            observed = f"{observed[:4]}-{observed[4:6]}-{observed[6:8]}"
        sources.append(dict(key=key, **source, count=len(rows), collected=meta.get("collected", ""),
                            basis=meta.get("basis", ""), updated=meta.get("updated") or observed,
                            method=meta.get("method", "로컬 파일")))
        seen = set()
        converter = Transformer.from_crs(source["crs"], 4326, always_xy=True) if source.get("crs") else None
        analysis = Transformer.from_crs(4326, 5179, always_xy=True)
        for raw in sorted(rows, key=lambda r: str(r.get("최종수정시점") or r.get("데이터갱신시점") or ""), reverse=True):
            row = {name: str(raw.get(field) or "").strip() for name, field in FIELDS[kind].items()}
            original_id = row["id"]
            identifier = original_id or (row["name"], row["road"], row["lot"], row.get("opened"), row["original"])
            if identifier in seen:
                duplicates += 1
                continue
            seen.add(identifier)
            row["id"] = f"{key}:{original_id}" if original_id else f"{key}:unregistered:{len(records)}"
            row["license_id"] = original_id if kind == "license" and key != "broker" else ""
            row["registration_id"] = original_id if key == "broker" else ""
            row["source"], row["basis"], row["collected"] = key, meta.get("basis", ""), meta.get("collected", "")
            row["sido"], row["city"] = "경기도", "평택시"
            group = source.get("group", row.get("group", "기타"))
            row["large"] = row.get("large") or ("부동산" if key == "broker" else "음식")
            row["group"] = group
            row["category"] = CLASSIFY.get(row["original"]) or (
                "기타 음식점" if key == "general" else "기타 휴게음식점" if key == "cafe" else
                group if kind == "license" else row["original"] or "미분류")
            status = row.get("status", "")
            row["status"] = ("영업" if status in {"영업/정상", "영업", "정상"} or kind == "store" else
                             "폐업" if status == "폐업" else status or "미확인")
            for field in ("opened", "closed"):
                value = pd.to_datetime(row.get(field), errors="coerce")
                row[field] = "" if pd.isna(value) else value.strftime("%Y-%m-%d")
            match = NAME.search(row["lot"]) or NAME.search(row["road"])
            row["address_district"] = row.get("district") or (match[1] if match else "")
            row["district"], row["code"] = row["address_district"], row.get("code", "")
            row["crs"] = f"EPSG:{source['crs']}" if converter else ""
            row["lon"] = row["lat"] = row["x5179"] = row["y5179"] = None
            row["coord_quality"] = "좌표 누락"
            if row["x"] or row["y"]:
                row["coord_quality"] = "원본 좌표계 미확인" if not converter else "좌표 오류"
                try:
                    if converter:
                        lon, lat = converter.transform(float(row["x"]), float(row["y"]))
                        if math.isfinite(lon + lat) and 124 < lon < 132 and 33 < lat < 39:
                            row["lon"], row["lat"] = round(lon, 7), round(lat, 7)
                            row["x5179"], row["y5179"] = analysis.transform(lon, lat)
                            row["coord_quality"] = "경계 미검증"
                except (ValueError, OverflowError):
                    pass
            records.append(row)
    return records, sources, duplicates


def spatial(rows):
    path = next((p for p in sorted((ROOT / "data/boundaries").glob("*"))
                 if p.suffix.lower() in {".gpkg", ".shp", ".geojson"}), None)
    by_point = [r for r in rows if r["lon"] is not None]
    points = gpd.GeoDataFrame(by_point, geometry=gpd.points_from_xy(
        [r["x5179"] for r in by_point], [r["y5179"] for r in by_point], crs=5179))
    if path is None:
        return points, None, None, {}
    boundary = gpd.read_file(path)
    code, name = next(((a, b) for a, b in (("EMD_CD", "EMD_KOR_NM"), ("emd_cd", "emd_kor_nm"),
                                            ("code", "district")) if a in boundary and b in boundary), (None, None))
    if not boundary.crs or not code:
        raise ValueError("법정동 경계 CRS 또는 법정동 코드·명칭 필드 확인 필요")
    boundary = boundary.rename(columns={code: "code", name: "district"})
    boundary["code"] = boundary["code"].astype(str).str.strip()
    boundary = boundary[boundary["code"].str.fullmatch(r"41220\d{3}(?:00)?")][["code", "district", "geometry"]].copy()
    if boundary.empty or not PRIORITY <= set(boundary.district):
        raise ValueError("평택시 법정동 경계 범위를 검증하지 못했습니다")
    boundary["code"] = boundary["code"].str.pad(10, side="right", fillchar="0")
    boundary = boundary.to_crs(5179)
    if not boundary.is_valid.all() or boundary.is_empty.any():
        raise ValueError("법정동 경계에 유효하지 않은 도형이 있습니다")
    boundary = boundary.dissolve(by=["code", "district"], as_index=False)
    boundary["area_km2"] = boundary.area / 1_000_000
    hit = gpd.sjoin(points[["geometry"]], boundary, how="left", predicate="within")
    groups = {i: group for i, group in hit.groupby(level=0)}
    lookup = dict(zip(boundary.district, boundary.code))
    for row in rows:
        row["code"] = row["code"] or lookup.get(row["district"], "")
    for i, row in enumerate(by_point):
        matches = groups[i]
        if len(matches) > 1:
            row["coord_quality"] = "경계 중복"
        elif pd.isna(matches.iloc[0]["district"]):
            row["coord_quality"] = "평택 경계 외부 또는 경계선"
        else:
            feature = matches.iloc[0]
            row["district"], row["code"] = feature["district"], feature["code"]
            row["coord_quality"] = "주소 불일치" if row["address_district"] and row["address_district"] != row["district"] else "정상"
    for key in ("district", "code", "coord_quality"):
        points[key] = [row[key] for row in by_point]
    areas = dict(zip(boundary.district, boundary.area_km2))
    web = boundary.to_crs(4326).copy()
    web.geometry = web.geometry.simplify(.00006, preserve_topology=True)
    return points, boundary, json.loads(web.to_json(drop_id=True)), areas


def counts(rows):
    return dict(Counter(row["category"] for row in rows if row["status"] == "영업").most_common())
