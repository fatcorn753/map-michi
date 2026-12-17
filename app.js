"use strict";

// 選択肢をボタンで並べる上限。これを超える範囲(ヨーロッパなど)は入力欄にする
const BUTTON_MAX = 12;
const MAX_HINTS = 5;
const STORAGE_PREFIX = "mapMichi.v1.stats.";

const SVG_NS = "http://www.w3.org/2000/svg";
const MAPS = window.QUIZ_MAPS || {};

const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => {
  const e = document.createElement(tag);
  if (text != null) e.textContent = text; // データは外部生成なので innerHTML は使わない
  if (cls) e.className = cls;
  return e;
};

const state = {
  regionId: null,
  items: [],
  stats: {},
  current: null,
  last: null,
  revealed: 1,
  wrong: new Set(),
  done: false,
  asked: 0,
  points: 0,
};

function loadStats(rid) {
  try { return JSON.parse(localStorage.getItem(STORAGE_PREFIX + rid)) || {}; }
  catch { return {}; }
}
function saveStats() {
  try { localStorage.setItem(STORAGE_PREFIX + state.regionId, JSON.stringify(state.stats)); }
  catch { /* 保存できなくても出題は続ける */ }
}

// 表記ゆれを減らす: 空白除去と、都道府県などの接尾辞の省略を許す
function norm(s) { return s.replace(/\s+/g, "").replace(/[都道府県]$/, "").toLowerCase(); }
function matches(item, input) {
  const v = norm(input);
  if (!v) return false;
  return [item.name, ...(item.aliases || [])].some((n) => norm(n) === v);
}

// 間違えた項目と未出題の項目を出やすくする
function pickNext() {
  const pool = state.items.filter((i) => i !== state.last || state.items.length === 1);
  const weights = pool.map((i) => {
    const s = state.stats[i.id];
    return s ? 1 + 3 * s.miss : 2;
  });
  let r = Math.random() * weights.reduce((a, b) => a + b, 0);
  for (let k = 0; k < pool.length; k++) {
    r -= weights[k];
    if (r <= 0) return pool[k];
  }
  return pool[pool.length - 1];
}

function renderRegions() {
  const nav = $("regions");
  nav.replaceChildren();
  let group = null;
  for (const m of window.QUIZ_META) {
    if (m.group && m.group !== group) { // 日本 / 世界 などの見出し
      group = m.group;
      nav.append(el("span", group, "group"));
    }
    const b = el("button", m.label + (m.ready ? "" : "(準備中)"));
    b.type = "button";
    b.setAttribute("aria-pressed", String(m.id === state.regionId));
    b.addEventListener("click", () => selectRegion(m.id));
    nav.append(b);
  }
}

function selectRegion(rid) {
  state.regionId = rid;
  renderRegions();
  const data = window.QUIZ_DATA[rid];
  $("quiz").hidden = !data;
  $("empty").hidden = !!data;
  if (!data) return;
  state.items = data.items;
  state.stats = loadStats(rid);
  state.asked = 0;
  state.points = 0;
  state.last = null;
  nextQuestion();
}

function updateStatus() {
  $("progress").textContent = `${state.asked} 問目`;
  $("score").textContent = `${state.points} 点`;
}

function nextQuestion() {
  state.current = pickNext();
  state.revealed = 1;
  state.wrong = new Set();
  state.done = false;
  state.asked += 1;
  $("feedback").textContent = "";
  $("feedback").className = "";
  $("next").hidden = true;
  $("giveup").hidden = false;
  renderHints();
  renderAnswer();
  renderMap();
  updateStatus();
}

function renderHints() {
  const ol = $("hints");
  ol.replaceChildren();
  state.current.hints.slice(0, state.revealed).forEach((h) => ol.append(el("li", h)));
}

function renderAnswer() {
  const box = $("answer");
  box.replaceChildren();
  if (state.items.length <= BUTTON_MAX) {
    shuffled(state.items).forEach((it) => {
      const b = el("button", it.name);
      b.type = "button";
      b.dataset.id = it.id;
      b.addEventListener("click", () => guess(it));
      box.append(b);
    });
    return;
  }
  const wrap = el("div", null, "free");
  const input = el("input");
  input.type = "text";
  input.placeholder = "名前を入力";
  input.setAttribute("list", "names");
  input.autocomplete = "off";
  const dl = el("datalist");
  dl.id = "names";
  state.items.forEach((it) => { const o = el("option"); o.value = it.name; dl.append(o); });
  const go = el("button", "回答");
  go.type = "button";
  const submit = () => {
    const hit = state.items.find((it) => matches(it, input.value));
    if (!hit) { say("その名前は範囲にありません", "ng"); return; }
    input.value = "";
    guess(hit);
  };
  go.addEventListener("click", submit);
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") submit(); });
  wrap.append(input, dl, go);
  box.append(wrap);
}

// 地図: 形をクリックして回答できる。正解は差し色、誤答は淡色で残す
function renderMap() {
  const svg = $("map");
  const m = MAPS[state.regionId];
  $("mapbox").hidden = !m;
  svg.replaceChildren();
  svg.classList.remove("locked");
  if (!m) return;
  svg.setAttribute("viewBox", `0 0 ${m.w} ${m.h}`);
  const byId = new Map(state.items.map((i) => [i.id, i]));
  for (const s of m.shapes) {
    const p = document.createElementNS(SVG_NS, "path");
    p.setAttribute("d", s.d);
    p.setAttribute("fill-rule", "evenodd");
    p.setAttribute("class", "shape");
    p.dataset.id = s.id;
    const item = byId.get(s.id);
    if (item) {
      p.setAttribute("tabindex", "0");
      p.setAttribute("role", "button");
      p.setAttribute("aria-label", s.name);
      p.addEventListener("click", () => guess(item));
      p.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); guess(item); } });
    }
    svg.append(p);
  }
}
function markShape(id, cls) {
  const p = document.querySelector(`#map .shape[data-id="${id}"]`);
  if (p) p.classList.add(cls);
}

function shuffled(arr) {
  const a = arr.slice();
  for (let i = a.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [a[i], a[j]] = [a[j], a[i]];
  }
  return a;
}

function say(msg, cls, detail) {
  const f = $("feedback");
  f.className = cls || "";
  f.replaceChildren(document.createTextNode(msg));
  if (detail) f.append(el("span", detail, "detail"));
}

function record(missed) {
  const id = state.current.id;
  const s = state.stats[id] || { n: 0, miss: 0 };
  s.n += 1;
  if (missed) s.miss += 1;
  state.stats[id] = s;
  saveStats();
}

function detailText() {
  const c = state.current;
  const names = new Map(state.items.map((i) => [i.id, i.name]));
  const near = (c.neighbors || []).map((id) => names.get(id)).filter(Boolean);
  const parts = [];
  if (c.capital) parts.push(`中心: ${c.capital}`);
  if (near.length) parts.push(`隣: ${near.join("・")}`);
  return parts.join(" / ");
}

function guess(item) {
  if (state.done) return;
  const c = state.current;
  if (item.id === c.id) {
    const pts = Math.max(1, MAX_HINTS + 1 - state.revealed);
    state.points += pts;
    record(state.wrong.size > 0 || state.revealed >= 4);
    finish(true);
    say(`正解! ${c.name}  +${pts} 点`, "ok", detailText());
    return;
  }
  state.wrong.add(item.id);
  markShape(item.id, "wrong");
  const btn = document.querySelector(`#answer button[data-id="${item.id}"]`);
  if (btn) btn.disabled = true;
  if (state.revealed < MAX_HINTS) {
    state.revealed += 1;
    renderHints();
    say(`違う。ヒントを 1 つ足した`, "ng");
  } else {
    say(`違う。もう一度`, "ng");
  }
  updateStatus();
}

function finish(correct) {
  state.done = true;
  $("giveup").hidden = true;
  $("next").hidden = false;
  state.last = state.current;
  $("hints").replaceChildren(...state.current.hints.map((h) => el("li", h)));
  document.querySelectorAll("#answer button").forEach((b) => {
    b.disabled = true;
    if (b.dataset.id === state.current.id) b.classList.add("correct");
  });
  document.querySelectorAll("#answer input").forEach((i) => { i.disabled = true; });
  $("map").classList.add("locked");
  markShape(state.current.id, "correct");
  $("next").focus();
  updateStatus();
}

$("giveup").addEventListener("click", () => {
  if (state.done) return;
  record(true);
  finish(false);
  say(`答えは ${state.current.name}`, "ng", detailText());
});
$("next").addEventListener("click", nextQuestion);
$("reset").addEventListener("click", () => {
  if (!state.regionId) return;
  if (!confirm("この範囲の記録を消しますか?")) return;
  try { localStorage.removeItem(STORAGE_PREFIX + state.regionId); } catch { /* 無視 */ }
  state.stats = {};
});

const first = window.QUIZ_META.find((m) => m.ready) || window.QUIZ_META[0];
selectRegion(first.id);
