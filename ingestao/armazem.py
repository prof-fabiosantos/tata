"""Detecções brutas dos últimos dias, guardadas por dia UTC em dados/deteccoes/AAAA-MM-DD.csv.

Por que guardar: o produto definitivo do Sentinel-3 (NT) chega ~1,5 dia depois do rápido (NR), e
uma fonte pode falhar numa execução. Cada execução só SUBSTITUI as detecções das "origens" que
conseguiu baixar de novo; o resto fica como estava. Nada é apagado por falha de fonte.

Origem de cada detecção (campo interno, não vai para o site):
- Sentinel-3: o trecho de órbita, "S3:<missão>:<início>:<fim>" (NT e NR do mesmo trecho têm a
  mesma origem, então o NT substitui o NR).
- FIRMS: "FIRMS:<produto>:<data>" para cada dia coberto pela consulta.
"""
import csv
import datetime as dt
from pathlib import Path

from .esquema import CAMPOS

COLUNAS = CAMPOS + ("origem",)
NUMEROS = {"lat", "lon", "frp_mw"}


def _caminho(pasta: Path, dia: str) -> Path:
    return pasta / f"{dia}.csv"


def ler_dia(pasta: Path, dia: str) -> list[dict]:
    p = _caminho(pasta, dia)
    if not p.exists():
        return []
    with open(p, newline="", encoding="utf-8") as f:
        out = []
        for r in csv.DictReader(f):
            for k in NUMEROS:
                r[k] = None if r[k] == "" else float(r[k])
            r["confianca"] = r["confianca"] or None
            out.append(r)
        return out


def gravar_dia(pasta: Path, dia: str, linhas: list[dict]):
    pasta.mkdir(parents=True, exist_ok=True)
    linhas = sorted(linhas, key=lambda r: (r["datahora_utc"], r["satelite"], r["lat"], r["lon"]))
    with open(_caminho(pasta, dia), "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, lineterminator="\n")
        w.writeheader()
        for r in linhas:
            w.writerow({k: ("" if r.get(k) is None else r[k]) for k in COLUNAS})


def dias_guardados(pasta: Path) -> list[str]:
    return sorted(p.stem for p in pasta.glob("*.csv")) if pasta.exists() else []


def _assinatura(linhas):
    return sorted((r["id"], r["origem"]) for r in linhas)


def mesclar(pasta: Path, novas: list[dict], origens_renovadas: set[str]) -> list[str]:
    """Junta as detecções novas às guardadas. Devolve os dias que mudaram.
    `novas` precisam do campo 'origem'; `origens_renovadas` são as origens baixadas com sucesso
    nesta execução (mesmo que tenham vindo vazias: zero focos também é resultado)."""
    por_dia: dict[str, list[dict]] = {}
    for r in novas:
        por_dia.setdefault(r["datahora_utc"][:10], []).append(r)
    dias = set(por_dia)
    # dias guardados que contêm alguma origem renovada também precisam ser reescritos
    for dia in dias_guardados(pasta):
        if dia not in dias and any(r["origem"] in origens_renovadas for r in ler_dia(pasta, dia)):
            dias.add(dia)
    mudaram = []
    for dia in sorted(dias):
        antigas = ler_dia(pasta, dia)
        mantidas = [r for r in antigas if r["origem"] not in origens_renovadas]
        vistas = {r["id"] for r in mantidas}
        juntas = list(mantidas)
        for r in por_dia.get(dia, []):
            if r["id"] not in vistas:
                vistas.add(r["id"])
                juntas.append(r)
        if _assinatura(juntas) != _assinatura(antigas):
            gravar_dia(pasta, dia, juntas)
            mudaram.append(dia)
    return mudaram


def podar(pasta: Path, manter_dias: int, hoje: dt.date) -> list[str]:
    """Remove dias brutos mais antigos que `manter_dias` (o agregado diário já foi gravado)."""
    limite = (hoje - dt.timedelta(days=manter_dias - 1)).isoformat()
    removidos = [d for d in dias_guardados(pasta) if d < limite]
    for d in removidos:
        _caminho(pasta, d).unlink()
    return removidos


def sem_origem(r: dict) -> dict:
    return {k: r[k] for k in CAMPOS}
