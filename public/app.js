/* Tatá — mapa, estado dos dados, ficha e ranking. Lê só arquivos de public/data/ gerados pela ingestão.
   Princípio: sem dado, a interface diz que não há dado. Nunca mostra zero no lugar de uma fonte que falhou. */
(() => {
  "use strict";
  const BBOX = [-74.0, -18.1, -43.9, 5.3]; // Amazônia Legal (oeste, sul, leste, norte); igual a config/tata.json
  const TZ = "America/Manaus";
  const ZOOM_RES6 = 7; // a partir deste zoom, hexágonos de ~36 km² (res. 6); antes, ~250 km² (res. 5)
  const FONTE_NOME = { sentinel3: "Sentinel-3 SLSTR", firms: "VIIRS (NASA FIRMS)" };
  const SAT_BIT = { "Sentinel-3A": 1, "Sentinel-3B": 2, "S-NPP": 4, "NOAA-20": 8, "NOAA-21": 16 };
  const JANELA_TXT = { "24h": "últimas 24 horas", "7d": "últimos 7 dias", "30d": "últimos 30 dias" };
  const UF_NOME = { AC: "Acre", AM: "Amazonas", AP: "Amapá", MA: "Maranhão", MT: "Mato Grosso", PA: "Pará", RO: "Rondônia", RR: "Roraima", TO: "Tocantins" };
  const COR_FAIXA = ["--r0", "--r1", "--r2", "--r3"];
  const DETER_GRUPO = { desmatamento: { nome: "Desmatamento", cor: "--deter" }, degradacao: { nome: "Degradação", cor: "--warn" }, queimada: { nome: "Cicatriz de queimada", cor: "--muted" } };
  const JEV_TXT = { confirmada: "o Jev escolheu a mesma faixa da regra", corrigida: "o Jev escolheu outra faixa; vale a regra", regra: "Jev indisponível nesta atualização; faixa pela regra", simulado: "Jev em modo simulado; faixa pela regra" };

  const st = { janela: "24h", uf: "", camadas: new Set(), estado: null, municipios: [], faixas: [], hex: {}, sel: null };
  const cache = new Map();
  let map, camadaHex, camadaSel, camadaEstados, camadaFocos, camadaTI, camadaUC, camadaDeter;

  const DADOS = window.TATA_DADOS || "data/";
  const FIXOS = /^contexto\/(.*\.geojson|municipios\.json|meta\.json)$/;
  const url = (p) => (FIXOS.test(p) ? "data/" : DADOS) + p; // camadas fixas no site; o resto no Blob
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const cor = (v) => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  const num = (v, casas = 0) => v == null ? "—" : Number(v).toLocaleString("pt-BR", { minimumFractionDigits: casas, maximumFractionDigits: casas });
  const dataHora = (d) => d ? new Date(d).toLocaleString("pt-BR", { timeZone: TZ, day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) + " (Manaus)" : "—";
  const deMinuto = (m) => m == null ? null : new Date(m * 60000);
  const dataBR = (iso) => iso ? iso.slice(8, 10) + "/" + iso.slice(5, 7) + "/" + iso.slice(0, 4) : "—";
  const sats = (mask) => Object.entries(SAT_BIT).filter(([, b]) => mask & b).map(([s]) => s);

  async function lerJSON(caminho, opcional = false) {
    if (cache.has(caminho)) return cache.get(caminho);
    const p = fetch(url(caminho), { cache: "no-cache" }).then((r) => {
      if (!r.ok) { if (opcional && r.status === 404) return null; throw new Error(`${caminho}: HTTP ${r.status}`); }
      return r.json();
    });
    cache.set(caminho, p);
    p.catch(() => cache.delete(caminho));
    return p;
  }

  // ---------- estado das fontes ----------
  function renderEstado(e) {
    const el = $("#estado");
    if (!e) { el.innerHTML = "<span><b>A primeira ingestão ainda não rodou.</b> Ainda não há focos para mostrar.</span>"; return; }
    const fontes = Object.entries(e.fontes).map(([id, f]) => {
      const cls = f.status === "ok" ? "ok" : f.status === "parcial" ? "parcial" : "falha";
      let det;
      if (f.status === "falha") det = "indisponível nesta atualização";
      else if (!f.satelites || !f.satelites.length) det = f.aviso || "nenhum foco no período";
      else det = `${f.satelites.join(", ")} · última passagem ${dataHora(f.ultima_passagem_utc)}`;
      return `<span class="fonte ${cls}" title="${esc(f.erro || "")}"><i></i>${esc(FONTE_NOME[id] || id)}: ${esc(det)}</span>`;
    }).join("");
    const d = e.deter || {};
    const deter = d.status === "falha" ? '<span class="fonte falha"><i></i>DETER: indisponível</span>'
      : `<span class="fonte ${d.status === "ok" ? "ok" : "parcial"}"><i></i>DETER: alertas até ${esc(dataBR(d.ultimo_alerta))}</span>`;
    el.innerHTML = `<span class="quando">Atualizado em <b>${esc(dataHora(e.gerado_utc))}</b></span>${fontes}${deter}`;
  }

  function renderNumeros() {
    const e = st.estado, el = $("#numeros");
    if (!e) { el.hidden = true; return; }
    const lin = linhasVisiveis(dadosHex(6));
    const focos = lin.reduce((s, i) => s + st.hex[6].focos[i], 0);
    const altos = lin.filter((i) => st.hex[6].faixa[i] >= 2).length;
    const det = lin.filter((i) => st.hex[6].deter[i] & 1).length;
    const onde = st.uf ? UF_NOME[st.uf] : "Amazônia Legal";
    el.hidden = false;
    el.innerHTML = `
      <div><b>${num(focos)}</b><span>focos de calor nas ${JANELA_TXT[st.janela]} · ${esc(onde)}</span></div>
      <div><b>${num(altos)}</b><span>áreas (~36 km²) em atenção alta ou crítica</span></div>
      <div><b>${num(det)}</b><span>áreas com foco e desmatamento recente (DETER, 90 dias)</span></div>
      <div><b>${esc((e.satelites_que_contribuiram || []).length)}</b><span>satélites contribuíram: ${esc((e.satelites_que_contribuiram || []).join(", ") || "nenhum")}</span></div>`;
  }

  // ---------- hexágonos ----------
  function dadosHex(res) { return st.hex[res]; }
  function linhasVisiveis(d) {
    if (!d) return [];
    const out = [];
    for (let i = 0; i < d.h3.length; i++) {
      if (st.uf && (d.mun[i] < 0 || st.municipios[d.mun[i]].uf !== st.uf)) continue;
      out.push(i);
    }
    return out;
  }

  async function carregarJanela() {
    const [r5, r6, mun] = await Promise.all([
      lerJSON(`hex_${st.janela}_r5.json`), lerJSON(`hex_${st.janela}_r6.json`), lerJSON(`municipios_${st.janela}.json`)]);
    st.hex = { 5: r5, 6: r6 };
    st.ranking = mun.municipios;
  }

  function desenharHex() {
    const res = map.getZoom() >= ZOOM_RES6 ? 6 : 5;
    const d = dadosHex(res);
    camadaHex.clearLayers();
    if (!d) return;
    const cores = COR_FAIXA.map(cor);
    for (const i of linhasVisiveis(d)) {
      const f = d.faixa[i];
      const p = L.polygon(h3.cellToBoundary(d.h3[i]), {
        renderer: canvas, weight: 0.4, color: cores[f], fillColor: cores[f], fillOpacity: 0.45 + 0.15 * f, interactive: true,
      });
      p.on("click", () => selecionar(res, i));
      camadaHex.addLayer(p);
    }
    $("#legenda").innerHTML = st.faixas.map((fx, k) => `<span><i style="background:${cores[k]}"></i>${esc(fx.nome)}</span>`).join("")
      + `<span>· hexágonos de ${res === 6 ? "~36 km²" : "~250 km² (aproxime para ver ~36 km²)"}</span>`;
  }

  function selecionar(res, i) {
    const d = dadosHex(res);
    st.sel = { res, h3: d.h3[i] };
    camadaSel.clearLayers();
    camadaSel.addLayer(L.polygon(h3.cellToBoundary(d.h3[i]), { renderer: canvas, weight: 3, color: cor("--ink"), fill: false, interactive: false }));
    renderFicha(res, i);
  }

  function linhaArea(rotulo, situacao, nome, disponivel = true) {
    if (!disponivel) return `<dt>${rotulo}</dt><dd>camada indisponível</dd>`;
    const t = situacao === 2 ? `dentro: ${esc(nome)}` : situacao === 1 ? `a até ${num(st.estado.contexto.raio_km)} km: ${esc(nome)}` : "não";
    return `<dt>${rotulo}</dt><dd>${t}</dd>`;
  }

  function renderFicha(res, i) {
    const d = dadosHex(res), fx = st.faixas[d.faixa[i]], m = st.municipios[d.mun[i]];
    const deter = Object.entries({ desmatamento: 1, degradacao: 2, queimada: 4 }).filter(([, b]) => d.deter[i] & b).map(([g]) => DETER_GRUPO[g].nome);
    const tend = d.tend[i];
    const tendTxt = tend ? `${num(tend[0])} focos nos últimos 7 dias contra ${num(tend[1])} nos 7 anteriores` : "ainda sem 14 dias de histórico";
    const p = d.perfil[i]; // p<intensidade><deter><ti/uc><tendência>
    const intensidade = ["baixa", "média", "alta"][Number(p[1])];
    $("#ficha").innerHTML = `
      <p class="eyebrow">Área de ${res === 6 ? "~36" : "~250"} km² · ${esc(JANELA_TXT[st.janela])}</p>
      <h2>${esc(m ? `${m.nome} (${m.uf})` : "Município não identificado")}</h2>
      <span class="pill" style="color:${d.faixa[i] >= 2 ? cor("--t-r" + d.faixa[i]) : cor("--ink")};background:${cor(COR_FAIXA[d.faixa[i]])}33">Atenção ${esc(fx.nome.toLowerCase())}</span>
      ${d.deter[i] & 1 ? `<p class="alerta">Foco perto de desmatamento recente: alerta DETER de desmatamento até ${esc(dataBR(d.deter_ultimo[i]))} nesta área.</p>` : ""}
      <dl class="kv">
        <dt>Focos de calor</dt><dd>${num(d.focos[i])} <span class="sub">(${num(d.deteccoes[i])} detecções)</span></dd>
        <dt>Potência (FRP)</dt><dd>${d.frp_max[i] == null ? "não informada" : `máx. ${num(d.frp_max[i], 1)} MW · soma ${num(d.frp_soma[i], 1)} MW`}</dd>
        <dt>Satélites</dt><dd>${esc(sats(d.sat[i]).join(", "))}</dd>
        <dt>Último foco</dt><dd>${esc(dataHora(deMinuto(d.ultimo[i])))}</dd>
        ${linhaArea("Terra indígena", d.ti[i], d.ti_nome[i], st.estado.contexto.ti_disponivel)}
        ${linhaArea("Unidade de conservação", d.uc[i], d.uc_nome[i])}
        <dt>DETER (90 dias)</dt><dd>${deter.length ? esc(deter.join(", ")) : "sem alerta"}</dd>
        <dt>Tendência</dt><dd>${esc(tendTxt)}</dd>
      </dl>
      <h3>Por que esta faixa</h3>
      <p class="sub">Intensidade ${esc(intensidade)}${p[2] === "1" ? " · desmatamento recente" : ""}${p[3] === "1" ? " · terra indígena ou unidade de conservação" : ""}${p[4] === "1" ? " · focos em alta" : ""}. Regra na página <a href="sobre.html#faixas">Sobre</a>; ${esc(JEV_TXT[d.jev[i]] || d.jev[i])}.</p>
      <p class="aviso">Foco de calor é um ponto quente visto do satélite, não a confirmação de um incêndio. Nuvens escondem focos, e cada satélite só vê o que queima na hora da passagem.</p>`;
  }

  // ---------- camadas ----------
  async function alternarCamadas() {
    const quer = (n) => st.camadas.has(n);
    if (quer("focos") && !camadaFocos) {
      const f = await lerJSON("focos_24h.json");
      camadaFocos = L.layerGroup();
      const cf = cor("--foco"), cb = cor("--foco-borda");
      for (const [lat, lon, frp, sat, minuto] of f.pontos) {
        L.circleMarker([lat, lon], { renderer: canvas, radius: 2.5, weight: 0.6, color: cb, fillColor: cf, fillOpacity: 0.9 })
          .bindTooltip(`${esc(sats(sat).join(", "))} · ${esc(dataHora(deMinuto(minuto)))}${frp == null ? "" : ` · ${num(frp, 1)} MW`}`)
          .addTo(camadaFocos);
      }
    }
    if (quer("ti") && !camadaTI) camadaTI = await geo("contexto/ti.geojson", "--ti", (p) => `${p.nome}${p.etnia ? ` · ${p.etnia}` : ""}${p.fase ? ` · ${p.fase}` : ""}`);
    if (quer("uc") && !camadaUC) camadaUC = await geo("contexto/uc.geojson", "--uc", (p) => `${p.nome} · ${p.categoria}`);
    if (quer("deter") && !camadaDeter) {
      const d = await lerJSON("contexto/deter.json");
      camadaDeter = L.layerGroup();
      for (const [lat, lon, g, data, area] of d.pontos) {
        L.circleMarker([lat, lon], { renderer: canvas, radius: 2, weight: 0, fillColor: cor(DETER_GRUPO[g].cor), fillOpacity: 0.8 })
          .bindTooltip(`DETER · ${esc(DETER_GRUPO[g].nome)} · ${esc(dataBR(data))} · ${num(area, 2)} km²`).addTo(camadaDeter);
      }
    }
    for (const [n, c] of [["focos", camadaFocos], ["ti", camadaTI], ["uc", camadaUC], ["deter", camadaDeter]]) {
      if (!c) continue;
      quer(n) ? c.addTo(map) : c.remove();
    }
    if (camadaFocos && quer("focos")) camadaFocos.eachLayer((l) => l.bringToFront());
  }

  async function geo(caminho, corVar, rotulo) {
    const g = await lerJSON(caminho);
    return L.geoJSON(g, {
      renderer: canvas, interactive: true,
      style: { color: cor(corVar), weight: 1, fillColor: cor(corVar), fillOpacity: 0.08 },
      onEachFeature: (f, l) => l.bindTooltip(esc(rotulo(f.properties)), { sticky: true }),
    });
  }

  // ---------- ranking ----------
  function renderRanking() {
    const el = $("#ranking");
    const lista = (st.ranking || []).filter((m) => !st.uf || m.uf === st.uf).slice(0, 20);
    $("#munSub").textContent = `Focos de calor nas ${JANELA_TXT[st.janela]}${st.uf ? ` · ${UF_NOME[st.uf]}` : " · Amazônia Legal"}. Toque num município para ver no mapa.`;
    if (!lista.length) { el.innerHTML = '<p class="vazio">Nenhum foco nesta janela e neste recorte.</p>'; return; }
    el.innerHTML = `<table><thead><tr><th>#</th><th>Município</th><th>UF</th><th class="n">Focos</th><th class="n">Alta + crítica</th><th class="n">FRP somado (MW)</th><th>Último foco</th></tr></thead><tbody>
      ${lista.map((m, k) => `<tr data-mun="${esc(m.codigo)}"><td>${k + 1}</td><td>${esc(m.nome)}</td><td>${esc(m.uf)}</td><td class="n">${num(m.focos)}</td>
        <td class="n">${num((m.por_faixa.alta || 0) + (m.por_faixa.critica || 0))}</td><td class="n">${num(m.frp_soma, 0)}</td><td>${esc(dataHora(deMinuto(m.ultimo)))}</td></tr>`).join("")}
      </tbody></table>`;
    el.querySelectorAll("tr[data-mun]").forEach((tr) => tr.addEventListener("click", () => irParaMunicipio(tr.dataset.mun)));
  }

  function irParaMunicipio(codigo) {
    const d = dadosHex(6), idx = st.municipios.findIndex((m) => m.codigo === codigo);
    const pts = [];
    for (let i = 0; i < d.h3.length; i++) if (d.mun[i] === idx) pts.push(...h3.cellToBoundary(d.h3[i]));
    if (!pts.length) return;
    map.fitBounds(L.latLngBounds(pts), { padding: [20, 20], maxZoom: 9 });
    $("#mapa-sec").scrollIntoView({ behavior: "smooth" });
  }

  // ---------- estados ----------
  async function desenharEstados() {
    const g = await lerJSON("contexto/estados.geojson", true);
    if (!g) return;
    camadaEstados = L.geoJSON(g, {
      renderer: canvas, interactive: false,
      style: (f) => ({ color: cor("--ink"), weight: f.properties.uf === "AM" ? 2.2 : 0.8, opacity: f.properties.uf === "AM" ? 0.85 : 0.45, fill: false }),
    }).addTo(map);
    st.estadosGeo = g;
  }

  function enquadrar() {
    if (st.uf && st.estadosGeo) {
      const f = st.estadosGeo.features.find((x) => x.properties.uf === st.uf);
      if (f) return map.fitBounds(L.geoJSON(f).getBounds(), { padding: [10, 10] });
    }
    map.fitBounds([[BBOX[1], BBOX[0]], [BBOX[3], BBOX[2]]], { padding: [6, 6] });
  }

  // ---------- controles ----------
  function ligarControles() {
    document.querySelectorAll("[data-janela]").forEach((b) => b.addEventListener("click", async () => {
      st.janela = b.dataset.janela;
      document.querySelectorAll("[data-janela]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      await atualizar();
    }));
    $("#selEstado").addEventListener("change", async (ev) => { st.uf = ev.target.value; enquadrar(); await atualizar(); });
    document.querySelectorAll("[data-camada]").forEach((c) => c.addEventListener("change", async () => {
      c.checked ? st.camadas.add(c.dataset.camada) : st.camadas.delete(c.dataset.camada);
      try { await alternarCamadas(); } catch (e) { c.checked = false; st.camadas.delete(c.dataset.camada); alert("Não foi possível carregar a camada agora."); }
    }));
  }

  async function atualizar() {
    if (!st.estado) return;
    await carregarJanela();
    desenharHex();
    renderNumeros();
    renderRanking();
    camadaSel.clearLayers();
    if (st.sel) {
      const d = dadosHex(st.sel.res), i = d.h3.indexOf(st.sel.h3);
      if (i >= 0) selecionar(st.sel.res, i);
      else $("#ficha").innerHTML = `<p class="vazio">A área selecionada não tem focos nas ${esc(JANELA_TXT[st.janela])}.</p>`;
    }
  }

  let canvas;
  async function iniciar() {
    map = L.map("mapa", { preferCanvas: true, zoomSnap: 0.5, minZoom: 3 });
    canvas = L.canvas({ padding: 0.3 });
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 14, attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">colaboradores do OpenStreetMap</a>',
    }).addTo(map);
    camadaHex = L.layerGroup().addTo(map);
    camadaSel = L.layerGroup().addTo(map);
    enquadrar();
    ligarControles();
    let ultimaRes = map.getZoom() >= ZOOM_RES6 ? 6 : 5;
    map.on("zoomend", () => { const r = map.getZoom() >= ZOOM_RES6 ? 6 : 5; if (r !== ultimaRes) { ultimaRes = r; desenharHex(); } });
    try { st.estado = await lerJSON("estado.json", true); } catch { st.estado = null; }
    renderEstado(st.estado);
    if (!st.estado) return;
    st.faixas = st.estado.parametros.risco.faixas;
    if (!st.estado.contexto.ti_disponivel) {
      const c = document.querySelector('[data-camada="ti"]');
      c.disabled = true;
      c.parentElement.title = "Camada da FUNAI ainda não carregada";
      c.parentElement.append(" (em breve)");
    }
    st.municipios = await lerJSON("contexto/municipios.json");
    await desenharEstados();
    await atualizar();
    abrirDoLink();
    window.addEventListener("hashchange", abrirDoLink);
  }

  // Link direto para uma área: #h3=<hexágono res. 6 ou 5>[&janela=7d]. Usado também pelo agente.
  async function abrirDoLink() {
    const q = new URLSearchParams(location.hash.slice(1));
    const cel = q.get("h3");
    if (q.get("janela") && JANELA_TXT[q.get("janela")] && q.get("janela") !== st.janela) {
      st.janela = q.get("janela");
      document.querySelectorAll("[data-janela]").forEach((x) => x.setAttribute("aria-pressed", String(x.dataset.janela === st.janela)));
      await atualizar();
    }
    if (!cel || !h3.isValidCell(cel)) return;
    const res = h3.getResolution(cel) === 5 ? 5 : 6;
    const i = dadosHex(res).h3.indexOf(cel);
    map.fitBounds(L.latLngBounds(h3.cellToBoundary(cel)), { maxZoom: res === 6 ? 9 : 7 });
    if (i >= 0) selecionar(res, i);
    else $("#ficha").innerHTML = `<p class="vazio">Esta área não tem focos nas ${esc(JANELA_TXT[st.janela])}.</p>`;
  }

  // Contexto que o agente envia junto com a pergunta
  window.tataApp = { contexto: () => ({ hexagono: st.sel ? st.sel.h3 : null, janela: st.janela, uf: st.uf || null }) };

  document.addEventListener("DOMContentLoaded", () => iniciar().catch((e) => {
    console.error(e);
    $("#estado").innerHTML = "<span><b>Não foi possível carregar os dados agora.</b> Tente de novo em alguns minutos.</span>";
  }));
})();
