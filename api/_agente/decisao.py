"""O agente do Tatá: o Jev interpreta, o código consulta os dados, o Gemini redige.

Fluxo de uma pergunta (mesmo padrão do Mirá e do Akub)
  1. Jev: intenção e janela de tempo.
  2. Código: acha município, estado ou coordenadas no texto (ou usa a área selecionada no mapa) e
     chama a ferramenta: focos_por_municipio, focos_perto_de, hexagonos_criticos, tendencia ou area.
     Junta sempre as fontes (satélites e horário da última passagem) e os limites do dado.
  3. Gemini: redige SOMENTE com esses FATOS, citando a fonte e o horário da passagem.
  4. Servidor: confere cada número do texto contra os fatos; se algum não tiver fonte, o texto é
     descartado e vai a versão de modelo (template), também completa.
"""
import os
import re

import h3

from . import dados, gemini, jev

LIMIAR_CONFIANCA = float(os.getenv("LIMIAR_CONFIANCA", "0.5"))
RAIO_PADRAO_KM = 25

PERGUNTAS = {
    "intencao": {
        "type": "choice",
        "instructions": ("Qual é a intenção principal da mensagem enviada ao Tatá, um mapa de focos de calor detectados por "
                         "satélite na Amazônia Legal? O contexto diz se a pessoa selecionou uma área do mapa."),
        "criteria": {
            "focos_municipio": "Quer saber quantos focos de calor há num município, cidade ou estado, ou como está a situação lá.",
            "focos_perto": "Quer saber se há focos perto de um ponto, de coordenadas, de onde está ou da área selecionada.",
            "areas_criticas": "Quer saber quais áreas ou municípios estão em atenção crítica ou alta, ou onde está pior.",
            "tendencia": "Quer saber se os focos estão aumentando ou diminuindo, ou comparar com a semana anterior.",
            "explicar_area": "Quer entender a área selecionada no mapa: por que tem essa faixa, o que significa, o que há ali.",
            "como_funciona": "Pergunta como o Tatá funciona: fontes, satélites, faixas, foco de calor, limitações, atualização.",
            "fora_do_tema": "Não é sobre fogo, focos de calor, queimadas, desmatamento ou o mapa do Tatá.",
        },
    },
    "janela": {
        "type": "choice",
        "instructions": "A que período a pergunta se refere?",
        "criteria": {
            "24h": "Hoje, agora, últimas horas, ontem ou últimas 24 horas.",
            "7d": "Esta semana ou últimos 7 dias.",
            "30d": "Este mês ou últimos 30 dias.",
            "nao_especificado": "Não diz o período.",
        },
    },
}

METODO = {
    "o_que_e": "mapa de focos de calor detectados por satélite na Amazônia Legal, cruzados com terras indígenas, unidades de conservação e desmatamento recente",
    "fontes": "Sentinel-3 SLSTR, produto FRP (Copernicus, pixel de cerca de 1 km) e VIIRS dos satélites S-NPP, NOAA-20 e NOAA-21 (NASA FIRMS, pixel de 375 m); DETER (INPE) para desmatamento; FUNAI, CNUC/MMA e IBGE para o contexto",
    "areas": "a região é dividida em hexágonos de cerca de 36 km² (grade H3)",
    "focos_repetidos": "detecções de satélites diferentes a menos de 1 km e 1 hora uma da outra contam como um foco só",
    "faixas": "baixa, moderada, alta ou crítica, pela soma de pontos de intensidade dos focos, alerta DETER de desmatamento em 90 dias, terra indígena ou unidade de conservação a até 10 km e tendência de alta; o Jev escolhe a faixa e o servidor confere pela regra",
    "atualizacao": "algumas vezes por dia, depois das passagens dos satélites",
}

INSTRUCOES = """Você é o assistente do Tatá, um mapa de focos de calor detectados por satélite na Amazônia Legal.
Regras:
- Responda em português do Brasil, em no máximo 6 frases, tom claro e direto, sem saudação.
- Use SOMENTE os FATOS fornecidos. Não invente números, lugares, datas, causas nem responsáveis.
- Escreva números como nos fatos (vírgula decimal, ponto de milhar). Não faça contas.
- Diga "focos de calor", nunca "incêndios" ou "queimadas confirmadas". Não atribua causa ao fogo.
- Cite sempre de onde vem o dado: o satélite ou a fonte e o horário da última passagem, como nos fatos.
- Se uma fonte estiver indisponível, diga isso.
- Termine com uma limitação relevante dos fatos (por exemplo, nuvens escondem focos, ou foco não é incêndio confirmado).
- Se os fatos trazem uma observação, respeite-a."""


def _conf(a):
    return (a or {}).get("confidence") or 0


def _janela(escolha, contexto):
    if escolha in dados.JANELAS:
        return escolha
    j = (contexto or {}).get("janela")
    return j if j in dados.JANELAS else "24h"


def responder(pergunta: str, contexto: dict | None = None) -> dict:
    contexto = contexto or {}
    trilha = []
    hexsel = contexto.get("hexagono")
    if hexsel and not h3.is_valid_cell(hexsel):
        raise ValueError("Área do mapa inválida")
    estado_jev = {"pergunta": pergunta, "area_selecionada_no_mapa": bool(hexsel)}

    # 1. Jev
    j = jev.perguntar(str(estado_jev), PERGUNTAS)
    a = j["answers"]
    intencao, janela_jev = a["intencao"]["choice"], a["janela"]["choice"]
    janela = _janela(janela_jev, contexto)
    trilha.append({"etapa": "Jev interpreta a pergunta", "modelo": j["model"], "simulado": j["simulado"],
                   "intencao": intencao, "confianca_intencao": _conf(a["intencao"]), "janela": janela_jev})
    if intencao == "fora_do_tema" and _conf(a["intencao"]) >= LIMIAR_CONFIANCA:
        trilha.append({"etapa": "Código", "decisao": "fora do tema: resposta fixa"})
        return {"resposta": "Eu só respondo sobre os focos de calor na Amazônia Legal mostrados no Tatá. Pergunte, por exemplo, "
                            "quantos focos houve em Lábrea nas últimas 24 horas.", "trilha": trilha, "fonte_texto": "fixo", "locais": []}

    # 2. Código escolhe a ferramenta
    muns = dados.achar_municipios(pergunta)
    uf = dados.achar_uf(pergunta) or contexto.get("uf") or None
    coords = dados.achar_coordenadas(pergunta)
    fatos, ferramenta, locais = {}, None, []
    try:
        if intencao == "como_funciona":
            ferramenta, fatos["metodo"] = "método", METODO
        elif intencao == "tendencia" and muns:
            ferramenta = f"tendencia({muns[0]['nome']})"
            fatos["tendencia"] = dados.tendencia(muns[0]["codigo"])
        elif intencao == "tendencia":
            e = dados.estado()["tendencia"]
            ferramenta = "tendencia(Amazônia Legal)"
            fatos["tendencia"] = ({"recorte": "Amazônia Legal", "ultimos_7_dias": dados.br(e["recentes"]), "7_dias_anteriores": dados.br(e["anteriores"])}
                                  if e["base_suficiente"] else
                                  {"recorte": "Amazônia Legal", "observacao": f"ainda não há 14 dias de histórico (há {dados.br(e['dias_de_historico'])})"})
        elif intencao == "focos_perto" and (coords or hexsel):
            lat, lon = coords or h3.cell_to_latlng(hexsel)
            ferramenta = f"focos_perto_de({lat:.2f}, {lon:.2f}, {RAIO_PADRAO_KM} km, {janela})"
            fatos["focos_perto"] = dados.focos_perto_de(lat, lon, RAIO_PADRAO_KM, janela)
        elif intencao == "explicar_area" and hexsel:
            ferramenta = f"area({hexsel}, {janela})"
            fatos["area"] = dados.area(hexsel, janela) or {"observacao": f"a área selecionada não tem focos nas {dados.JANELAS[janela]}"}
        elif muns:
            ferramenta = f"focos_por_municipio({', '.join(m['nome'] for m in muns[:2])}, {janela})"
            fatos["municipios"] = [dados.focos_por_municipio(m["codigo"], janela) for m in muns[:2]]
        else:  # áreas críticas, estado citado ou pergunta geral
            ferramenta = f"hexagonos_criticos({janela}{', ' + uf if uf else ''})"
            fatos["areas_criticas"] = dados.hexagonos_criticos(janela, uf)
        fatos["fontes"] = dados.fontes()
    except dados.SemDados as e:
        trilha.append({"etapa": "Código", "decisao": f"sem dados: {e}"})
        return {"resposta": "Os dados do Tatá ainda não foram gerados, então não tenho como responder agora.",
                "trilha": trilha, "fonte_texto": "fixo", "locais": []}
    fatos["limites"] = dados.LIMITES
    for bloco in fatos.values():
        for item in (bloco if isinstance(bloco, list) else [bloco]):
            if isinstance(item, dict):
                for x in item.get("areas_de_destaque", []):
                    if any(l["hexagono"] == x["area"] for l in locais):
                        continue
                    # focos e faixa no rótulo: várias áreas do mesmo município ficam distinguíveis
                    locais.append({"rotulo": f"Ver no mapa: {x['municipio']} · {x['focos']} focos · {x['faixa_de_atencao'].lower()}",
                                   "hexagono": x["area"], "janela": janela})
    trilha.append({"etapa": "Código consulta os dados", "ferramenta": ferramenta, "janela": janela,
                   "municipios_citados": [m["nome"] for m in muns], "uf": uf, "coordenadas": coords, "area_do_mapa": hexsel})

    # 3. Gemini e 4. conferência
    texto, fonte = None, "template"
    if gemini.ativo():
        try:
            bruto = gemini.redigir(INSTRUCOES, f"PERGUNTA: {pergunta}\n\nFATOS: {fatos}", max_tokens=600)
            ruins = numeros_nao_verificados(bruto, fatos)
            if ruins:
                trilha.append({"etapa": "Servidor confere o texto", "decisao": "descartado", "numeros_sem_fonte": ruins})
            else:
                texto, fonte = bruto, "gemini"
                trilha.append({"etapa": "Gemini redige; servidor confere", "decisao": "aprovado"})
        except Exception as e:  # rede, cota, chave
            trilha.append({"etapa": "Gemini", "erro": str(e)[:200]})
    if texto is None:
        texto = template(fatos)
    return {"resposta": texto, "trilha": trilha, "fonte_texto": fonte, "fatos": fatos, "locais": locais[:5]}


# ---------- conferência dos números (igual ao Mirá) ----------
def _numeros(s: str):
    """Números do texto, nas leituras possíveis: '45.187' (milhar) vale 45187 ou 45.187."""
    out = []
    for m in re.finditer(r"\d+(?:[.,]\d+)*", s):
        bruto = m.group(0).rstrip(".,")
        leituras = set()
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", bruto):
            leituras.add(bruto.replace(".", ""))
        if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d+", bruto):
            leituras.add(bruto.replace(".", "").replace(",", "."))
        if bruto.count(",") + bruto.count(".") <= 1:
            leituras.add(bruto.replace(",", "."))
        out.append((bruto, leituras or {bruto}))
    return out


def _canon(n):
    try:
        f = float(n)
    except ValueError:
        return n
    return str(int(f)) if f == int(f) else repr(round(f, 5))


def numeros_nao_verificados(texto: str, fatos: dict):
    """Cada número do texto tem de estar nos fatos (exato ou arredondado). Nenhum número é liberado por padrão."""
    permitidos = set()
    for _, leituras in _numeros(str(fatos)):
        for n in leituras:
            permitidos.add(_canon(n))
            try:
                f = float(n)
                permitidos.add(str(round(f)))
                permitidos.add(_canon(round(f, 1)))
            except ValueError:
                pass
    ruins = []
    for bruto, leituras in _numeros(texto):
        if not any(_canon(n) in permitidos for n in leituras):
            ruins.append(bruto)
    return sorted(set(ruins))


# ---------- textos de modelo (sem LLM) ----------
def _fontes_txt(f):
    partes = [f"VIIRS: {f['VIIRS (NASA FIRMS)']}", f"Sentinel-3: {f['Sentinel-3 SLSTR (Copernicus)']}"]
    return "Fonte: " + "; ".join(partes) + f". Dados atualizados em {f['atualizado_em']}."


def _area_txt(x):
    t = (f"{x['municipio']}: {x['focos']} focos de calor, atenção {x['faixa_de_atencao'].lower()}, "
         f"último foco em {x['ultimo_foco']} ({x['satelites']})")
    extras = [x[k] for k in ("deter_90_dias", "terra_indigena", "unidade_de_conservacao") if k in x]
    return t + (" — " + "; ".join(extras) if extras else "") + "."


def template(f: dict) -> str:
    partes = []
    if "metodo" in f:
        m = f["metodo"]
        partes += [f"O Tatá é um {m['o_que_e']}.", f"Fontes: {m['fontes']}.", f"Faixas: {m['faixas']}."]
    for x in f.get("municipios", []):
        if "observacao" in x:
            partes.append(f"{x['municipio']}: {x['observacao']} ({x['janela']}).")
        else:
            partes.append(f"{x['municipio']} teve {x['focos']} focos de calor nas {x['janela']}, "
                          f"{x['posicao_entre_municipios_da_amazonia_legal']}; último foco em {x['ultimo_foco']}.")
            if x["areas_de_destaque"]:
                partes.append("Área de destaque: " + _area_txt(x["areas_de_destaque"][0]))
    if "focos_perto" in f:
        x = f["focos_perto"]
        partes.append(f"A até {x['raio_km']} km de {x['ponto']}: {x.get('observacao')}." if x["focos"] == "0" else
                      f"A até {x['raio_km']} km de {x['ponto']}, houve {x['focos']} focos de calor nas {x['janela']}; "
                      f"faixa mais alta: {x['faixa_mais_alta'].lower()}; o mais próximo a cerca de {x['foco_mais_proximo_km']} km.")
    if "areas_criticas" in f:
        x = f["areas_criticas"]
        partes.append(f"{x['recorte']}, {x['janela']}: áreas por faixa: " + ", ".join(f"{k} {v}" for k, v in x["areas_por_faixa"].items()) + ".")
        if x["municipios_com_mais_areas_nessa_faixa"]:
            partes.append(f"Municípios com mais áreas em atenção {x['faixa_listada'].lower()}: " + "; ".join(x["municipios_com_mais_areas_nessa_faixa"][:3]) + ".")
    if "tendencia" in f:
        x = f["tendencia"]
        nome = x.get("municipio") or x.get("recorte")
        partes.append(f"{nome}: {x['observacao']}." if "ultimos_7_dias" not in x else
                      f"{nome}: {x['ultimos_7_dias']} focos nos últimos 7 dias contra {x['7_dias_anteriores']} nos 7 anteriores"
                      + (f" ({x['variacao']})." if "variacao" in x else "."))
    if "area" in f:
        x = f["area"]
        partes.append(x["observacao"].capitalize() + "." if "observacao" in x else _area_txt(x))
    if "fontes" in f:
        partes.append(_fontes_txt(f["fontes"]))
    partes.append(f"Lembre: {f['limites']['foco_nao_e_incendio']}, e {f['limites']['nuvens']}.")
    return " ".join(partes)
