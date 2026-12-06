// Окно наблюдателя: карта деревни и карточка жителя.
const T = 20; // размер клетки, px
const COLORS = ["#4f7a3a", "#a58a5c", "#2f5f8f", "#2c5a2a", "#b9a24a", "#7a5c3e", "#3d3530", "#8a6a44", "#5a7fa8", "#9b4a2a"];
const cv = document.getElementById("map"), ctx = cv.getContext("2d");
let map = null, state = null, since = 0, selected = null;
const shown = {}; // плавное движение

async function j(url, opt) { const r = await fetch(url, opt); return r.json(); }

function drawMap() {
  const rnd = (x, y) => ((x * 73856093) ^ (y * 19349663)) % 7;
  for (let y = 0; y < map.h; y++) for (let x = 0; x < map.w; x++) {
    const t = map.tiles[y][x];
    ctx.fillStyle = COLORS[t]; ctx.fillRect(x * T, y * T, T, T);
    if (t === 3) { ctx.fillStyle = "#1f4420"; ctx.beginPath(); ctx.arc(x * T + 10, y * T + 9, 7 + rnd(x, y) % 3, 0, 7); ctx.fill(); }
    if (t === 4 && (x + y) % 2) { ctx.fillStyle = "#d6c068"; ctx.fillRect(x * T + 4, y * T + 3, 2, 13); ctx.fillRect(x * T + 12, y * T + 5, 2, 12); }
    if (t === 2) { ctx.fillStyle = "#3d74a8"; ctx.fillRect(x * T + (rnd(x, y) * 2), y * T + 8, 8, 2); }
    if (t === 8) { ctx.fillStyle = "#cfd8e3"; ctx.beginPath(); ctx.arc(x * T + 10, y * T + 10, 8, 0, 7); ctx.fill(); ctx.fillStyle = "#2f5f8f"; ctx.beginPath(); ctx.arc(x * T + 10, y * T + 10, 5, 0, 7); ctx.fill(); }
    if (t === 9) { ctx.fillStyle = "#e07a2a"; ctx.fillRect(x * T + 6, y * T + 9, 8, 6); }
  }
  ctx.font = "11px system-ui"; ctx.textAlign = "center";
  for (const p of Object.values(map.places)) {
    const [x, y] = p.pos;
    ctx.fillStyle = "rgba(0,0,0,.55)"; const w = ctx.measureText(p.name).width + 8;
    ctx.fillRect(x * T + 10 - w / 2, y * T - 16, w, 14);
    ctx.fillStyle = "#f0e6c8"; ctx.fillText(p.name, x * T + 10, y * T - 5);
  }
}

function bubble(x, y, text, italic) {
  ctx.font = (italic ? "italic " : "") + "12px system-ui";
  const words = text.split(" "), lines = []; let cur = "";
  for (const w of words) { if (ctx.measureText(cur + " " + w).width > 200 && cur) { lines.push(cur); cur = w; } else cur = cur ? cur + " " + w : w; }
  lines.push(cur);
  const show = lines.slice(0, 4); if (lines.length > 4) show[3] += "…";
  const bw = Math.max(...show.map(l => ctx.measureText(l).width)) + 12, bh = show.length * 15 + 8;
  const bx = Math.min(Math.max(4, x - bw / 2), cv.width - bw - 4), by = Math.max(4, y - bh - 14);
  ctx.fillStyle = italic ? "rgba(40,44,56,.92)" : "rgba(255,255,255,.95)";
  ctx.beginPath(); ctx.roundRect(bx, by, bw, bh, 6); ctx.fill();
  ctx.fillStyle = italic ? "#cfd6e4" : "#111"; ctx.textAlign = "left";
  show.forEach((l, i) => ctx.fillText(l, bx + 6, by + 16 + i * 15));
}

function frame() {
  if (!map || !state) return requestAnimationFrame(frame);
  drawMap();
  for (const a of state.agents) {
    const s = shown[a.id] || (shown[a.id] = { x: a.x, y: a.y });
    s.x += (a.x - s.x) * 0.15; s.y += (a.y - s.y) * 0.15;
    const px = s.x * T + 10, py = s.y * T + 10;
    ctx.fillStyle = "rgba(0,0,0,.35)"; ctx.beginPath(); ctx.ellipse(px, py + 8, 7, 3, 0, 0, 7); ctx.fill();
    ctx.fillStyle = a.sex === "ж" ? "#e0708a" : "#5a9de0";
    ctx.beginPath(); ctx.arc(px, py, 8, 0, 7); ctx.fill();
    ctx.lineWidth = a.id === selected ? 3 : 1.5; ctx.strokeStyle = a.id === selected ? "#ffd75e" : "#111"; ctx.stroke();
    ctx.fillStyle = "#fff"; ctx.font = "bold 11px system-ui"; ctx.textAlign = "center";
    ctx.fillText(a.name, px, py + 22);
    if (a.doing === "спит") { ctx.fillStyle = "#cfe"; ctx.fillText("z z", px + 12, py - 8); }
  }
  if (state.dark) { ctx.fillStyle = "rgba(8,12,40,.45)"; ctx.fillRect(0, 0, cv.width, cv.height); }
  for (const a of state.agents) {
    const s = shown[a.id]; const px = s.x * T + 10, py = s.y * T + 10;
    if (a.say) bubble(px, py, a.say, false);
    else if (a.thinking) bubble(px, py, "…думает…", true);
  }
  requestAnimationFrame(frame);
}

function bar(v, color) { return `<div class="bar"><i style="width:${Math.min(100, v)}%;background:${color}"></i></div>`; }
const esc = s => String(s ?? "").replace(/[&<>]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;" }[c]));
const relWord = v => v >= 50 ? "очень тепло" : v >= 20 ? "хорошо" : v > -20 ? "ровно" : v > -50 ? "настороженно" : "неприязненно";

async function showCard() {
  if (!selected) return;
  const d = await j("/api/agent?id=" + selected);
  if (d.error) return;
  const needs = Object.entries(d.needs).map(([k, v]) =>
    `<div class="row"><span>${k}</span><span class="dim">${v}</span></div>${bar(v, v > 70 ? "#d9534f" : v > 45 ? "#e0b44c" : "#5cb85c")}`).join("");
  const inv = Object.entries(d.inv).map(([k, v]) => `${k}: ${v}`).join(", ") || "ничего";
  const skills = Object.entries(d.skills).map(([k, v]) => `${k} ${Math.round(v * 100)}%`).join(", ") || "пока никаких";
  document.getElementById("card").innerHTML = `
    <h2>${esc(d.name)} <span class="dim">${d.sex === "ж" ? "женщина" : "мужчина"}, ${d.age}</span></h2>
    <div>Сейчас: <b>${esc(d.doing)}</b> <span class="t">${esc(d.how)}</span></div>
    ${d.thought ? `<h3>Мысль</h3><div class="thought">${esc(d.thought)}</div>` : ""}
    <h3>Тело и душа</h3>${needs}<div class="row"><span>самочувствие</span><span class="dim">${d.wellbeing}</span></div>
    <div>С собой: ${esc(inv)}</div><div>Навыки: ${esc(skills)}</div>
    ${d.about_me ? `<h3>Каким себя считает</h3><div>${esc(d.about_me)}</div>` : ""}
    <h3>Что понял(а) о жизни сам(а)</h3>
    ${d.lessons.length ? "<ul>" + d.lessons.map(l => `<li>${esc(l.text)} <span class="t">${esc(l.ago)}</span></li>`).join("") + "</ul>" : '<div class="dim">пока ничего — выводы приходят во сне, после прожитого дня</div>'}
    <h3>Отношения</h3>
    ${d.rel.length ? "<ul>" + d.rel.map(r => `<li>${esc(r.name)}${r.known_name ? "" : ' <span class="t">(имени не знает)</span>'} — ${relWord(r.v)} <span class="t">${r.v}</span></li>`).join("") + "</ul>" : '<div class="dim">ещё никого не встречал(а)</div>'}
    <h3>Привычки (чему научило тело)</h3>
    <ul>${d.habits.filter(h => h.n > 0).slice(0, 8).map(h => `<li>${esc(h.what)} <span class="t">оценка ${h.v}, раз: ${h.n}</span></li>`).join("") || '<li class="dim">ещё нет опыта</li>'}</ul>
    <h3>Знает места</h3><div>${esc(d.places.join(", "))}</div>
    <h3>Память</h3>
    <ul>${d.memory.map(m => `<li>${esc(m.text)} <span class="t">${esc(m.ago)}</span></li>`).join("")}</ul>`;
}

async function poll() {
  try {
    state = await j("/api/state?since=" + since);
    document.getElementById("clock").textContent = `День ${state.day}, ${state.time}${state.paused ? " — пауза" : ""}`;
    const L = state.llm;
    document.getElementById("llm").textContent = !L.on ? "разум: модель недоступна, живут привычками" :
      `разум: ${L.busy ? "думает" : "свободен"}, в очереди ${L.queue}, обдумываний ${L.calls}${L.secs ? `, ~${L.secs} с` : ""}`;
    document.getElementById("res").textContent = `в лесу ягод: ${state.res.berries}, в поле колосьев: ${state.res.grain}`;
    document.querySelectorAll("[data-speed]").forEach(b => b.classList.toggle("on", +b.dataset.speed === state.speed));
    document.getElementById("pause").textContent = state.paused ? "Продолжить" : "Пауза";
    const log = document.getElementById("log");
    for (const e of state.events) {
      since = Math.max(since, e.id);
      const div = document.createElement("div");
      div.innerHTML = `<span class="t">д${e.day} ${e.time}</span> ${esc(e.text)}`;
      log.prepend(div);
    }
    while (log.children.length > 300) log.lastChild.remove();
  } catch (e) { document.getElementById("clock").textContent = "нет связи с миром…"; }
  setTimeout(poll, 500);
}

cv.addEventListener("click", ev => {
  if (!state) return;
  const r = cv.getBoundingClientRect(), x = (ev.clientX - r.left) / T, y = (ev.clientY - r.top) / T;
  let best = null, bd = 1.5;
  for (const a of state.agents) { const s = shown[a.id]; const d = Math.hypot(s.x + .5 - x, s.y + .5 - y); if (d < bd) { bd = d; best = a.id; } }
  if (best) { selected = best; showCard(); }
});
document.querySelectorAll("[data-speed]").forEach(b => b.onclick = () =>
  j("/api/control", { method: "POST", body: JSON.stringify({ speed: +b.dataset.speed }) }));
document.getElementById("pause").onclick = () =>
  j("/api/control", { method: "POST", body: JSON.stringify({ pause: !state.paused }) });

(async () => {
  map = await j("/api/map");
  cv.width = map.w * T; cv.height = map.h * T;
  poll(); frame();
  setInterval(showCard, 2000);
})();
