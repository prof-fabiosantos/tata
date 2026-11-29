/* Agente do Tatá (base: assistente do Mirá): envia a pergunta e o contexto do mapa para /api/agente e
   mostra a resposta, as áreas citadas e a trilha de decisão. A conversa fica só na memória da página. */
(function () {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const SUGESTOES = [
    "Onde está pior nas últimas 24 horas?",
    "Quantos focos houve em Lábrea esta semana?",
    "Os focos estão aumentando em Altamira?",
    "Tem foco perto de -8,76, -63,90?",
    "Por que esta área tem essa faixa?",
    "O que é um foco de calor?",
  ];
  const pct = (v) => (typeof v === "number" ? Math.round(v * 100) + "%" : "—");
  const INTENCOES = {
    focos_municipio: "focos num município", focos_perto: "focos perto de um ponto", areas_criticas: "áreas críticas",
    tendencia: "tendência", explicar_area: "explicar a área selecionada", como_funciona: "como o Tatá funciona", fora_do_tema: "fora do tema",
  };

  function el(tag, cls, texto) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (texto != null) e.textContent = texto;
    return e;
  }

  function addMsg(texto, quem, meta) {
    const d = el("div", "msg " + quem, texto);
    if (meta) d.appendChild(el("span", "meta", meta));
    $("msgs").appendChild(d);
    $("msgs").scrollTop = $("msgs").scrollHeight;
    return d;
  }

  function item(cls, titulo, linhas) {
    const li = el("li", cls);
    li.appendChild(el("b", null, titulo));
    linhas.filter(Boolean).forEach((l) => li.appendChild(el("div", null, l)));
    return li;
  }

  function renderTrilha(trilha) {
    const ul = $("trail"); ul.innerHTML = "";
    trilha.forEach((t) => {
      if (t.etapa === "Jev interpreta a pergunta") {
        ul.appendChild(item("ok", t.etapa + (t.simulado ? " (simulado)" : ""), [
          `Intenção: ${INTENCOES[t.intencao] || t.intencao} (confiança ${pct(t.confianca_intencao)})`,
          `Período: ${t.janela === "nao_especificado" ? "não dito (usa o do mapa)" : t.janela}`]));
      } else if (t.etapa === "Código consulta os dados") {
        ul.appendChild(item("ok", t.etapa, [`Ferramenta: ${t.ferramenta}`,
          t.municipios_citados.length ? `Municípios citados: ${t.municipios_citados.join(", ")}` : null,
          t.area_do_mapa ? "Usou a área selecionada no mapa" : null]));
      } else if (t.etapa === "Servidor confere o texto") {
        ul.appendChild(item("fix", t.etapa, [`Texto do Gemini descartado: números sem fonte (${t.numeros_sem_fonte.join(", ")}). Usada a versão de modelo.`]));
      } else if (t.etapa === "Gemini redige; servidor confere") {
        ul.appendChild(item("ok", t.etapa, ["Todos os números do texto conferem com os dados."]));
      } else if (t.etapa === "Gemini") {
        ul.appendChild(item("fix", "Gemini indisponível", [t.erro, "Usada a versão de modelo."]));
      } else if (t.etapa === "Código") {
        ul.appendChild(item("stop", "Regra do servidor", [t.decisao]));
      }
    });
  }

  async function perguntar(texto) {
    const ctx = window.tataApp ? window.tataApp.contexto() : {};
    addMsg(texto, "eu");
    const pend = addMsg("Consultando os dados…", "agente");
    $("askBtn").disabled = true;
    try {
      const r = await fetch("api/agente", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ pergunta: texto, ...ctx }),
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(typeof j.detail === "string" ? j.detail : `Erro ${r.status}`);
      pend.remove();
      const fonte = { gemini: "redigido pelo Gemini e conferido", template: "texto de modelo", fixo: "resposta fixa" }[j.fonte_texto];
      const m = addMsg(j.resposta, "agente", fonte);
      const acoes = el("div", "acoes");
      (j.locais || []).forEach((l) => {
        const b = el("button", "btn", l.rotulo);
        b.type = "button";
        b.addEventListener("click", () => { location.hash = `h3=${l.hexagono}&janela=${l.janela}`; $("mapa-sec").scrollIntoView({ behavior: "smooth" }); });
        acoes.appendChild(b);
      });
      if (acoes.childNodes.length) m.insertBefore(acoes, m.querySelector(".meta"));
      renderTrilha(j.trilha);
    } catch (e) {
      pend.textContent = "Não consegui responder agora. " + e.message;
    } finally {
      $("askBtn").disabled = false;
    }
  }

  async function init() {
    SUGESTOES.forEach((s) => {
      const b = el("button", "chip", s);
      b.type = "button";
      b.addEventListener("click", () => perguntar(s));
      $("chips").appendChild(b);
    });
    $("askForm").addEventListener("submit", (e) => {
      e.preventDefault();
      const t = $("q").value.trim();
      if (t.length < 2) return;
      $("q").value = "";
      perguntar(t);
    });
    try {
      const r = await fetch("api/status");
      if (!r.ok) throw 0;
      const s = await r.json();
      $("agStatus").textContent = `Interpretação: ${s.jev === "TypeSafe" ? "Jev (TypeSafe)" : "Jev simulado"} · Redação: ${s.redacao === "Gemini" ? "Gemini" : "texto de modelo"}. A conversa não é guardada.`;
    } catch (e) {
      $("agStatus").textContent = "Agente indisponível neste endereço. Localmente, abra o site pelo servidor (uvicorn api.index:app).";
      $("askBtn").disabled = true;
    }
  }
  init();
})();
