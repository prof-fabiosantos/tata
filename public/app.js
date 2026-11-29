/* Tatá — mapa, estado dos dados, ficha e ranking. Lê só arquivos de public/data/ gerados pela ingestão.
   Princípio: sem dado, a interface diz que não há dado. Nunca mostra zero no lugar de uma fonte que falhou. */
(() => {
  "use strict";
  const BBOX = [-74.0, -18.1, -43.9, 5.3]; // Amazônia Legal (oeste, sul, leste, norte); igual a config/tata.json
  const FONTES = { sentinel3: "Sentinel-3 SLSTR", firms: "VIIRS (NASA FIRMS)" };
  const TZ = "America/Manaus";
  const estado = { janela: "24h", uf: "", camadas: new Set(), dados: null };
  let map;

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const dataHora = (iso) => iso ? new Date(iso).toLocaleString("pt-BR", { timeZone: TZ, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) + " (Manaus)" : "—";

  async function lerJSON(caminho) {
    const r = await fetch(caminho, { cache: "no-cache" });
    if (!r.ok) throw new Error(`${caminho}: HTTP ${r.status}`);
    return r.json();
  }

  function iniciarMapa() {
    map = L.map("mapa", { preferCanvas: true, zoomSnap: 0.5, minZoom: 4 });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 14,
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">colaboradores do OpenStreetMap</a>',
    }).addTo(map);
    map.fitBounds([[BBOX[1], BBOX[0]], [BBOX[3], BBOX[2]]], { padding: [6, 6] });
  }

  function renderEstado(e) {
    const el = $("#estado");
    if (!e) {
      el.innerHTML = '<span><b>A primeira ingestão ainda não rodou.</b> Ainda não há focos para mostrar.</span>';
      return;
    }
    const fontes = Object.entries(e.fontes || {}).map(([id, f]) => {
      const cls = f.status === "ok" ? "ok" : f.status === "parcial" ? "parcial" : "falha";
      const sats = (f.satelites || []).join(", ");
      const det = f.status === "ok" || f.status === "parcial"
        ? `${sats || "sem passagem"} · última passagem ${dataHora(f.ultima_passagem_utc)}`
        : "indisponível nesta atualização";
      return `<span class="fonte ${cls}" title="${esc(f.erro || "")}"><i></i>${esc(FONTES[id] || id)}: ${esc(det)}</span>`;
    }).join("");
    el.innerHTML = `<span class="quando">Atualizado em <b>${esc(dataHora(e.gerado_utc))}</b></span>${fontes}`;
  }

  function ligarControles() {
    document.querySelectorAll("[data-janela]").forEach((b) => b.addEventListener("click", () => {
      estado.janela = b.dataset.janela;
      document.querySelectorAll("[data-janela]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      desenhar();
    }));
    $("#selEstado").addEventListener("change", (ev) => { estado.uf = ev.target.value; desenhar(); });
    document.querySelectorAll("[data-camada]").forEach((c) => c.addEventListener("change", () => {
      c.checked ? estado.camadas.add(c.dataset.camada) : estado.camadas.delete(c.dataset.camada);
      desenhar();
    }));
  }

  function desenhar() {
    // Hexágonos, camadas de contexto e ranking entram com os dados da ingestão (etapas 5 a 8).
  }

  async function iniciar() {
    iniciarMapa();
    ligarControles();
    try {
      estado.dados = await lerJSON("data/estado.json");
    } catch {
      estado.dados = null;
    }
    renderEstado(estado.dados);
    desenhar();
  }

  document.addEventListener("DOMContentLoaded", iniciar);
})();
