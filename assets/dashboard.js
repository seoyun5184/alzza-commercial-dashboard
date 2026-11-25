"use strict";
const $ = id => document.getElementById(id);
const D = JSON.parse($("data").textContent);
const unpack = records => records.map(values => Object.fromEntries(D.columns.map((key, i) => [key, values[i]])));
const primary = unpack(D.rows), supplemental = unpack(D.stores || []);
let rows = primary;
const colors = ["#6554c0","#258e7b","#306ab5","#c57339","#a74775","#679245","#5e5ea0","#368da3","#94613e","#667085"];
const fmt = value => new Intl.NumberFormat("ko-KR").format(value);
const districtOf = row => row.district || "미분류";
const normalize = value => String(value ?? "").toLowerCase().replace(/\s+/g, "");
const countBy = (items, key) => {
  const result = new Map();
  for (const item of items) {
    const k = key(item);
    result.set(k, (result.get(k) || 0) + 1);
  }
  return result;
};
function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function options(id, values) {
  for (const value of values) {
    const option = node("option", value);
    option.value = value;
    $(id).append(option);
  }
}
let categories, districts;
function populateFilters() {
  categories = [...new Set(rows.map(r => r.category))].sort((a,b) => a.localeCompare(b,"ko"));
  const groups = [...new Set(rows.map(r => r.group))].filter(k => !categories.includes(k));
  districts = [...new Set([...Object.keys(D.areas), ...rows.map(districtOf)])].sort((a,b) => a.localeCompare(b,"ko"));
  const values = {district:districts, category:[...groups,...categories], status:[...new Set(rows.map(r=>r.status))]};
  for (const [id, names] of Object.entries(values)) {
    $(id).length = 1;
    options(id,names);
  }
}
if (supplemental.length) {
  const option = node("option","공단 상가 스냅샷");
  option.value = "stores";
  $("dataset").append(option);
}
if (primary.every(row => row.source === "stores")) $("dataset").options[0].textContent = "공단 상가 스냅샷";
populateFilters();
const available = D.sources.filter(source => source.count != null);
const licenseSources = available.filter(source => source.type === "license");
const anchorDate = licenseSources.map(source => source.basis || source.updated).filter(Boolean).sort().at(0)
  || D.updated.slice(0,10);
function monthShift(month, offset) {
  const [year, number] = month.split("-").map(Number);
  return new Date(Date.UTC(year, number - 1 + offset, 1)).toISOString().slice(0,7);
}
const end = anchorDate.slice(0,7);
let filtered = [], page = 0, map, polygons, markers, circle, debounce;
const pageSize = 20;
const palette = category => colors[Math.max(0, categories.indexOf(category)) % colors.length];
const filterKeys = ["district","category","status","period","name","address"];

function chart(id, traces, config = {}) {
  const target = $(id);
  let download = $(id+"-csv");
  if (!download) {
    download = node("button","그래프 데이터 CSV","secondary graph-export");
    download.id = id+"-csv";
    download.type = "button";
    target.after(download);
  }
  download.hidden = !traces.length;
  download.onclick = () => {
    const entries = [];
    for (const trace of traces) {
      if (trace.type === "heatmap") {
        trace.y.forEach((y,i)=>trace.x.forEach((x,j)=>entries.push([trace.type,x,y,trace.z[i][j]])));
      } else if (trace.labels) {
        trace.labels.forEach((label,i)=>entries.push([trace.type,label,trace.parents?.[i]||"",trace.values[i]]));
      } else if (trace.orientation === "h") {
        trace.y.forEach((label,i)=>entries.push([trace.name||trace.type,label,"",trace.x[i]]));
      } else {
        trace.x.forEach((label,i)=>entries.push([trace.name||trace.type,label,"",trace.y[i]]));
      }
    }
    exportCsv("ALZZA_"+id+".csv",["계열","구분","지역·상위 분류","값"],entries);
  };
  if (!traces.length || !window.Plotly) {
    if (window.Plotly && target.data) Plotly.purge(target);
    target.replaceChildren(node("p","선택 조건의 데이터 미확보","empty"));
    return;
  }
  if (!target.data) target.replaceChildren();
  Plotly.react(target, traces, {
    height: 320, margin: {l:58,r:26,t:18,b:53}, autosize:true, paper_bgcolor:"#fff", plot_bgcolor:"#fff",
    font:{family:"Malgun Gothic, system-ui, sans-serif",size:12,color:"#263653"},
    legend:{orientation:"h",y:-.2}, xaxis:{automargin:true,gridcolor:"#edf0f7"},
    yaxis:{automargin:true,gridcolor:"#edf0f7"}, ...config
  }, {responsive:true, displaylogo:false, toImageButtonOptions:{format:"png",filename:"ALZZA_"+id}});
}

function periodData(data) {
  const selected = Number($("period").value);
  const earliest = data.flatMap(r => [r.opened,r.closed]).filter(Boolean).sort().at(0);
  const start = selected ? monthShift(end, 1 - selected) : earliest?.slice(0,7) || end;
  const months = [];
  for (let month = start; month <= end; month = monthShift(month,1)) months.push(month);
  const valid = value => value && value >= start && value <= anchorDate;
  const openings = data.filter(r => valid(r.opened));
  const closings = data.filter(r => valid(r.closed));
  return {months, openings, closings};
}

function showMeta() {
  const known = available.map(s => s.basis).filter(Boolean);
  const coverage = available.map(s => s.name.replace("행정안전부 ","")).join(", ");
  for (const [key,value] of [["기준일",known.length === available.length ? [...new Set(known)].join(", ") : "일부 자료 기준일 미공표"],
                              ["대시보드 갱신",D.updated.slice(0,10)],
                              ["출처",coverage || "미확보"],
                              ["품질 상태",D.quality["좌표 누락"] || D.quality["주소 불일치"] || available.length < D.sources.length
                                ? "일부 미확보·검토 필요" : "기본 검증 완료"]]) {
    const div = node("div");
    div.append(node("dt",key),node("dd",value));
    $("metadata").append(div);
  }
  const panel = $("quality-body");
  panel.append(node("h3","수록 자료와 집계 범위"));
  const sourceList = node("ul");
  for (const source of D.sources) {
    const li = node("li");
    const link = node("a",source.name);
    link.href = source.page;
    li.append(link, document.createTextNode(source.count == null ? " · 미확보" :
      ` · 원본 ${fmt(source.count)}건 · 기준일 ${source.basis || "미공표"} · 레코드 최신 갱신 ${source.updated || "미확인"} · 수집 ${source.collected?.slice(0,10) || "미확인"} · ${source.method}`));
    sourceList.append(li);
  }
  panel.append(sourceList,node("p","공단 상가정보는 인허가 자료와 합산하지 않습니다. 인허가 자료가 없으면 공단 스냅샷으로 전환합니다.","note"),
    node("h3","법정동 경계"),node("p",D.boundary_source),
    node("p","소사벌·고덕신도시·브레인시티 생활권은 법정 읍면동 집계와 구분합니다. 공간조인 실패·좌표 누락의 경우 지번 또는 원본 법정동 값을 사용하며, 해당 값도 없으면 미분류로 표시합니다.","note"),
    node("h3","좌표 및 중복 검증"));
  for (const [key,value] of Object.entries({...D.quality,"중복 제거": D.duplicates})) panel.append(node("p",`${key} ${fmt(value)}건`));
  panel.append(node("h3","검증용 사업장 검색"));
  for (const [key,value] of Object.entries(D.search)) panel.append(node("p",`${key} ${fmt(value)}건`));
  if (D.coverage_comparison) {
    panel.append(node("h3","자료별 수록 건수"));
    for (const [key,value] of Object.entries(D.coverage_comparison)) panel.append(node("p",`${key} ${fmt(value)}건`));
    panel.append(node("p","업종·시점·집계 단위가 달라 건수 차이를 누락으로 해석할 수 없습니다.","note"));
  }
  if (D.comparison) {
    panel.append(node("h3","이전 빌드 대비 원본 레코드 변화"));
    for (const [key,value] of Object.entries(D.comparison)) panel.append(node("p",`${key} ${fmt(value)}건`));
  }
  if (D.attempt.attempt) {
    panel.append(node("h3","최근 다운로드"));
    panel.append(node("p",D.attempt.attempt.replace("T"," ")));
    for (const [key,value] of Object.entries(D.attempt.failed)) panel.append(node("p",`${key} · ${value}`));
  }
}

function setKpis(active, openings, closings) {
  const eventsAvailable = rows === primary && licenseSources.length;
  const isAvailable = category => category == null || rows.some(r => r.category === category || r.group === category);
  const values = [["영업 사업장",active.length],...["일반음식점","한식","중식","일식","카페·커피숍","부동산중개업"].map(key =>
      [key,isAvailable(key) ? active.filter(r => r.group === key || r.category === key).length : null]),
    ["신규 인허가",eventsAvailable ? openings.length : null],
    ["폐업",eventsAvailable ? closings.length : null],
    ["순증감",eventsAvailable ? openings.length - closings.length : null]];
  $("kpis").replaceChildren(...values.map(([label,value]) => {
    const signed = label === "순증감" && value !== null;
    const direction = signed && value !== 0 ? (value > 0 ? "↑ 증가" : "↓ 감소") : "";
    const card = node("div",undefined,"kpi");
    card.append(node("span",label),node("strong",value == null ? "미확보" :
      (signed && value > 0 ? "+" : "") + fmt(value),direction ? (value > 0 ? "pos" : "neg") : ""));
    if (direction) card.append(node("small",direction));
    return card;
  }));
}

function charts(active, event, scope) {
  const rank = [...countBy(active,districtOf)].sort((a,b) => b[1]-a[1]);
  const byCategory = [...countBy(active,r => r.category)].sort((a,b) => b[1]-a[1]);
  const mainCategories = byCategory.slice(0,8).map(item => item[0]);
  const loc = rank.slice(0,10).map(item => item[0]);
  const byPair = countBy(active,r => JSON.stringify([districtOf(r),r.category]));
  const pair = (d,c) => byPair.get(JSON.stringify([d,c])) || 0;
  const selected = ($("all-ranks").checked ? rank : rank.slice(0,10)).slice().reverse();
  chart("rank",selected.length ? [{type:"bar",orientation:"h",y:selected.map(x=>x[0]),x:selected.map(x=>x[1]),marker:{color:colors[0]},hovertemplate:"%{y} %{x:,}건<extra></extra>"}] : [],
    {height:Math.max(320,selected.length*21+76),xaxis:{title:"영업 사업장 (건)"}});
  const stack = mainCategories.map(c=>({type:"bar",name:c,x:loc,y:loc.map(d=>pair(d,c)),marker:{color:palette(c)}}));
  if (byCategory.length > mainCategories.length) {
    const other = byCategory.slice(mainCategories.length);
    stack.push({type:"bar",name:"나머지 업종",x:loc,y:loc.map(d=>other.reduce((sum,[c])=>sum+pair(d,c),0)),
      marker:{color:"#68758c"}});
  }
  chart("stack",stack,
    {barmode:"stack",yaxis:{title:"영업 사업장 (건)"},margin:{l:58,r:15,t:15,b:92}});
  chart("donut",byCategory.length ? [{type:"pie",hole:.59,labels:byCategory.map(x=>x[0]),values:byCategory.map(x=>x[1]),
    marker:{colors:byCategory.map(x=>palette(x[0]))},hovertemplate:"%{label} %{value:,}건 (%{percent})<extra></extra>",textinfo:"percent",sort:false}] : [],
    {margin:{l:10,r:10,t:10,b:32},legend:{orientation:"h",y:-.05}});
  const tree = new Map();
  for (const r of active) {
    const path = [r.large,r.group,r.category];
    for (let i=0;i<path.length;i++) {
      const key = JSON.stringify(path.slice(0,i+1));
      if (!tree.has(key)) tree.set(key,{key,label:path[i],parent:i ? JSON.stringify(path.slice(0,i)) : "",value:0});
      tree.get(key).value++;
    }
  }
  const t = [...tree.values()];
  chart("tree",t.length ? [{type:"treemap",ids:t.map(x=>x.key),labels:t.map(x=>x.label),parents:t.map(x=>x.parent),
    values:t.map(x=>x.value),branchvalues:"total",hovertemplate:"%{label} %{value:,}건<extra></extra>"}] : []);
  const density = $("density").value === "area";
  const heatDistricts = $("district").value ? [$("district").value] : districts;
  const heatCategories = $("category").value ? [...new Set(scope.map(r=>r.category))] :
    categories.length > 16 ? byCategory.slice(0,16).map(item=>item[0]) : categories;
  $("heat-note").textContent = !$("category").value && categories.length > 16 ?
    "영업 건수 상위 16개 세부 업종을 표시합니다. 다른 업종은 상단 업종 필터에서 선택하세요." : "";
  chart("heat",(!density || Object.keys(D.areas).length) && heatDistricts.length && heatCategories.length ? [{
    type:"heatmap", x:heatCategories, y:heatDistricts, z:heatDistricts.map(d=>heatCategories.map(c=>
      density ? (D.areas[d] ? +(pair(d,c)/D.areas[d]).toFixed(2) : null) : pair(d,c))),
    colorscale:[[0,"#f3f0ff"],[1,"#5342aa"]],hovertemplate:`%{y} · %{x}<br>%{z} ${density ? "건/km²" : "건"}<extra></extra>`
  }] : [],{height:Math.max(320,heatDistricts.length*19+120),margin:{l:75,r:25,t:15,b:120}});
  const opened = countBy(event.openings,r=>r.opened.slice(0,7));
  const closed = countBy(event.closings,r=>r.closed.slice(0,7));
  const line = (data,name,color,dash) => ({x:event.months,y:event.months.map(m=>data.get(m)||0),
    type:"scatter",mode:"lines+markers",name,line:{color,dash},hovertemplate:"%{x} %{y:,}건"});
  const datesAvailable = scope.some(r=>r.opened || r.closed);
  $("event-period").textContent = datesAvailable ? `${event.months[0]} ~ ${anchorDate} · 기준일 미공표 자료는 레코드 갱신일을 사용` : "";
  chart("trend",datesAvailable ? [line(opened,"신규 인허가","#168048","solid"),line(closed,"폐업","#bd2838","dot")] : [],
    {yaxis:{title:"이벤트 (건)"},margin:{l:58,r:15,t:15,b:70}});
  const previous = countBy(scope.filter(r=>r.opened && r.opened<=anchorDate),r=>r.opened.slice(0,7));
  const priorClosed = countBy(scope.filter(r=>r.closed && r.closed<=anchorDate),r=>r.closed.slice(0,7));
  const lastFull = monthShift(end,-1);
  const flow = m => (previous.get(m)||0) - (priorClosed.get(m)||0);
  const previousMonth = monthShift(lastFull,-1);
  const previousYear = monthShift(lastFull,-12);
  $("comparison").textContent = datesAvailable ?
    `${lastFull} 순증감 ${fmt(flow(lastFull))}건 · 전월 대비 ${fmt(flow(lastFull)-flow(previousMonth))}건 · 전년 동월 대비 ${fmt(flow(lastFull)-flow(previousYear))}건` : "";
  const plus = countBy(event.openings,districtOf), minus = countBy(event.closings,districtOf);
  const net = [...new Set([...plus.keys(),...minus.keys()])].map(d=>[d,(plus.get(d)||0)-(minus.get(d)||0)])
    .sort((a,b)=>a[1]-b[1]);
  chart("net",net.length ? [{type:"bar",orientation:"h",y:net.map(x=>x[0]),x:net.map(x=>x[1]),
    marker:{color:net.map(x=>x[1] < 0 ? "#bd2838" : "#168048")},
    hovertemplate:"%{y} · 순증감 %{x:+,}건<extra></extra>"}] : [],
    {height:Math.max(320,net.length*18+64),xaxis:{title:"신규 − 폐업 (건)"}});
}

function initMap() {
  if (!window.L) {
    $("map").append(node("p","지도 라이브러리 미확보","empty"));
    return;
  }
  map = L.map("map",{minZoom:7,maxZoom:19}).setView([37.01,127.03],11);
  if (navigator.onLine) L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution:"&copy; OpenStreetMap contributors",maxZoom:19
  }).addTo(map);
  if (D.geojson) {
    const bounds = L.geoJSON(D.geojson).getBounds();
    if (bounds.isValid()) map.fitBounds(bounds,{padding:[14,14]});
  }
  map.on("click",({latlng})=>{
    $("lat").value = latlng.lat.toFixed(7);
    $("lon").value = latlng.lng.toFixed(7);
    radius();
  });
}
const mapped = r => Number.isFinite(r.lat) && Number.isFinite(r.lon) &&
  !["평택 경계 외부 또는 경계선","경계 중복"].includes(r.coord_quality);
function popup(r) {
  const div = node("div",undefined,"map-popup");
  div.append(node("strong",r.name),node("p",[r.category,r.status].join(" · ")),node("p",r.road||r.lot));
  return div;
}
function updateMap(active) {
  if (!map) return;
  if (polygons) polygons.remove();
  if (markers) markers.remove();
  const mode = $("mapmode").value, metric = $("mapmetric").value;
  const metricTests = {general:r=>r.group==="일반음식점",coffee:r=>r.category==="카페·커피숍",
    broker:r=>r.category==="부동산중개업"};
  const selected = metricTests[metric] ? active.filter(metricTests[metric]) : active;
  const sourceAvailable = metricTests[metric] ? rows.some(metricTests[metric]) : true;
  const counts = countBy(selected,districtOf);
  const value = name => sourceAvailable ? (metric === "density" ?
    (D.areas[name] ? (counts.get(name)||0)/D.areas[name] : null) : counts.get(name)||0) : null;
  const max = Math.max(0,...Object.keys(D.areas).map(value));
  const points = filtered.filter(mapped);
  if (mode !== "points" && D.geojson) {
    const shades = ["#eeeafa","#ccc4ed","#a596dd","#7e6ccc","#5947ac"];
    polygons = L.geoJSON(D.geojson,{
      style: f => ({color:"#524a84",weight:1,fillColor:value(f.properties.district) == null ? "#e3e6eb" :
        shades[Math.min(4,Math.floor(5*(value(f.properties.district)||0)/(max||1)))],fillOpacity:.55}),
      onEachFeature: (f, layer) => {
        const name = f.properties.district, quantity = value(name);
        layer.bindTooltip(node("span",`${name} · ${quantity == null ? "미확보" : fmt(+quantity.toFixed(2))+" "+(metric==="density"?"건/km²":"건")}`));
      }
    }).addTo(map);
  }
  if (mode !== "boundary") {
    markers = L.markerClusterGroup ? L.markerClusterGroup({chunkedLoading:false}) : L.layerGroup();
    const list = points.map(r => L.marker([r.lat,r.lon],{
      icon:L.divIcon({className:"",html:`<span style="display:block;background:${palette(r.category)};border:1.5px solid white;border-radius:50%;width:11px;height:11px"></span>`,iconSize:[11,11]})
    }).bindPopup(()=>popup(r)));
    if (markers.addLayers) markers.addLayers(list);
    else for (const marker of list) markers.addLayer(marker);
    markers.addTo(map);
  }
  $("maplegend").textContent = !D.geojson ? `사업장 ${fmt(points.length)}개 · 법정동 경계 미확보` :
    `사업장 ${fmt(points.length)}개 · ${sourceAvailable ? "경계 색상 0–"+fmt(+max.toFixed(2))+(metric==="density"?"건/km²":"건") : "선택 지표 미확보"}`;
  if (circle) circle.bringToFront();
}

function radius() {
  const form = $("radius-form");
  if (!form.checkValidity()) return;
  const lat = +$("lat").value, lon = +$("lon").value, distance = +$("meters").value;
  const rad = degrees => degrees * Math.PI / 180;
  const included = filtered.filter(mapped).filter(r => {
    const a = Math.sin(rad(r.lat-lat)/2)**2 + Math.cos(rad(lat))*Math.cos(rad(r.lat))*Math.sin(rad(r.lon-lon)/2)**2;
    return 12742017.6 * Math.asin(Math.sqrt(Math.min(1,a))) <= distance;
  });
  $("radius-result").textContent = `${fmt(distance)}m 이내 ${fmt(included.length)}건` +
    [...countBy(included,r=>r.category)].sort((a,b)=>b[1]-a[1]).map(([c,n])=>` · ${c} ${fmt(n)}건`).join("");
  if (map) {
    if (circle) circle.remove();
    circle = L.circle([lat,lon],{radius:distance,color:colors[0],fillOpacity:.18}).addTo(map);
  }
}

function table() {
  const order = $("sort").value;
  const sorted = [...filtered].sort((a,b) => order === "name" ?
    a.name.localeCompare(b.name,"ko") : b[order].localeCompare(a[order]) || a.name.localeCompare(b.name,"ko"));
  const pages = Math.max(1,Math.ceil(sorted.length/pageSize));
  page = Math.min(page,pages-1);
  $("result-count").textContent = `검색 결과 ${fmt(sorted.length)}건`;
  $("page-number").textContent = `${page+1} / ${pages}`;
  $("prev").disabled = page === 0;
  $("next").disabled = page+1 >= pages;
  $("results").replaceChildren(...sorted.slice(page*pageSize,(page+1)*pageSize).map(r=>{
    const tr = node("tr"), name = node("td",r.name);
    name.append(node("small",r.road||r.lot));
    tr.append(name,...[districtOf(r),r.category,r.status,r.opened||"—",r.closed||"—"].map(v=>node("td",v)));
    const location = node("td");
    if (map && mapped(r)) {
      const button = node("button","지도 보기","secondary");
      button.type = "button";
      button.onclick = () => {
        $("maps").scrollIntoView();
        map.setView([r.lat,r.lon],16);
        L.popup().setLatLng([r.lat,r.lon]).setContent(popup(r)).openOn(map);
      };
      location.append(button);
    } else location.textContent = "—";
    tr.append(location);
    return tr;
  }));
}

function exportCsv(name, header, entries) {
  const cell = value => {
    let text = String(value ?? "");
    if (typeof value === "string" && /^[\s]*[=+@-]/.test(text)) text = "'"+text;
    return '"'+text.replace(/"/g,'""')+'"';
  };
  const file = "\ufeff"+[header,...entries].map(line=>line.map(cell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([file],{type:"text/csv;charset=utf-8"}));
  const link = node("a");
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(()=>URL.revokeObjectURL(url),1000);
}

function refresh() {
  const name = normalize($("name").value), address = normalize($("address").value);
  const [district,category,status] = ["district","category","status"].map(id=>$(id).value);
  filtered = rows.filter(r=>(!district || districtOf(r)===district) &&
    (!category || r.category===category || r.group===category) && (!status || r.status===status) &&
    (!name || normalize(r.name).includes(name)) &&
    (!address || [r.road,r.lot].some(value=>normalize(value).includes(address))));
  const active = filtered.filter(r=>r.status==="영업");
  const events = periodData(filtered);
  setKpis(active,events.openings,events.closings);
  charts(active,events,filtered);
  updateMap(active);
  table();
  radius();
}
showMeta();
initMap();
for (const id of filterKeys) $(id).addEventListener("input",()=>{
  page = 0;
  clearTimeout(debounce);
  debounce = setTimeout(refresh,["name","address"].includes(id) ? 180 : 0);
});
for (const id of ["all-ranks","density"]) $(id).onchange = refresh;
for (const id of ["mapmode","mapmetric"]) $(id).onchange = () => updateMap(filtered.filter(r=>r.status==="영업"));
$("radius-form").onsubmit = event => {event.preventDefault();radius();};
$("meters").onchange = radius;
$("sort").onchange = () => {page=0;table();};
$("prev").onclick = () => {page--;table();};
$("next").onclick = () => {page++;table();};
$("reset").onclick = () => {
  for (const key of filterKeys) $(key).value = key === "period" ? "12" : "";
  page=0;
  refresh();
};
$("dataset").onchange = () => {
  rows = $("dataset").value === "stores" ? supplemental : primary;
  populateFilters();
  $("reset").click();
};
$("download").onclick = () => exportCsv("평택시_필터결과.csv",D.columns.map(key=>D.labels[key]),filtered.map(r=>D.columns.map(k=>r[k])));
$("download-summary").onclick = () => {
  const counts = countBy(filtered.filter(r=>r.status==="영업"),districtOf);
  exportCsv("평택시_법정동별_집계.csv",["법정 읍면동","영업 사업장","면적 km²","영업 사업장/km²"],
    [...counts].sort((a,b)=>b[1]-a[1]).map(([d,n])=>[d,n,D.areas[d],D.areas[d] ? (n/D.areas[d]).toFixed(2) : ""]));
};
refresh();
