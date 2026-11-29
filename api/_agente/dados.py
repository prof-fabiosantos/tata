"""Ferramentas do agente: consultas determinísticas aos arquivos de public/data/ (os mesmos do mapa).

    focos_por_municipio(codigo, janela)      focos, faixas e áreas de destaque de um município
    focos_perto_de(lat, lon, raio_km, janela) focos nas áreas (hexágonos res. 6) a até raio_km
    hexagonos_criticos(janela, uf)           áreas em atenção crítica (ou alta, se não houver)
    tendencia(codigo)                        focos únicos nos últimos 7 dias contra os 7 anteriores
    area(h3, janela)                         ficha de uma área do mapa
    fontes()                                 satélites, horário da última passagem e situação de cada fonte

Cada função devolve números já formatados em português (vírgula decimal, ponto de milhar), para
que o texto do Gemini possa ser conferido contra eles.
"""
import datetime as dt
import json
import math
import os
import re
import time
import unicodedata
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

import h3
import requests

DADOS = Path(__file__).resolve().parents[2] / "public" / "data"
TZ = ZoneInfo("America/Manaus")
SAT_BIT = {"Sentinel-3A": 1, "Sentinel-3B": 2, "S-NPP": 4, "NOAA-20": 8, "NOAA-21": 16}
JANELAS = {"24h": "últimas 24 horas", "7d": "últimos 7 dias", "30d": "últimos 30 dias"}
DETER_BIT = {1: "desmatamento", 2: "degradação", 4: "cicatriz de queimada"}
UF_NOME = {"AC": "Acre", "AM": "Amazonas", "AP": "Amapá", "MA": "Maranhão", "MT": "Mato Grosso", "PA": "Pará",
           "RO": "Rondônia", "RR": "Roraima", "TO": "Tocantins"}
LIMITES = {
    "foco_nao_e_incendio": "foco de calor é um ponto quente visto pelo satélite, não a confirmação de um incêndio",
    "pixel": "o pixel tem cerca de 1 km no Sentinel-3 e 375 m no VIIRS; a posição é o centro do pixel",
    "nuvens": "nuvens e fumaça densa escondem focos; nenhum foco não quer dizer nenhum fogo",
    "passagens": "cada satélite só vê o que queima na hora da passagem: Sentinel-3 por volta das 10h e 22h, VIIRS por volta das 13h30 e 1h30 (hora local)",
}


class SemDados(RuntimeError):
    pass


# ---------- leitura ----------
# Na Vercel, os dados gerados pela ingestão vêm do Vercel Blob (config/tata.json → publicacao.dados_url);
# localmente, de public/data/. TATA_DADOS_URL força um endereço. As camadas fixas vêm sempre do pacote.
def _url_dados():
    if os.getenv("TATA_DADOS_URL"):
        return os.getenv("TATA_DADOS_URL")
    if os.getenv("VERCEL"):
        cfg = json.loads((Path(__file__).resolve().parents[2] / "config" / "tata.json").read_text(encoding="utf-8"))
        return cfg["publicacao"]["dados_url"]
    return None


URL_DADOS = _url_dados()
CACHE_REMOTO_S = 60
_remoto: dict[str, tuple[float, object]] = {}
FIXOS = ("contexto/municipios.json",)


def _ler(nome: str):
    if URL_DADOS and nome not in FIXOS:
        agora = time.time()
        if nome in _remoto and agora - _remoto[nome][0] < CACHE_REMOTO_S:
            return _remoto[nome][1]
        r = requests.get(URL_DADOS + nome, timeout=20)
        if r.status_code == 404:
            raise SemDados(f"arquivo {nome} ainda não gerado pela ingestão")
        r.raise_for_status()
        _remoto[nome] = (agora, r.json())
        return _remoto[nome][1]
    p = DADOS / nome
    if not p.exists():
        raise SemDados(f"arquivo {nome} ainda não gerado pela ingestão")
    return _ler_cache(str(p), p.stat().st_mtime)


@lru_cache(maxsize=32)
def _ler_cache(caminho, _mtime):
    return json.loads(Path(caminho).read_text(encoding="utf-8"))


def estado():
    return _ler("estado.json")


def municipios():
    return _ler("contexto/municipios.json")


def hexagonos(janela: str):
    return _ler(f"hex_{janela}_r6.json")


# ---------- formatação ----------
def br(v, casas=0):
    if v is None:
        return "não informado"
    return f"{v:,.{casas}f}".replace(",", "X").replace(".", ",").replace("X", ".")


def hora_manaus(minuto_ou_iso):
    if minuto_ou_iso is None:
        return "não informado"
    if isinstance(minuto_ou_iso, (int, float)):
        t = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc) + dt.timedelta(minutes=minuto_ou_iso)
    else:
        t = dt.datetime.strptime(minuto_ou_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    return t.astimezone(TZ).strftime("%d/%m às %Hh%M")


def data_br(iso):
    return f"{iso[8:10]}/{iso[5:7]}/{iso[:4]}" if iso else "não informado"


def satelites(mask: int) -> list[str]:
    return [s for s, b in SAT_BIT.items() if mask & b]


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s).lower())
    return "".join(c for c in s if not unicodedata.combining(c))


# ---------- busca de lugares no texto ----------
def achar_municipios(texto: str) -> list[dict]:
    """Municípios citados no texto (nome inteiro, sem acento). Prefere o nome mais longo e, se a UF
    aparecer no texto, desempata por ela."""
    t = " " + re.sub(r"[^a-z0-9 ]", " ", _norm(texto)) + " "
    achados = []
    for m in municipios():
        n = " " + re.sub(r"[^a-z0-9 ]", " ", _norm(m["nome"])) + " "
        if len(n.strip()) >= 4 and n in t:
            achados.append(m)
    # remove nomes contidos em outros nomes achados ("Barra" dentro de "Barra do Garças")
    achados = [m for m in achados if not any(o is not m and _norm(m["nome"]) in _norm(o["nome"]) for o in achados)]
    # "Amapá" também é nome de estado: só conta como município se a pergunta disser "município de"
    if not re.search(r"municipio d[eo]", t):
        estados = {_norm(n) for n in UF_NOME.values()}
        achados = [m for m in achados if _norm(m["nome"]) not in estados]
    uf = achar_uf(texto)
    if len(achados) > 1 and uf:
        achados = [m for m in achados if m["uf"] == uf] or achados
    return achados


def achar_uf(texto: str) -> str | None:
    """Estado citado: pelo nome com acento ("Pará", porque "para" é preposição) ou pela sigla em
    maiúsculas (AM, PA...). Os demais nomes também valem sem acento."""
    baixo, sem_acento = texto.lower(), _norm(texto)
    for uf, nome in UF_NOME.items():
        if re.search(rf"\b{nome.lower()}\b", baixo) or (uf != "PA" and re.search(rf"\b{_norm(nome)}\b", sem_acento)):
            return uf
    m = re.search(r"\b(AC|AM|AP|MA|MT|PA|RO|RR|TO)\b", texto)
    return m.group(1) if m else None


def achar_coordenadas(texto: str):
    """Par lat, lon em graus decimais (ex.: -3,1 -60,02 ou -3.1, -60.02)."""
    m = re.search(r"(-?\d{1,2}[.,]\d+)\s*[,; ]\s*(-?\d{1,3}[.,]\d+)", texto)
    if not m:
        return None
    lat, lon = (float(x.replace(",", ".")) for x in m.groups())
    if -20 <= lat <= 8 and -76 <= lon <= -42:
        return lat, lon
    return None


# ---------- ferramentas ----------
def fontes() -> dict:
    e = estado()
    out = {"atualizado_em": hora_manaus(e["gerado_utc"]), "satelites_que_contribuiram": e["satelites_que_contribuiram"]}
    for nome, rotulo in (("sentinel3", "Sentinel-3 SLSTR (Copernicus)"), ("firms", "VIIRS (NASA FIRMS)")):
        f = e["fontes"][nome]
        out[rotulo] = ("indisponível nesta atualização" if f["status"] == "falha" else
                       f"satélites {', '.join(f.get('satelites') or []) or 'sem focos'}; última passagem {hora_manaus(f.get('ultima_passagem_utc'))}")
    d = e.get("deter") or {}
    out["DETER (INPE)"] = "indisponível" if d.get("status") == "falha" else f"alertas publicados até {data_br(d.get('ultimo_alerta'))}"
    return out


def _linha(d: dict, i: int, janela: str) -> dict:
    mun = municipios()[d["mun"][i]] if d["mun"][i] >= 0 else None
    lat, lon = h3.cell_to_latlng(d["h3"][i])
    faixas = estado()["parametros"]["risco"]["faixas"]
    prox = {0: None, 1: "a até {} km".format(estado()["contexto"]["raio_km"]), 2: "dentro"}
    x = {"area": d["h3"][i], "municipio": f"{mun['nome']} ({mun['uf']})" if mun else "não identificado",
         "faixa_de_atencao": faixas[d["faixa"][i]]["nome"], "focos": br(d["focos"][i]), "deteccoes": br(d["deteccoes"][i]),
         "frp_max_mw": br(d["frp_max"][i], 1), "satelites": ", ".join(satelites(d["sat"][i])),
         "ultimo_foco": hora_manaus(d["ultimo"][i]), "centro": f"{br(lat, 2)}, {br(lon, 2)}"}
    for tipo, rot in (("ti", "terra_indigena"), ("uc", "unidade_de_conservacao")):
        if d[tipo][i]:
            x[rot] = f"{prox[d[tipo][i]]}: {d[tipo + '_nome'][i]}"
    if d["deter"][i]:
        x["deter_90_dias"] = ", ".join(n for b, n in DETER_BIT.items() if d["deter"][i] & b) + f" (alerta mais recente {data_br(d['deter_ultimo'][i])})"
    if d["tend"][i]:
        x["tendencia_7_dias"] = f"{br(d['tend'][i][0])} focos nos últimos 7 dias contra {br(d['tend'][i][1])} nos 7 anteriores"
    x["conferencia_jev"] = {"confirmada": "Jev escolheu a mesma faixa da regra", "corrigida": "Jev divergiu; vale a regra",
                            "regra": "faixa pela regra (Jev indisponível)", "simulado": "faixa pela regra (Jev simulado)"}.get(d["jev"][i], d["jev"][i])
    return x


def _ordem_destaque(d, idx):
    return sorted(idx, key=lambda i: (-d["faixa"][i], -d["focos"][i], d["h3"][i]))


def focos_por_municipio(codigo: str, janela: str) -> dict:
    rk = _ler(f"municipios_{janela}.json")["municipios"]
    m = next((x for x in municipios() if x["codigo"] == codigo), None)
    if m is None:
        raise ValueError("município fora da Amazônia Legal")
    r = next((x for x in rk if x["codigo"] == codigo), None)
    base = {"municipio": f"{m['nome']} ({m['uf']})", "janela": JANELAS[janela]}
    if r is None:
        return {**base, "focos": "0", "observacao": "nenhum foco de calor detectado no município nesta janela"}
    pos = [x["codigo"] for x in rk].index(codigo) + 1
    d = hexagonos(janela)
    idx = [i for i in range(len(d["h3"])) if d["mun"][i] >= 0 and municipios()[d["mun"][i]]["codigo"] == codigo]
    return {**base, "focos": br(r["focos"]), "deteccoes": br(r["deteccoes"]), "frp_somado_mw": br(r["frp_soma"], 0),
            "areas_com_foco": br(r["hexagonos"]), "posicao_entre_municipios_da_amazonia_legal": f"{pos}º de {len(rk)} com focos",
            "areas_por_faixa": {k: br(v) for k, v in r["por_faixa"].items() if v},
            "ultimo_foco": hora_manaus(r["ultimo"]),
            "areas_de_destaque": [_linha(d, i, janela) for i in _ordem_destaque(d, idx)[:3]]}


def focos_perto_de(lat: float, lon: float, raio_km: float, janela: str) -> dict:
    d = hexagonos(janela)
    raio_busca = raio_km + 3.5  # metade do diâmetro de um hexágono res. 6
    perto = []
    for i, c in enumerate(d["h3"]):
        la, lo = h3.cell_to_latlng(c)
        dist = _dist_km(lat, lon, la, lo)
        if dist <= raio_busca:
            perto.append((dist, i))
    base = {"ponto": f"{br(lat, 2)}, {br(lon, 2)}", "raio_km": br(raio_km), "janela": JANELAS[janela]}
    if not perto:
        return {**base, "focos": "0", "observacao": "nenhum foco de calor nas áreas dentro do raio nesta janela"}
    perto.sort()
    idx = [i for _, i in perto]
    faixas = estado()["parametros"]["risco"]["faixas"]
    return {**base, "focos": br(sum(d["focos"][i] for i in idx)), "areas_com_foco": br(len(idx)),
            "faixa_mais_alta": faixas[max(d["faixa"][i] for i in idx)]["nome"],
            "foco_mais_proximo_km": br(perto[0][0], 0),
            "municipios": sorted({municipios()[d["mun"][i]]["nome"] for i in idx if d["mun"][i] >= 0}),
            "areas_de_destaque": [_linha(d, i, janela) for i in _ordem_destaque(d, idx)[:3]],
            "observacao": "distância medida até o centro de cada área de cerca de 36 km²"}


def hexagonos_criticos(janela: str, uf: str | None = None) -> dict:
    d = hexagonos(janela)
    faixas = estado()["parametros"]["risco"]["faixas"]
    idx = [i for i in range(len(d["h3"])) if not uf or (d["mun"][i] >= 0 and municipios()[d["mun"][i]]["uf"] == uf)]
    contagem = {f["nome"]: br(sum(d["faixa"][i] == k for i in idx)) for k, f in enumerate(faixas)}
    top = len(faixas) - 1
    alvo = [i for i in idx if d["faixa"][i] == top] or [i for i in idx if d["faixa"][i] == top - 1]
    por_mun = {}
    for i in alvo:
        if d["mun"][i] >= 0:
            m = municipios()[d["mun"][i]]
            por_mun[f"{m['nome']} ({m['uf']})"] = por_mun.get(f"{m['nome']} ({m['uf']})", 0) + 1
    return {"recorte": UF_NOME.get(uf, "Amazônia Legal") if uf else "Amazônia Legal", "janela": JANELAS[janela],
            "areas_por_faixa": contagem,
            "faixa_listada": faixas[d["faixa"][alvo[0]]]["nome"] if alvo else "nenhuma área em atenção alta ou crítica",
            "municipios_com_mais_areas_nessa_faixa": [f"{k}: {br(v)}" for k, v in sorted(por_mun.items(), key=lambda kv: -kv[1])[:5]],
            "areas_de_destaque": [_linha(d, i, janela) for i in _ordem_destaque(d, alvo)[:5]]}


def tendencia(codigo: str) -> dict:
    serie = _ler("historico/municipios_diario.json")
    m = next((x for x in municipios() if x["codigo"] == codigo), None)
    if m is None:
        raise ValueError("município fora da Amazônia Legal")
    dias = sorted({x["dia"] for x in serie})
    por_dia = {x["dia"]: x["focos"] for x in serie if x["municipio"] == codigo}
    base = {"municipio": f"{m['nome']} ({m['uf']})", "dias_de_historico": br(len(dias))}
    if len(dias) < 14:
        return {**base, "observacao": f"ainda não há 14 dias de histórico para comparar duas semanas (há {br(len(dias))})",
                "focos_por_dia": {data_br(d): br(por_dia.get(d, 0)) for d in dias}}
    ult, ant = dias[-7:], dias[-14:-7]
    r, a = sum(por_dia.get(d, 0) for d in ult), sum(por_dia.get(d, 0) for d in ant)
    return {**base, "ultimos_7_dias": br(r), "7_dias_anteriores": br(a),
            "periodo_recente": f"{data_br(ult[0])} a {data_br(ult[-1])}", "periodo_anterior": f"{data_br(ant[0])} a {data_br(ant[-1])}",
            "variacao": ("sem focos nos dois períodos" if r == a == 0 else "sem focos no período anterior" if a == 0
                         else f"{'+' if r >= a else '−'}{br(abs(r - a) / a * 100, 0)}%"),
            "observacao": "o dia mais recente pode estar incompleto, porque os satélites ainda vão passar"}


def area(cel: str, janela: str) -> dict | None:
    d = hexagonos(janela)
    if cel not in d["h3"]:
        return None
    return {"janela": JANELAS[janela], **_linha(d, d["h3"].index(cel), janela)}


def _dist_km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))
