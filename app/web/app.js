"use strict";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const won = n => (n ?? 0).toLocaleString("ko-KR") + "원";

// 실행할 때 받은 토큰: 주소창의 ?t= 값을 기억해 두고 모든 요청에 붙인다
const TOKEN = new URLSearchParams(location.search).get("t") || sessionStorage.getItem("t") || "";
if (TOKEN) sessionStorage.setItem("t", TOKEN);

async function api(path, opts = {}) {
  opts.headers = Object.assign({}, opts.headers, {"X-App-Token": TOKEN});
  const res = await fetch(path, opts);
  let body = null;
  try { body = await res.json(); } catch (_) {}
  if (!res.ok) { const e = new Error((body && body.detail) || `오류 (${res.status})`); e.status = res.status; throw e; }
  return body;
}
const post = (path, data) => api(path, {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data ?? {})});

// ---- 공통 UI ----
function openModal(html) { $("modalBody").innerHTML = html; $("modal").style.display = "grid"; }
function closeModal() { $("modal").style.display = "none"; }
$("modal").onclick = e => { if (e.target.id === "modal" && !state.syncing) closeModal(); };
let toastTimer;
function toast(m) { $("toast").textContent = m; $("toast").style.display = "block"; clearTimeout(toastTimer); toastTimer = setTimeout(() => $("toast").style.display = "none", 3000); }

// 이미지가 없을 때 쓰는 색 자리표시 (상품명으로 색·이모지 고정)
const EMOJI = ["📦","🛒","🧰","🏕️","💡","🧊","🔧","🪴","🎒","🧹"];
function hashOf(s) { let h = 0; for (const ch of String(s)) h = (h * 31 + ch.codePointAt(0)) >>> 0; return h; }
function placeholder(name, j = 0) {
  const h = hashOf(name);
  return {bg: `hsl(${(h % 360) + j * 12} 55% ${86 - j * 4}%)`, emoji: EMOJI[h % EMOJI.length]};
}

// ---- 상태 ----
const syncPick = new Set();  // 동기화 관리 탭에서 고른 스토어
let histStore = null;        // 기록을 볼 스토어 (null = 전체)
const state = {page: 1, selected: new Map(), stores: [], items: [], total: 0, syncing: false,
  lastClicked: null};

// ---- 탭 ----
document.querySelectorAll(".tabs button").forEach(b => b.onclick = () => showTab(b.dataset.p));
function showTab(p) {
  document.querySelectorAll(".tabs button").forEach(x => x.classList.toggle("on", x.dataset.p === p));
  document.querySelectorAll(".page").forEach(x => x.classList.toggle("on", x.id === "p-" + p));
  if (p === "sync") { loadStores(); loadHistory(); }
}

// ---- 스토어 ----

async function loadStores() {
  state.stores = await api("/api/stores");
  $("storeCount").textContent = `스토어 ${state.stores.length}개`;
  const cur = $("fStore").value;
  $("fStore").innerHTML = `<option value="">전체 스토어</option>` +
    state.stores.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
  $("fStore").value = cur;
  renderStoreRows();
  const last = state.stores.map(s => s.last_sync).filter(Boolean).sort().pop();
  $("syncInfo").textContent = last ? `마지막 동기화: ${last.slice(0, 16)} (${ago(last)})` : "아직 동기화하지 않았어요";
}

// ---- 상품 목록 ----
let loadSeq = 0;
async function loadProducts() {
  const seq = ++loadSeq;
  const size = +$("pageSize").value;
  const params = new URLSearchParams({page: state.page, size});
  if ($("fStore").value) params.set("store_id", $("fStore").value);
  if ($("fStatus").value) params.set("status", $("fStatus").value);
  if ($("fQ").value.trim()) params.set("q", $("fQ").value.trim());
  const r = await api("/api/products?" + params);
  if (seq !== loadSeq) return;  // 더 최근 요청이 있으면 무시
  const pages = Math.max(1, Math.ceil(r.total / size));
  if (state.page > pages) { state.page = pages; return loadProducts(); }
  state.items = r.items; state.total = r.total;
  render();
  fillOptions(seq);
}

function optCells(p) {
  if (!p.options) return `<span class="loading">옵션 불러오는 중…</span>`;
  if (p.optionsError) return `<span class="err">${esc(p.optionsError)}</span>`;
  return p.options.slice(0, 5).map((o, j) => {
    const ph = placeholder(p.name, j);
    const inner = o.image_url ? `<img src="${esc(o.image_url)}" alt="" loading="lazy">` : ph.emoji;
    const zoom = o.image_url ? ` data-zoom="${p.id}" data-j="${j}" title="크게 보기"` : "";
    return `<div class="opt${o.image_url ? " zoomable" : ""}" style="background:${ph.bg}"${zoom}><span class="n">${j + 1}</span>${inner}<span class="p">${won(o.price)}</span></div>`;
  }).join("");
}

function render() {
  if (!state.stores.length) {
    $("rows").innerHTML = `<tr><td colspan="9"><div class="empty-state">설정 탭에서 API 키 파일을 업로드하세요<br>
      <button class="btn primary" onclick="showTab('settings')">설정으로 이동</button></div></td></tr>`;
  } else if (!state.items.length) {
    const none = !state.stores.some(s => s.last_sync);
    $("rows").innerHTML = `<tr><td colspan="9"><div class="empty-state">${none ? "동기화 버튼을 눌러 상품을 가져오세요" : "조건에 맞는 상품이 없어요"}</div></td></tr>`;
  } else {
    $("rows").innerHTML = state.items.map(p => {
      const ph = placeholder(p.name);
      const thumb = p.image_url ? `<img src="${esc(p.image_url)}" alt="" loading="lazy">` : ph.emoji;
      const names = p.options ? p.options.map((o, j) => `${j === 0 ? "<b>" : ""}${String.fromCharCode(65 + j)}. ${esc(o.name)}${j === 0 ? "</b>" : ""}`).join("<br>") || "<span class='loading'>옵션 없음</span>" : "";
      const sel = state.selected.has(p.id);
      return `<tr class="${sel ? "sel" : ""}">
        <td><input type="checkbox" data-id="${p.id}" ${sel ? "checked" : ""}></td>
        <td><div class="thumb${p.image_url ? " zoomable" : ""}" style="background:${ph.bg}"${p.image_url ? ` data-zoom="${p.id}" data-j="-1" title="크게 보기"` : ""}>${thumb}</div></td>
        <td><div class="opts">${optCells(p)}</div></td>
        <td class="optnames">${names}</td>
        <td><div class="pname" title="${esc(p.name)}">${esc(p.name)}</div><div class="meta">상품번호 ${p.channel_no || p.origin_no}</div><div class="price">${won(p.price)}</div></td>
        <td><span class="badge s-${esc(p.status)}">${esc(p.status_label)}</span></td>
        <td>${esc(p.store_name)}</td>
        <td class="meta">${esc(p.reg_date)}</td>
        <td><div class="acts"><button class="btn" data-price="${p.id}">가격 수정</button><button class="btn danger" data-del="${p.id}">삭제</button><button class="btn" data-view="${p.id}">네이버에서 보기</button></div></td>
      </tr>`;
    }).join("");
  }
  const size = +$("pageSize").value;
  $("cAll").textContent = state.total.toLocaleString();
  $("cSel").textContent = state.selected.size;
  $("total").textContent = `총 ${state.total.toLocaleString()}건`;
  $("pageNo").textContent = `${state.page}/${Math.max(1, Math.ceil(state.total / size))}`;
  $("chkAll").checked = state.items.length > 0 && state.items.every(p => state.selected.has(p.id));
}

// 보이는 상품 중 옵션이 없는 것만 4개씩 동시에 받아 채운다
async function fillOptions(seq) {
  const queue = state.items.filter(p => !p.options);
  const worker = async () => {
    while (queue.length && seq === loadSeq) {
      const p = queue.shift();
      try { p.options = await api(`/api/products/${p.id}/options`); }
      catch (e) { p.options = []; p.optionsError = e.message; }
      if (seq === loadSeq) render();
    }
  };
  await Promise.all([worker(), worker(), worker(), worker()]);
}

// ---- 필터/페이지 ----
let qTimer;
$("fQ").oninput = () => { clearTimeout(qTimer); qTimer = setTimeout(() => { state.page = 1; loadProducts(); }, 300); };
["fStore", "fStatus", "pageSize"].forEach(id => $(id).onchange = () => { state.page = 1; loadProducts(); });
$("prev").onclick = () => { if (state.page > 1) { state.page--; loadProducts(); scrollTo(0, 0); } };
$("next").onclick = () => { if (state.page < Math.ceil(state.total / +$("pageSize").value)) { state.page++; loadProducts(); scrollTo(0, 0); } };
$("chkAll").onchange = e => { state.items.forEach(p => e.target.checked ? state.selected.set(p.id, p) : state.selected.delete(p.id)); render(); };
$("clearSel").onclick = () => { state.selected.clear(); render(); };

// 검색 결과 전체(모든 페이지)를 선택
$("selAll").onclick = async () => {
  const params = new URLSearchParams();
  if ($("fStore").value) params.set("store_id", $("fStore").value);
  if ($("fStatus").value) params.set("status", $("fStatus").value);
  if ($("fQ").value.trim()) params.set("q", $("fQ").value.trim());
  try {
    const all = await api("/api/products/ids?" + params);
    all.forEach(p => state.selected.set(p.id, p));
    render(); toast(`${all.length.toLocaleString()}개 선택했어요`);
  } catch (e) { toast(e.message); }
};

$("rows").onclick = e => {
  const t = e.target;
  const z = t.closest("[data-zoom]");
  if (z) return openZoom(+z.dataset.zoom, +z.dataset.j);
  if (t.dataset.id) {
    // 체크: Shift를 누른 채 클릭하면 사이 범위를 같은 상태로
    const id = +t.dataset.id, idx = state.items.findIndex(x => x.id === id);
    let range = [idx];
    if (e.shiftKey && state.lastClicked != null) {
      const last = state.items.findIndex(x => x.id === state.lastClicked);
      if (last >= 0) range = Array.from({length: Math.abs(idx - last) + 1}, (_, k) => Math.min(idx, last) + k);
    }
    range.forEach(i => { const p = state.items[i]; t.checked ? state.selected.set(p.id, p) : state.selected.delete(p.id); });
    state.lastClicked = id;
    render();
  } else if (t.dataset.del) {
    confirmDelete([state.items.find(x => x.id === +t.dataset.del)]);
  } else if (t.dataset.price) {
    confirmPrice([state.items.find(x => x.id === +t.dataset.price)]);
  } else if (t.dataset.view) {
    const p = state.items.find(x => x.id === +t.dataset.view);
    if (p.channel_no) window.open(`https://smartstore.naver.com/main/products/${p.channel_no}`, "_blank");
  }
};
$("priceSel").onclick = () => state.selected.size ? confirmPrice([...state.selected.values()]) : toast("가격을 바꿀 상품을 먼저 선택하세요");
$("delSel").onclick = () => state.selected.size ? confirmDelete([...state.selected.values()]) : toast("삭제할 상품을 먼저 선택하세요");

// ---- 이미지 크게 보기 ----
// 한 상품의 대표 이미지 + 옵션 이미지를 차례로 넘겨 볼 수 있다 (← → 키, Esc 닫기)
const zoom = {shots: [], i: 0};
function openZoom(productId, j) {
  const p = state.items.find(x => x.id === productId);
  if (!p) return;
  zoom.shots = [];
  if (p.image_url) zoom.shots.push({url: p.image_url, cap: "대표 이미지", price: p.price});
  (p.options || []).forEach((o, k) => o.image_url && zoom.shots.push({url: o.image_url, cap: `옵션 ${k + 1}. ${o.name}`, price: o.price, j: k}));
  zoom.i = Math.max(0, j < 0 ? 0 : zoom.shots.findIndex(x => x.j === j));
  zoom.title = `${p.store_name} · ${p.name}`;
  $("zoom").hidden = false;
  showShot();
}
function showShot() {
  const n = zoom.shots.length, x = zoom.shots[zoom.i];
  $("zImg").src = x.url;
  $("zCap").innerHTML = `<b>${esc(zoom.title)}</b><br>${esc(x.cap)} · ${won(x.price)} <span class="meta">(${zoom.i + 1}/${n})</span>`;
  $("zPrev").hidden = $("zNext").hidden = n < 2;
  $("zStrip").innerHTML = n < 2 ? "" : zoom.shots.map((s, k) =>
    `<img src="${esc(s.url)}" data-k="${k}" class="${k === zoom.i ? "on" : ""}" alt="">`).join("");
}
const stepShot = d => { const n = zoom.shots.length; if (n) { zoom.i = (zoom.i + d + n) % n; showShot(); } };
const closeZoom = () => { $("zoom").hidden = true; $("zImg").src = ""; };
$("zClose").onclick = closeZoom;
$("zPrev").onclick = () => stepShot(-1);
$("zNext").onclick = () => stepShot(1);
$("zStrip").onclick = e => { if (e.target.dataset.k) { zoom.i = +e.target.dataset.k; showShot(); } };
$("zoom").onclick = e => { if (e.target.id === "zoom") closeZoom(); };  // 바깥 클릭하면 닫기
document.addEventListener("keydown", e => {
  if ($("zoom").hidden) return;
  if (e.key === "Escape") closeZoom();
  else if (e.key === "ArrowLeft") stepShot(-1);
  else if (e.key === "ArrowRight") stepShot(1);
});

// ---- 삭제 ----
function confirmDelete(products) {
  const by = {};
  products.forEach(p => by[p.store_name] = (by[p.store_name] || 0) + 1);
  const where = "<b>실제 네이버 스토어에서</b> 삭제돼요.";
  openModal(`<h3>상품 ${products.length}개를 삭제할까요?</h3>
    <p class="help">${where} 되돌릴 수 없어요.</p>
    <div class="log">${Object.entries(by).map(([s, n]) => `${esc(s)} · ${n}개`).join("<br>")}</div>
    <div class="row-end"><button class="btn" id="delCancel">취소</button><button class="btn primary" style="background:var(--red);border-color:var(--red)" id="doDel">삭제</button></div>`);
  $("delCancel").onclick = closeModal;
  $("doDel").onclick = async () => {
    $("doDel").disabled = true; $("doDel").textContent = "삭제 중…";
    try {
      const r = await post("/api/products/delete", {items: products.map(p => ({id: p.id, store_id: p.store_id, origin_no: p.origin_no}))});
      r.deleted.forEach(id => state.selected.delete(id));
      if (r.failed.length) {
        openModal(`<h3>${r.deleted.length}개 삭제, ${r.failed.length}개 실패</h3>
          <div class="log">${r.failed.map(f => `${esc(f.name)} — <span class="ng">${esc(f.error)}</span>`).join("<br>")}</div>
          <div class="row-end"><button class="btn" onclick="closeModal()">닫기</button></div>`);
      } else { closeModal(); toast(`${r.deleted.length}개 삭제했어요`); }
      await Promise.all([loadProducts(), loadStores()]);
    } catch (e) { closeModal(); toast("삭제 실패: " + e.message); }
  };
}

// ---- 가격 수정 ----
// 네이버 판매가는 10원 단위 → 계산 결과는 10원 단위로 반올림
const round10 = n => Math.round(n / 10) * 10;
function newPrice(old, how, v) {
  if (how === "set") return round10(v);
  if (how === "add") return round10(old + v);
  return round10(old * (1 + v / 100));  // pct
}

function confirmPrice(products) {
  const one = products.length === 1;
  openModal(`<h3>상품 ${products.length}개 가격 수정</h3>
    <p class="help"><b>실제 네이버 스토어의 판매가</b>가 바뀌어요. 옵션 추가금은 그대로예요.</p>
    <div class="price-form">
      <select id="pHow">
        <option value="set">이 가격으로 바꾸기 (원)</option>
        <option value="add">금액 올리기/내리기 (원, 내릴 땐 -)</option>
        <option value="pct">비율 올리기/내리기 (%, 내릴 땐 -)</option>
      </select>
      <input id="pVal" type="number" step="any" value="${one ? products[0].price : ""}" placeholder="${one ? "" : "예: 1000 또는 -10"}">
    </div>
    <div class="log" id="pPreview"></div>
    <div class="row-end"><button class="btn" id="pCancel">취소</button><button class="btn primary" id="pOk">가격 바꾸기</button></div>`);
  const plan = () => {
    const how = $("pHow").value, raw = $("pVal").value.trim(), v = Number(raw);
    if (raw === "" || !isFinite(v)) return null;
    return products.map(p => ({p, price: newPrice(p.price, how, v)}));
  };
  const preview = () => {
    const pl = plan();
    if (!pl) { $("pPreview").innerHTML = "값을 입력하세요"; $("pOk").disabled = true; return; }
    const bad = pl.filter(x => x.price < 10).length;
    $("pPreview").innerHTML = pl.slice(0, 8).map(x =>
      `${esc(x.p.store_name)} · ${esc(x.p.name)}<br>&nbsp;&nbsp;${won(x.p.price)} → <b>${won(x.price)}</b>`).join("<br>") +
      (pl.length > 8 ? `<br>… 외 ${pl.length - 8}개` : "") +
      (bad ? `<br><span class="ng">10원보다 낮아지는 상품이 ${bad}개 있어요</span>` : "");
    $("pOk").disabled = bad > 0;
  };
  $("pHow").onchange = preview; $("pVal").oninput = preview; preview();
  $("pCancel").onclick = closeModal;
  $("pOk").onclick = async () => {
    const pl = plan(); if (!pl) return;
    $("pOk").disabled = true; $("pOk").textContent = "바꾸는 중…";
    try {
      const r = await post("/api/products/price", {items: pl.map(x => ({id: x.p.id, store_id: x.p.store_id, origin_no: x.p.origin_no, price: x.price}))});
      if (r.failed.length) {
        openModal(`<h3>${r.updated.length}개 수정, ${r.failed.length}개 실패</h3>
          <div class="log">${r.failed.map(f => `${esc(f.name)} — <span class="ng">${esc(f.error)}</span>`).join("<br>")}</div>
          <div class="row-end"><button class="btn" onclick="closeModal()">닫기</button></div>`);
      } else { closeModal(); toast(`${r.updated.length}개 가격을 바꿨어요`); }
      const done = new Map(pl.map(x => [x.p.id, x.price]));
      r.updated.forEach(id => { const s = state.selected.get(id); if (s) s.price = done.get(id); });
      await loadProducts();
    } catch (e) { closeModal(); toast("가격 수정 실패: " + e.message); }
  };
}

// ---- 동기화 ----
async function startSync(storeIds) {
  if (!state.stores.length) return toast("설정 탭에서 API 키 파일을 먼저 업로드하세요");
  try { await post("/api/sync", storeIds ? {store_ids: storeIds} : {}); }
  catch (e) { if (e.status !== 409) return toast(e.message); toast("이미 동기화 중이에요"); }
  watchSync();
}
$("syncBtn").onclick = () => startSync(null);

async function watchSync() {
  state.syncing = true;
  openModal(`<h3>동기화 중…</h3><p class="help" id="syncNow">준비 중</p><div class="prog"><i id="bar"></i></div><div class="log" id="syncLog"></div>
    <div class="row-end"><button class="btn" id="syncClose" disabled>닫기</button></div>`);
  while (true) {
    let s;
    try { s = await api("/api/sync"); } catch (e) { await new Promise(r => setTimeout(r, 1000)); continue; }
    $("bar").style.width = (s.total ? s.done / s.total * 100 : 0) + "%";
    $("syncLog").innerHTML = s.log.map(e => e.ok
      ? `<span class="ok">✓</span> ${esc(e.store)} — ${e.count.toLocaleString()}개`
      : `<span class="ng">✕ ${esc(e.store)} — ${esc(e.error)}</span>`).join("<br>");
    if (!s.running) {
      const ok = s.log.filter(e => e.ok), bad = s.log.length - ok.length;
      $("syncNow").textContent = `완료! 스토어 ${ok.length}개 성공` + (bad ? `, ${bad}개 실패` : "") +
        ` · 상품 ${ok.reduce((a, e) => a + e.count, 0).toLocaleString()}개`;
      $("syncClose").disabled = false; $("syncClose").onclick = closeModal;
      break;
    }
    $("syncNow").textContent = `${Math.min(s.done + 1, s.total)}/${s.total} · ${s.current || ""} 상품 가져오는 중`;
    await new Promise(r => setTimeout(r, 500));
  }
  state.syncing = false;
  state.page = 1;
  state.selected.clear();  // 동기화하면 상품 번호가 새로 매겨지므로 옛 선택은 버린다
  await Promise.all([loadStores(), loadProducts(), loadHistory()]);
}

// ---- 동기화 관리 ----
// "2026-12-09 23:04:10" → "3분 전" 같은 표시
function ago(t) {
  if (!t) return "";
  const sec = (Date.now() - new Date(t.replace(" ", "T")).getTime()) / 1000;
  if (!isFinite(sec)) return "";
  if (sec < 60) return "방금";
  if (sec < 3600) return `${Math.floor(sec / 60)}분 전`;
  if (sec < 86400) return `${Math.floor(sec / 3600)}시간 전`;
  return `${Math.floor(sec / 86400)}일 전`;
}
const when = t => t ? `${esc(t.slice(0, 16))}<div class="meta">${ago(t)}</div>` : `<span class="meta">-</span>`;

function storeState(s) {
  if (s.status === "ok") return '<span class="ok">정상</span>';
  if (s.status === "error") return `<span class="ng">${esc(s.last_error || "오류")}</span>`;
  return '<span class="loading">동기화 전</span>';
}

function renderStoreRows() {
  const ids = new Set(state.stores.map(s => s.id));
  [...syncPick].forEach(id => ids.has(id) || syncPick.delete(id));  // 파일에서 빠진 스토어 정리
  $("storeRows").innerHTML = state.stores.map((s, i) => `<tr class="${syncPick.has(s.id) ? "sel" : ""}">
    <td><input type="checkbox" data-pick="${s.id}" ${syncPick.has(s.id) ? "checked" : ""}></td>
    <td>${i + 1}</td><td><b>${esc(s.name)}</b></td><td>${storeState(s)}</td>
    <td>${(s.product_count || 0).toLocaleString()}</td>
    <td>${when(s.last_sync)}</td><td>${when(s.last_attempt)}</td>
    <td class="meta">${esc(s.client_id)}</td>
    <td><div class="acts"><button class="btn" data-sync1="${s.id}">동기화</button><button class="btn" data-hist="${s.id}">기록</button></div></td>
  </tr>`).join("") || `<tr><td colspan="9" class="empty-state">설정 탭에서 API 키 파일을 업로드하면 여기 나와요</td></tr>`;
  const ok = state.stores.filter(s => s.status === "ok").length;
  const bad = state.stores.filter(s => s.status === "error").length;
  const never = state.stores.filter(s => !s.last_attempt).length;
  const total = state.stores.reduce((a, s) => a + (s.product_count || 0), 0);
  $("syncSum").innerHTML = `스토어 <b>${state.stores.length}</b> · <span class="ok">정상 ${ok}</span> · <span class="ng">실패 ${bad}</span> · 안 함 ${never} · 상품 <b>${total.toLocaleString()}</b>`;
  $("syncPickBtn").disabled = !syncPick.size;
  $("syncPickBtn").textContent = `선택한 스토어 동기화 (${syncPick.size})`;
  $("pickAll").checked = state.stores.length > 0 && state.stores.every(s => syncPick.has(s.id));
}

async function loadHistory() {
  const params = new URLSearchParams({limit: 200});
  if (histStore) params.set("store_id", histStore);
  const rows = await api("/api/sync/history?" + params);
  const name = histStore && (state.stores.find(s => s.id === histStore) || {}).name;
  $("histWho").textContent = histStore ? `— ${name || ""}` : "— 최근 200건";
  $("histAll").hidden = !histStore;
  const took = r => { const d = (new Date(r.finished_at.replace(" ", "T")) - new Date(r.started_at.replace(" ", "T"))) / 1000; return isFinite(d) ? `${Math.max(0, Math.round(d))}초` : ""; };
  $("histRows").innerHTML = rows.map(r => `<tr><td>${esc(r.started_at)}</td><td>${esc(r.store_name)}</td>
    <td><span class="badge kind">${esc(r.kind)}</span></td>
    <td>${r.ok ? '<span class="ok">성공</span>' : `<span class="ng">${esc(r.error || "실패")}</span>`}</td>
    <td>${r.count == null ? "-" : r.count.toLocaleString()}</td><td class="meta">${took(r)}</td></tr>`).join("") ||
    `<tr><td colspan="6" class="empty-state">아직 동기화 기록이 없어요</td></tr>`;
}

$("storeRows").onclick = e => {
  const t = e.target;
  if (t.dataset.pick) { const id = +t.dataset.pick; t.checked ? syncPick.add(id) : syncPick.delete(id); renderStoreRows(); }
  else if (t.dataset.sync1) startSync([+t.dataset.sync1]);
  else if (t.dataset.hist) { histStore = +t.dataset.hist; loadHistory(); $("histRows").scrollIntoView({behavior: "smooth", block: "nearest"}); }
};
$("pickAll").onchange = e => { state.stores.forEach(s => e.target.checked ? syncPick.add(s.id) : syncPick.delete(s.id)); renderStoreRows(); };
$("pickFailed").onclick = () => { syncPick.clear(); state.stores.filter(s => s.status === "error").forEach(s => syncPick.add(s.id)); renderStoreRows(); if (!syncPick.size) toast("실패한 스토어가 없어요"); };
$("pickNever").onclick = () => { syncPick.clear(); state.stores.filter(s => !s.last_attempt).forEach(s => syncPick.add(s.id)); renderStoreRows(); if (!syncPick.size) toast("모든 스토어를 한 번 이상 동기화했어요"); };
$("pickNone").onclick = () => { syncPick.clear(); renderStoreRows(); };
$("syncAllBtn").onclick = () => startSync(null);
$("syncPickBtn").onclick = () => syncPick.size && startSync([...syncPick]);
$("histAll").onclick = () => { histStore = null; loadHistory(); };

// ---- 설정 ----
$("keyUpload").onclick = () => $("keyFile").click();
$("keyFile").onchange = async e => {
  const f = e.target.files[0]; e.target.value = "";
  if (!f) return;
  const box = $("keyResult");
  try {
    const r = await api("/api/keyfile", {method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: await f.arrayBuffer()});
    box.hidden = false;
    box.innerHTML = `<span class="ok">✓ 스토어 ${r.count}개 등록했어요</span>` +
      (r.problems.length ? "<br>" + r.problems.map(p => `<span class="ng">⚠ ${esc(p)}</span>`).join("<br>") +
        "<br><span class='meta'>잘못 적힌 줄이 있어서 기존 스토어는 지우지 않았어요. 고쳐서 다시 올려 주세요.</span>" : "");
    await loadStores(); loadProducts();
  } catch (err) { box.hidden = false; box.innerHTML = `<span class="ng">${esc(err.message)}</span>`; }
};
$("keyTemplate").onclick = async () => {
  try { const r = await post("/api/keyfile/template"); toast("다운로드 폴더에 저장했어요: " + r.path); }
  catch (e) { toast(e.message); }
};

// ---- 시작 ----
(async () => {
  await loadStores();
  await loadProducts();
  if (["sync", "settings"].includes(location.hash.slice(1))) showTab(location.hash.slice(1));  // 주소 끝 #sync 로 바로 열기
  if ((await api("/api/sync")).running) watchSync();
})().catch(e => toast("불러오기 실패: " + e.message));
