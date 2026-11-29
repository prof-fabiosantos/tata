"""Alertas DETER (INPE/TerraBrasilis) dos últimos N dias → hexágonos H3 res. 6.

Serviço: WFS público do TerraBrasilis, camada deter-amz:deter_amz (licença CC BY-SA 4.0).
Campos usados (conferidos em 29/11/2026): classname, view_date, areamunkm, uf, geometria
(MultiPolygon, EPSG:4674). O dado público tem atraso de alguns dias: guardamos a data do alerta
mais recente para a interface dizer até quando o DETER cobre.

Grupos de classes (config/tata.json → contexto.deter_grupos): desmatamento, degradacao, queimada.
"""
import datetime as dt

import h3
import requests

from .comum import log

WFS = "https://terrabrasilis.dpi.inpe.br/geoserver/deter-amz/ows"
CAMADA = "deter-amz:deter_amz"
POR_PAGINA = 5000


def grupo_da_classe(grupos: dict) -> dict:
    return {classe: g for g, classes in grupos.items() for classe in classes}


def baixar(desde: dt.date, sessao=None) -> list[dict]:
    sessao = sessao or requests.Session()
    feicoes, inicio = [], 0
    while True:
        params = {"service": "WFS", "version": "2.0.0", "request": "GetFeature", "typeNames": CAMADA,
                  "outputFormat": "application/json", "count": POR_PAGINA, "startIndex": inicio, "sortBy": "gid",
                  "propertyName": "classname,view_date,areamunkm,uf,geom",
                  "CQL_FILTER": f"view_date>='{desde.isoformat()}'"}
        r = sessao.get(WFS, params=params, timeout=300)
        r.raise_for_status()
        j = r.json()
        lote = j.get("features", [])
        feicoes += lote
        total = j.get("numberMatched") or j.get("totalFeatures") or 0
        inicio += len(lote)
        if not lote or inicio >= total:
            return feicoes


def _celulas(geom: dict, res: int) -> set[str]:
    forma = h3.geo_to_h3shape(geom)
    cel = set(h3.h3shape_to_cells_experimental(forma, res, contain="overlap"))
    return cel


def processar(feicoes: list[dict], grupos: dict, res: int = 6, celulas_validas: set | None = None) -> dict:
    """Devolve {'celulas': {h3: {grupo: {'ultimo': data, 'area_km2': soma}}}, 'pontos': [...],
    'ultimo_alerta': data, 'por_grupo': contagens}. Classes fora dos grupos são ignoradas."""
    mapa = grupo_da_classe(grupos)
    celulas, pontos, por_grupo, ultimo = {}, [], {g: 0 for g in grupos}, None
    for f in feicoes:
        p = f["properties"]
        g = mapa.get(p["classname"])
        if not g or not f.get("geometry"):
            continue
        data, area = p["view_date"][:10], float(p.get("areamunkm") or 0)
        por_grupo[g] += 1
        ultimo = max(ultimo or data, data)
        cels = _celulas(f["geometry"], res)
        if celulas_validas is not None:
            cels &= celulas_validas
        if not cels:
            continue
        for c in cels:
            e = celulas.setdefault(c, {}).setdefault(g, {"ultimo": data, "area_km2": 0.0})
            e["ultimo"] = max(e["ultimo"], data)
            e["area_km2"] += area / len(cels)
        lat, lon = _centro(f["geometry"])
        pontos.append([round(lat, 4), round(lon, 4), g, data, round(area, 3)])
    for c in celulas.values():
        for e in c.values():
            e["area_km2"] = round(e["area_km2"], 3)
    return {"celulas": celulas, "pontos": pontos, "ultimo_alerta": ultimo, "por_grupo": por_grupo}


def _centro(geom: dict) -> tuple[float, float]:
    """Média dos vértices do maior anel externo (suficiente para pôr um ponto no mapa)."""
    poligonos = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
    anel = max((pol[0] for pol in poligonos), key=len)
    lon = sum(v[0] for v in anel) / len(anel)
    lat = sum(v[1] for v in anel) / len(anel)
    return lat, lon


def coletar(dias: int, grupos: dict, hoje: dt.date, celulas_validas=None, sessao=None) -> dict:
    desde = hoje - dt.timedelta(days=dias)
    feicoes = baixar(desde, sessao)
    r = processar(feicoes, grupos, celulas_validas=celulas_validas)
    log(f"DETER desde {desde}: {len(feicoes)} alertas; por grupo {r['por_grupo']}; "
        f"{len(r['celulas'])} células; alerta mais recente {r['ultimo_alerta']}")
    return {**r, "desde": desde.isoformat(), "alertas": len(feicoes)}
