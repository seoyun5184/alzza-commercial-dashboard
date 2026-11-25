# ALZZA AI 평택시 상권 빅데이터 분석

평택시 지방행정 인허가와 공단 상가 스냅샷을 열람하는 정적 HTML 대시보드입니다. 파일을 직접 열면 데이터·그래프·법정동 경계·사업장 위치가 표시됩니다. OpenStreetMap 배경 타일에는 인터넷 연결이 필요합니다.

## Windows에서 사용

1. `alzza.html`을 브라우저로 열거나 프로젝트 폴더에서 `ALZZA_Data.exe`를 실행합니다.
2. 첫 실행 시 `실행파일/01_초기설치.bat`로 Python 3.12 가상환경을 설치합니다. 기존 QGIS 3.40의 Python에 필요한 GIS·Excel·그래프 패키지가 있으면 그 환경을 사용할 수 있습니다.
3. `02_데이터수집.bat`은 공식 자료를 다운로드하고 `03_대시보드생성.bat`은 기존 로컬 파일로 분석을 다시 실행합니다. `04_전체자동실행.bat`은 수집·검증·생성 후 브라우저를 엽니다. `05_대시보드열기.bat`은 저장된 대시보드를 엽니다.

실행 파일은 같은 폴더의 배치 파일과 설치된 Python/GIS 환경을 호출합니다. 명령줄에서는 `python main.py collect`, `python main.py build`, `python main.py all --strict`를 사용합니다. `--strict`는 원격 수집이 하나라도 실패하면 기존 대시보드를 유지합니다. 원본은 `data/raw/`에서 사용하며, 수집한 입력 사본은 KST 날짜와 해시를 기준으로 `data/history/`에 보존합니다. 로그는 `logs/alzza.log`와 `logs/collection.json`을 확인합니다.

## 자료와 기준

| 자료 | 갱신 및 기준 | 지역 필터 |
|---|---|---|
| [일반음식점](https://www.data.go.kr/data/15045016/fileData.do), [휴게음식점](https://www.data.go.kr/data/15006730/fileData.do), [제과점영업](https://www.data.go.kr/data/15155672/standard.do) | 공식 일간 인허가 자료. 파일 기준일 미공표 시 레코드 갱신일과 수집일 별도 표시 | 개방자치단체코드 `3910000` |
| [소상공인시장진흥공단 상가정보](https://www.data.go.kr/data/15083033/fileData.do) | 공식 분기 스냅샷. 초기 수집 기준 2026-09-30 | 시군구코드 `41220` |
| [경기부동산포털 중개사무소 현황](https://gris.gg.go.kr/reb/selectRebListView.do) | 등록원본은 현재 미확보. 공단의 부동산중개업 분류는 별도 화면에서 조회 | 제공기관 원본의 평택시 범위 |
| [법정 읍면동 경계](https://github.com/KnellBalm/kr-admin-geojson) | 국가공간정보포털(V-World) 2023-07-29 배포본을 외부 제공자가 간략화한 데이터 | 법정동코드 접두어 `41220` |

- [일반음식점 API](https://www.data.go.kr/data/15154916/openapi.do), [휴게음식점 API](https://www.data.go.kr/data/15154921/openapi.do), [제과점 API](https://www.data.go.kr/data/15155252/openapi.do)는 각각 활용 신청 후 발급받은 일반 인증키를 `LOCALDATA_API_KEY`로 설정합니다. [상가정보 API](https://www.data.go.kr/data/15012005/openapi.do)는 `SBIZ_API_KEY`를 사용합니다. `.env.example`을 `.env`로 복사해 값을 설정하면 됩니다. 키가 없거나 API가 실패하면 공식 파일을 사용합니다.
- 수동 다운로드는 `data/raw/general.csv`, `cafe.csv`, `bakery.csv`, `stores.csv`, `broker.csv`에 넣습니다. 같은 파일명으로 XLSX 또는 CSV·XLSX가 들어 있는 ZIP도 지원합니다. 필드는 `config/field_mapping.json`을 따릅니다. 중개업 원본의 등록번호는 `관리번호`에, 공식 영업상태는 `영업상태명`에 매핑합니다. 원본 CRS를 확인하면 `config/sources.json`에 입력할 수 있습니다.
- 경계 입력은 `data/boundaries/`에 SHP·GPKG·GeoJSON 하나를 두는 방식입니다. SHP에는 DBF·SHX·PRJ 등 동반 파일을 둡니다. 입력에는 CRS와 법정동 필드 `EMD_CD`·`EMD_KOR_NM` 또는 `code`·`district`가 필요합니다. 초기 경계는 37개 지역의 2023년 간략화 자료이므로 경계 인접 입지는 최신 원본 경계로 재확인할 수 있습니다.
- 인허가 수와 공단 상가 수는 자료별로 집계합니다. 동일 장소의 여러 인허가는 관리번호가 다르면 보존합니다. 일반·휴게업의 커피숍·까페·다방 등은 `config/industry_mapping.json`에 따라 카페·커피숍으로 분류합니다. 업종별 분모는 각 분석 자료에서 영업으로 분류된 전체 레코드입니다.
- TM 인허가 좌표는 명세의 EPSG:5174에서 EPSG:5179 및 WGS84로 변환합니다. 공간조인 결과가 한 곳이면 그 법정동을 사용합니다. 좌표 누락·경계 외부·중복은 주소·원본 법정동 값으로 대체하고 좌표 검토 파일에 표시합니다. 반경은 지구 평균 반지름을 사용한 대권거리이며 검증된 위치가 있는 필터 결과에 적용합니다.
- 밀집도는 영업 건수/km²입니다. 전월·전년 비교는 최근 완전월의 인허가·폐업 순증감 차이입니다. 인구·아파트 세대당 지표는 같은 기준의 법정동 분모가 확보될 때까지 미확보입니다.

## 산출물

- `alzza.html` 및 `docs/alzza.html`은 동일한 대시보드입니다. `docs/index.html`에서 바로 연결됩니다.
- `output/csv/`에는 전체 사업장·법정동 집계·인허가일 기록·폐업일 기록·좌표 검토 CSV가 있습니다. 전체 사업장 파일에서는 `출처` 열로 인허가와 공단을 구분합니다.
- `output/excel/`에는 전체 표와 출처 시트가 있습니다. `output/gpkg/`의 EPSG:5179 레이어는 QGIS에서 열 수 있습니다. 지오메트리가 검증되지 않은 행은 CSV에서 별도로 확인할 수 있고, 전체 포인트 GPKG에는 변환 가능한 점과 좌표검증 상태가 포함됩니다.
- `output/reports/`에는 품질검증보고서, 검증 화면, 네이버 블로그 초안이 있습니다. `output/charts/`에는 블로그 대표 이미지와 지역별 현황 PNG가 있습니다.

## GitHub Pages와 네이버 블로그

예정 저장소는 `seoyun5184/alzza-commercial-dashboard`입니다. 공개 승인과 저장소 생성이 끝나면 GitHub의 **Settings → Pages → Source**를 **GitHub Actions**로 설정합니다. **Settings → Secrets and variables → Actions**에서 저장소 변수 `ALZZA_PUBLISH_APPROVED=true`를 설정하고, 인증 API를 사용할 때 각 키를 Repository secrets에 추가합니다. **Actions → Refresh and deploy ALZZA dashboard → Run workflow**에서 `snapshot`을 선택하면 검증한 `docs/` 파일을 배포하고, `refresh`를 선택하면 수집부터 다시 실행합니다.

스케줄은 UTC 23:00, 한국시간 오전 8시입니다. 실행이 지연될 수 있습니다. 수집·검증·빌드가 끝난 경우에만 Pages에 업로드합니다. 이 저장소에는 `docs/`, 소스, 구성, 가이드, 워크플로만 올리면 됩니다. `.env`, 비공개 원본, 사무소 내부자료, Python 바이너리 및 로컬 결과는 제외합니다. 업로드 전 사무소 정보·항목별 이용조건·경계 출처를 확인하세요.

배포를 마치면 예상 주소는 `https://seoyun5184.github.io/alzza-commercial-dashboard/alzza.html`입니다. 네이버 블로그에서는 `output/charts/블로그_대표이미지.png`에 검증된 공개 URL을 연결하고 `output/reports/네이버블로그_게시초안.md`를 사용합니다. QR코드는 주소가 실제로 응답한 후 생성할 수 있습니다.

## 테스트

`python -m unittest discover -s tests`로 페이지 반복·누락 검증을 확인합니다. Playwright가 설치된 환경에서 `node tests/browser.cjs`를 실행하면 Windows Chrome으로 오프라인 로컬 파일, KPI 원본 대조, 검색, 지도, 반경, 다운로드·모바일 화면을 검증합니다. 브라우저 실행 파일을 지정하려면 `ALZZA_BROWSER`를 설정합니다.

Leaflet 1.9.4, Leaflet.markercluster 1.5.3, Plotly.js는 각 프로젝트의 라이선스에 따라 배포됩니다. 공공데이터의 권리는 각 제공기관의 이용조건을 따릅니다.
