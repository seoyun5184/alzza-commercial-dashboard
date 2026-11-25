import csv
import io
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data/raw"
SOURCES = json.loads((ROOT / "config/sources.json").read_text(encoding="utf-8"))
KST = timezone(timedelta(hours=9))
ORG = "3910000"
CITY = "41220"


def now():
    return datetime.now(KST).isoformat(timespec="seconds")


def write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    from tempfile import NamedTemporaryFile
    with NamedTemporaryFile(dir=path.parent, delete=False) as file:
        file.write(content if isinstance(content, bytes) else content.encode("utf-8"))
    temporary = Path(file.name)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def request(url, data=None, **headers):
    for attempt in range(3):
        try:
            req = Request(url, data=data, headers={"User-Agent": "Mozilla/5.0 ALZZA", **headers})
            with urlopen(req, timeout=90) as response:
                return response.read()
        except HTTPError as error:
            if error.code not in {408, 429, 500, 502, 503, 504} or attempt == 2:
                raise RuntimeError(f"HTTP {error.code}") from None
            delay = error.headers.get("Retry-After", "")
            time.sleep(min(60, int(delay)) if delay.isdigit() else 2 ** attempt)
        except (URLError, TimeoutError):
            if attempt == 2:
                raise RuntimeError("네트워크 연결 실패") from None
            time.sleep(2 ** attempt)


def decode(content):
    for encoding in ("utf-8-sig", "cp949", "euc-kr"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("지원하는 한글 인코딩으로 읽을 수 없습니다")


def table(content, suffix=".csv"):
    if suffix == ".zip" or content.startswith(b"PK") and suffix != ".xlsx":
        with ZipFile(io.BytesIO(content)) as archive:
            files = [name for name in archive.namelist() if name.lower().endswith((".csv", ".xlsx"))]
            gyeonggi = [name for name in files if "경기" in name]
            if gyeonggi:
                files = gyeonggi
            if not files or sum(archive.getinfo(name).file_size for name in files) > 750_000_000:
                raise ValueError("ZIP 내 지원 자료를 확인할 수 없습니다")
            return [row for name in files for row in table(archive.read(name), Path(name).suffix.lower())]
    if suffix == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            rows = book.active.values
            headers = next(rows)
            return [{str(key): str(value) if value is not None else "" for key, value in zip(headers, row)}
                    for row in rows]
        finally:
            book.close()
    reader = csv.DictReader(io.StringIO(decode(content), newline=""))
    if not reader.fieldnames or len(reader.fieldnames) < 3:
        raise ValueError("올바른 CSV 머리글을 찾을 수 없습니다")
    return list(reader)


def valid_rows(rows, kind):
    keys = {"상가업소번호", "상호명", "시군구코드"} if kind == "store" else {
        "사업장명", "관리번호", "영업상태명"}
    if not rows or not keys <= rows[0].keys():
        raise ValueError("필수 원본 필드 또는 행 누락")
    if kind == "store":
        return [row for row in rows if str(row["시군구코드"]) == CITY]
    return [row for row in rows if row.get("개방자치단체코드") == ORG
            or not row.get("개방자치단체코드") and
            any("평택시 " in str(row.get(field, "")) for field in ("지번주소", "도로명주소"))]


def paginated(endpoint, params, item_key, row_limit, fields, envelope=None):
    page, total, records = 1, None, []
    while total is None or len(records) < total:
        query = urlencode(dict(params, pageNo=page, numOfRows=row_limit))
        payload = json.loads(request(endpoint + "?" + query))
        if envelope:
            payload = payload[envelope]
        if str(payload["header"]["resultCode"]) not in {"00", "0", "0000"}:
            raise ValueError("Open API 오류 응답")
        body = payload["body"]
        current_total = int(body["totalCount"])
        items = body.get("items") or []
        if item_key and isinstance(items, dict):
            items = items.get(item_key) or []
        if isinstance(items, dict):
            items = [items]
        if total not in (None, current_total) or not items or int(body.get("pageNo", page)) != page:
            raise ValueError("페이지 조회 중 전체 건수 변경 또는 누락")
        total = current_total
        records.extend({ko: row.get(en) for en, ko in fields.items()} for row in items)
        page += 1
        time.sleep(.15)
    id_column = next(iter(fields.values()))
    if len(records) != total or len({r[id_column] for r in records if r[id_column]}) != total:
        raise ValueError("API 페이지네이션 건수 또는 고유번호 불일치")
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=list(fields.values()))
    writer.writeheader()
    writer.writerows(records)
    return stream.getvalue().encode("utf-8-sig")


def sbiz_api(key):
    fields = {
        "bizesId": "상가업소번호", "bizesNm": "상호명", "signguCd": "시군구코드",
        "ldongCd": "법정동코드", "ldongNm": "법정동명", "lnoAdr": "지번주소", "rdnmAdr": "도로명주소",
        "indsLclsNm": "상권업종대분류명", "indsMclsNm": "상권업종중분류명",
        "indsSclsNm": "상권업종소분류명", "lon": "경도", "lat": "위도",
    }
    return paginated("https://apis.data.go.kr/B553077/api/open/sdsc2/storeListInDong",
                     dict(serviceKey=key, divId="signguCd", key=CITY, type="json"), None, 500, fields)


def regional_api(slug, key):
    fields = {
        "MNG_NO": "관리번호", "OPN_ATMY_GRP_CD": "개방자치단체코드", "BPLC_NM": "사업장명",
        "ROAD_NM_ADDR": "도로명주소", "LOTNO_ADDR": "지번주소", "BZSTAT_SE_NM": "업태구분명",
        "SALS_STTS_NM": "영업상태명", "LCPMT_YMD": "인허가일자", "CLSBIZ_YMD": "폐업일자",
        "LCTN_AREA": "소재지면적", "CRD_INFO_X": "좌표정보(X)", "CRD_INFO_Y": "좌표정보(Y)",
        "DAT_UPDT_PNT": "데이터갱신시점", "LAST_MDFCN_PNT": "최종수정시점",
    }
    return paginated(f"https://apis.data.go.kr/1741000/{slug}/info",
                     {"serviceKey": key, "returnType": "json", "cond[OPN_ATMY_GRP_CD::EQ]": ORG},
                     "item", 100, fields, "response")


def regional_file(slug):
    base = "https://file.localdata.go.kr/file/"
    return request(f"{base}download/{slug}/info?orgCode={ORG}", Referer=f"{base}{slug}/info")


def sbiz_file():
    root = "https://www.data.go.kr"
    page = SOURCES["stores"]["page"]
    catalog = json.loads(request(root + "/catalog/15083033/fileData.json"))
    date = re.search(r"(\d{4})(\d{2})(\d{2})$", catalog["alternateName"])
    if not date:
        raise ValueError("공단 파일 기준일을 확인할 수 없습니다")
    basis = "-".join(date.groups())
    meta_path = RAW / "stores.json"
    if meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        candidate = RAW / Path(meta.get("file", "")).name
        if meta.get("basis") == basis and candidate.is_file() and sha256(candidate.read_bytes()).hexdigest() == meta.get("sha256"):
            return meta
    match = re.search(r"fn_fileDataDown\('15083033', '([^']+)', '([^']*)','(\d+)', '(\d+)'\)",
                      request(page).decode("utf-8"))
    if not match:
        raise ValueError("공단 파일 다운로드 버튼을 확인할 수 없습니다")
    detail, attachment, number, _ = match.groups()
    form = urlencode(dict(publicDataPk="15083033", publicDataDetailPk=detail,
                          atchFileId=attachment, fileDetailSn=number, publicDataTyCode="PR0051")).encode()
    result = json.loads(request(root + "/tcs/dss/selectFileDataDownload.do", data=form, Referer=page,
                                **{"X-Requested-With": "XMLHttpRequest"}))
    query = urlencode(dict(atchFileId=result["atchFileId"], fileSn=result["fileDetailSn"]))
    content = request(root + "/cmm/cmm/fileDownload.do?" + query, Referer=page)
    with ZipFile(io.BytesIO(content)) as archive:
        names = [name for name in archive.namelist() if "_경기_" in name and name.endswith(".csv")]
        if len(names) != 1:
            raise ValueError("공식 ZIP 내 경기 CSV 파일을 확인할 수 없습니다")
        with archive.open(names[0]) as member:
            reader = csv.DictReader(io.TextIOWrapper(member, encoding="utf-8-sig", newline=""))
            stream = io.StringIO()
            writer = csv.DictWriter(stream, fieldnames=reader.fieldnames)
            writer.writeheader()
            writer.writerows(row for row in reader if row.get("시군구코드") == CITY)
    backup = ROOT / "data/history" / now()[:10] / f"stores_official_{basis}.zip"
    if not backup.exists():
        write(backup, content)
    return save_source("stores", stream.getvalue().encode("utf-8-sig"), ".csv", basis=basis,
                       updated=catalog.get("dateModified", ""), method="공식 분기 ZIP에서 경기 CSV 평택 행 추출")


def save_source(source, content, suffix, *, basis="", updated="", method=""):
    subset = valid_rows(table(content, suffix), SOURCES[source]["type"])
    if not subset:
        raise ValueError("평택시 자료 0건")
    digest = sha256(content).hexdigest()
    stamp = now()
    backup = ROOT / "data/history" / stamp[:10] / f"{source}_{digest[:16]}{suffix}"
    target = RAW / f"{source}{suffix}"
    if not backup.exists():
        write(backup, content)
    if not target.exists() or sha256(target.read_bytes()).hexdigest() != digest:
        write(target, content)
    metadata = dict(sha256=digest, collected=stamp, basis=basis, updated=updated,
                    method=method, count=len(subset), file=target.name)
    write(RAW / f"{source}.json", json.dumps(metadata, ensure_ascii=False))
    return metadata


def collect():
    failures = {}
    for source, info in SOURCES.items():
        try:
            if info.get("slug"):
                slug = info["slug"]
                key = os.getenv("LOCALDATA_API_KEY")
                if key:
                    try:
                        metadata = save_source(source, regional_api(slug, key), ".csv", method="공식 Open API")
                    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
                        logging.warning("%s API 실패 (%s), 지역 CSV 사용", source, type(error).__name__)
                        metadata = save_source(source, regional_file(slug), ".csv", method="공식 지역별 CSV")
                else:
                    metadata = save_source(source, regional_file(slug), ".csv", method="공식 지역별 CSV")
            elif source == "stores":
                key = os.getenv("SBIZ_API_KEY")
                if key:
                    try:
                        metadata = save_source(source, sbiz_api(key), ".csv", method="공식 Open API")
                    except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
                        logging.warning("상가정보 API 실패 (%s), 분기 파일 사용", type(error).__name__)
                        metadata = sbiz_file()
                else:
                    metadata = sbiz_file()
            else:
                continue
            logging.info("%s 평택시 %s 건 수집", source, metadata["count"])
        except (ValueError, RuntimeError, OSError, KeyError, TypeError) as error:
            logging.error("%s 수집 실패: %s", source, error)
            failures[source] = str(error)
    write(ROOT / "logs/collection.json", json.dumps({"attempt": now(), "failed": failures}, ensure_ascii=False))
    return failures


def get_source(source):
    sidecar = RAW / f"{source}.json"
    meta = json.loads(sidecar.read_text(encoding="utf-8")) if sidecar.exists() else {}
    candidate = RAW / Path(meta.get("file", "")).name
    for path in [candidate, *(RAW / f"{source}{ext}" for ext in (".csv", ".xlsx", ".zip"))]:
        if path.is_file():
            content = path.read_bytes()
            rows = table(content, path.suffix)
            if meta.get("sha256") and meta["sha256"] != sha256(content).hexdigest():
                meta = {}
            return valid_rows(rows, SOURCES[source]["type"]), meta
    return [], {}
