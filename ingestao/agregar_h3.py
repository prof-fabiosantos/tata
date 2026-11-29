"""Agregação dos focos em hexágonos H3 (h3 >= 4, mesma biblioteca e convenção do Mirá).

Por hexágono:
- focos: focos únicos (grupos da deduplicação), contados no hexágono da primeira detecção do grupo
- deteccoes: detecções de todos os satélites, contadas no hexágono do foco único a que pertencem
  (assim um hexágono nunca fica com detecções e zero focos quando o par cai na borda)
- frp_soma, frp_max (MW): sobre os focos únicos; o FRP de um foco único é o maior FRP entre as
  suas detecções (somar as detecções contaria o mesmo fogo duas vezes)
- sat: satélites que detectaram (máscara de bits, ver SATELITES_BIT)
- ultimo: horário da última detecção (minutos desde 1970-01-01 UTC)

Janelas: 24 h é contínua (detecções brutas). 7 e 30 dias somam os agregados por dia UTC.
A resolução base é a 6; a 5 sai de h3.cell_to_parent, sem reprocessar.
"""
import datetime as dt
from collections import defaultdict

import h3

SATELITES_BIT = {"Sentinel-3A": 1, "Sentinel-3B": 2, "S-NPP": 4, "NOAA-20": 8, "NOAA-21": 16}
CAMPOS = ("focos", "deteccoes", "frp_soma", "frp_max", "sat", "ultimo")
RES_BASE = 6
EPOCA = dt.datetime(1970, 1, 1, tzinfo=dt.timezone.utc)


def minutos(iso: str) -> int:
    t = dt.datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    return int((t - EPOCA).total_seconds() // 60)


def iso_de_minutos(m: int) -> str:
    return (EPOCA + dt.timedelta(minutes=m)).strftime("%Y-%m-%dT%H:%M:%SZ")


def satelites_da_mascara(m: int) -> list[str]:
    return [s for s, b in SATELITES_BIT.items() if m & b]


def _vazio():
    return {"focos": 0, "deteccoes": 0, "frp_soma": 0.0, "frp_max": None, "sat": 0, "ultimo": None}


def agregar(deteccoes: list[dict], res: int = RES_BASE) -> dict[str, dict]:
    """Detecções já agrupadas (campo 'grupo') → {h3: agregado}."""
    hexs = defaultdict(_vazio)
    grupos = defaultdict(list)
    for d in deteccoes:
        grupos[d["grupo"]].append(d)
    for gid, membros in grupos.items():
        ref = next((d for d in membros if d["id"] == gid), membros[0])
        a = hexs[h3.latlng_to_cell(ref["lat"], ref["lon"], res)]
        a["focos"] += 1
        a["deteccoes"] += len(membros)
        for d in membros:
            a["sat"] |= SATELITES_BIT[d["satelite"]]
            m = minutos(d["datahora_utc"])
            a["ultimo"] = m if a["ultimo"] is None else max(a["ultimo"], m)
        frps = [d["frp_mw"] for d in membros if d["frp_mw"] is not None]
        if frps:
            frp = max(frps)
            a["frp_soma"] += frp
            a["frp_max"] = frp if a["frp_max"] is None else max(a["frp_max"], frp)
    return {k: _arredondar(v) for k, v in hexs.items()}


def _arredondar(a):
    return {**a, "frp_soma": round(a["frp_soma"], 2), "frp_max": None if a["frp_max"] is None else round(a["frp_max"], 2)}


def somar(agregados: list[dict[str, dict]]) -> dict[str, dict]:
    """Junta agregados (de dias diferentes ou de filhos de um hexágono pai)."""
    out = defaultdict(_vazio)
    for ag in agregados:
        for k, a in ag.items():
            o = out[k]
            o["focos"] += a["focos"]
            o["deteccoes"] += a["deteccoes"]
            o["frp_soma"] += a["frp_soma"]
            if a["frp_max"] is not None:
                o["frp_max"] = a["frp_max"] if o["frp_max"] is None else max(o["frp_max"], a["frp_max"])
            o["sat"] |= a["sat"]
            if a["ultimo"] is not None:
                o["ultimo"] = a["ultimo"] if o["ultimo"] is None else max(o["ultimo"], a["ultimo"])
    return {k: _arredondar(v) for k, v in out.items()}


def para_resolucao(ag: dict[str, dict], res: int) -> dict[str, dict]:
    """Agregado na resolução base → resolução mais grossa (pai H3)."""
    filhos = defaultdict(list)
    for k, a in ag.items():
        filhos[h3.cell_to_parent(k, res)].append({"x": a})
    return {pai: somar(lista)["x"] for pai, lista in filhos.items()}


def tendencia(diarios: dict[str, dict[str, dict]], hoje: dt.date, dias: int = 7) -> dict:
    """Focos únicos nos últimos `dias` dias (até hoje, inclusive) contra os `dias` anteriores,
    por hexágono. `base_suficiente` é falso se faltar algum dia de histórico no período."""
    recentes = [(hoje - dt.timedelta(days=i)).isoformat() for i in range(dias)]
    anteriores = [(hoje - dt.timedelta(days=dias + i)).isoformat() for i in range(dias)]
    base = all(d in diarios for d in recentes + anteriores)
    r = somar([diarios[d] for d in recentes if d in diarios])
    a = somar([diarios[d] for d in anteriores if d in diarios])
    por_hex = {k: {"recentes": r.get(k, {}).get("focos", 0), "anteriores": a.get(k, {}).get("focos", 0)}
               for k in set(r) | set(a)}
    return {"base_suficiente": base, "dias": dias, "por_hex": por_hex,
            "total": {"recentes": sum(v["focos"] for v in r.values()), "anteriores": sum(v["focos"] for v in a.values())}}


def colunar(ag: dict[str, dict]) -> dict:
    """Formato compacto para o site e para o agente: uma lista por campo, mesma ordem de 'h3'."""
    chaves = sorted(ag)
    out = {"h3": chaves}
    for c in CAMPOS:
        out[c] = [ag[k][c] for k in chaves]
    return out


def de_colunar(col: dict) -> dict[str, dict]:
    return {k: {c: col[c][i] for c in CAMPOS} for i, k in enumerate(col["h3"])}
