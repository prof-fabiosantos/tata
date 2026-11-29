"""Coleta do Sentinel-3 SLSTR FRP: catálogo → uma versão por trecho → FRP_in.nc → focos.

Cada trecho baixado e lido com sucesso vira uma "origem renovada" ("S3:<missão>:<início>:<fim>"),
que substitui no armazém as detecções antigas do mesmo trecho (o NT substitui o NR). Trecho que
falhou não é renovado: o que já estava guardado continua.
"""
import datetime as dt
from pathlib import Path

from . import cdse
from .comum import iso, log

SATELITE = {"S3A": "Sentinel-3A", "S3B": "Sentinel-3B"}


def origem(nome: dict) -> str:
    return f"S3:{nome['missao']}:{nome['inicio']:%Y%m%dT%H%M%S}:{nome['fim']:%Y%m%dT%H%M%S}"


def coletar(bbox, inicio: dt.datetime, fim: dt.datetime, aceitas, usuario, senha, cache: Path):
    situacao = {"produtos_encontrados": 0, "trechos": 0, "baixados": 0, "lidos": 0, "falhas": [],
                "focos": 0, "satelites": [], "ultima_passagem_utc": None, "versoes": {}}
    produtos = cdse.buscar(bbox, inicio, fim)
    escolhidos = cdse.escolher_versoes(produtos, tuple(aceitas))
    situacao.update(produtos_encontrados=len(produtos), trechos=len(escolhidos))
    log(f"Sentinel-3: {len(produtos)} produtos no catálogo, {len(escolhidos)} trechos únicos "
        f"({sum(p['_nome']['timeliness'] == 'NT' for p in escolhidos)} NT, {sum(p['_nome']['timeliness'] == 'NR' for p in escolhidos)} NR)")
    if not escolhidos:
        return [], set(), situacao
    token = cdse.Token(usuario, senha)
    token()  # falha cedo se as credenciais estiverem erradas
    from . import frp_s3  # parser do FRP_in.nc
    cache.mkdir(parents=True, exist_ok=True)
    focos, renovadas, sats = [], set(), set()
    for p in escolhidos:
        n = p["_nome"]
        arq = cache / f"{p['Name'][:-5]}_FRP_in.nc"
        try:
            if not arq.exists():
                cdse.baixar_frp(p, token, arq)
                situacao["baixados"] += 1
            lote = frp_s3.ler(arq, SATELITE[n["missao"]], bbox)
        except Exception as e:
            situacao["falhas"].append({"produto": p["Name"], "erro": str(e)[:160]})
            log(f"  {p['Name'][:47]}…: FALHA ({str(e)[:120]})")
            arq.unlink(missing_ok=True)
            continue
        situacao["lidos"] += 1
        o = origem(n)
        renovadas.add(o)
        focos += [{**f, "origem": o} for f in lote]
        sats.add(SATELITE[n["missao"]])
        situacao["versoes"][n["timeliness"]] = situacao["versoes"].get(n["timeliness"], 0) + 1
        fim_passagem = iso(n["fim"])
        if situacao["ultima_passagem_utc"] is None or fim_passagem > situacao["ultima_passagem_utc"]:
            situacao["ultima_passagem_utc"] = fim_passagem
    situacao.update(focos=len(focos), satelites=sorted(sats))
    log(f"Sentinel-3: {situacao['baixados']} baixados, {situacao['lidos']} lidos, {len(situacao['falhas'])} falhas, "
        f"{len(focos)} focos no recorte")
    return focos, renovadas, situacao
