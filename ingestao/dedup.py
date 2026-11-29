"""Deduplicação espaço-temporal de focos de sensores e satélites diferentes.

Regra (configurável em config/tata.json → deduplicacao):
- Duas detecções são o MESMO foco se vêm de satélites diferentes, estão a até `distancia_km`
  uma da outra e foram feitas com até `intervalo_min` de diferença.
- Detecções do mesmo satélite nunca se juntam: pixels vizinhos de uma mesma passagem são focos
  distintos (uma frente de fogo ocupa vários pixels).
- O casamento é um a um por satélite: um foco único recebe no máximo uma detecção de cada
  satélite, a mais próxima. Isso evita que uma frente inteira de um satélite colapse num só foco.

Nada é apagado: cada detecção recebe `grupo`, o id do foco único a que pertence. As contagens
de "focos únicos" contam grupos; a lista de detecções continua completa, com a fonte de cada uma.
"""
import datetime as dt
import math
from collections import defaultdict

RAIO_TERRA_KM = 6371.0088


def distancia_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * RAIO_TERRA_KM * math.asin(math.sqrt(a))


def _t(s: str) -> dt.datetime:
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


def agrupar(focos: list[dict], distancia_km_max=1.0, intervalo_min=60) -> list[dict]:
    """Devolve cópias das detecções com o campo `grupo` (id do foco único)."""
    celula = max(distancia_km_max / 111.0, 1e-4)  # grade de busca em graus (~distância máxima)
    janela = dt.timedelta(minutes=intervalo_min)
    ordem = sorted(range(len(focos)), key=lambda i: (focos[i]["datahora_utc"], focos[i]["id"]))
    grupos = []                     # cada grupo: {"id", "membros": {satelite: idx}}
    indice = defaultdict(list)      # (i, j) da grade → índices de grupos
    saida = [dict(f) for f in focos]
    for i in ordem:
        f = focos[i]
        t = _t(f["datahora_utc"])
        gi, gj = int(math.floor(f["lat"] / celula)), int(math.floor(f["lon"] / celula))
        melhor, melhor_d = None, None
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                for g in indice[(gi + di, gj + dj)]:
                    grupo = grupos[g]
                    if f["satelite"] in grupo["membros"]:
                        continue
                    ref = focos[grupo["ref"]]
                    if abs(_t(ref["datahora_utc"]) - t) > janela:
                        continue
                    d = distancia_km(f["lat"], f["lon"], ref["lat"], ref["lon"])
                    if d <= distancia_km_max and (melhor_d is None or d < melhor_d):
                        melhor, melhor_d = g, d
        if melhor is None:
            grupos.append({"id": f["id"], "ref": i, "membros": {f["satelite"]: i}})
            indice[(gi, gj)].append(len(grupos) - 1)
            saida[i]["grupo"] = f["id"]
        else:
            grupos[melhor]["membros"][f["satelite"]] = i
            saida[i]["grupo"] = grupos[melhor]["id"]
    return saida


def resumo(focos_agrupados: list[dict]) -> dict:
    por_fonte = defaultdict(int)
    for f in focos_agrupados:
        por_fonte[f["fonte"]] += 1
    return {"deteccoes": len(focos_agrupados), "focos_unicos": len({f["grupo"] for f in focos_agrupados}),
            "deteccoes_por_fonte": dict(por_fonte)}
