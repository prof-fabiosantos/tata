"""NASA FIRMS: focos VIIRS (S-NPP, NOAA-20, NOAA-21) pela API de área, já no esquema único.

API: https://firms.modaps.eosdis.nasa.gov/api/area/csv/{MAP_KEY}/{PRODUTO}/{oeste,sul,leste,norte}/{dias}[/{data}]
Colunas (conferidas em 29/11/2026 nos CSV públicos do FIRMS):
    latitude, longitude, bright_ti4, scan, track, acq_date, acq_time, satellite,
    confidence, version, bright_ti5, frp, daynight
A chave vai na URL: nunca registrar a URL nem a mensagem de exceção do requests, que a contém.
"""
import csv
import io

import requests

from .comum import log
from .esquema import foco, no_bbox

API = "https://firms.modaps.eosdis.nasa.gov/api/area/csv/{chave}/{produto}/{area}/{dias}"
MAX_DIAS = 5  # limite da API por chamada
SATELITE = {"N": "S-NPP", "NPP": "S-NPP", "SNPP": "S-NPP", "N20": "NOAA-20", "1": "NOAA-20",
            "N21": "NOAA-21", "2": "NOAA-21"}
SATELITE_PRODUTO = {"VIIRS_SNPP_NRT": "S-NPP", "VIIRS_NOAA20_NRT": "NOAA-20", "VIIRS_NOAA21_NRT": "NOAA-21"}
CONFIANCA = {"l": "baixa", "low": "baixa", "n": "nominal", "nominal": "nominal", "h": "alta", "high": "alta"}
CABECALHO = "latitude,longitude"


class ErroFirms(RuntimeError):
    pass


def ler_csv(texto: str, bbox=None, produto: str | None = None) -> list[dict]:
    """CSV do FIRMS (VIIRS) → focos no esquema único. Linhas fora do bbox ficam de fora."""
    texto = texto.lstrip("﻿")
    if not texto.strip():
        raise ErroFirms("resposta vazia")
    if not texto.startswith(CABECALHO):
        # Erros da API vêm como texto puro com status 200 (ex.: "Invalid MAP_KEY.").
        raise ErroFirms("resposta não é um CSV do FIRMS: " + texto.strip().splitlines()[0][:80])
    focos = []
    for linha in csv.DictReader(io.StringIO(texto)):
        lat, lon = float(linha["latitude"]), float(linha["longitude"])
        if bbox and not no_bbox(lat, lon, bbox):
            continue
        sat = SATELITE.get(linha["satellite"].strip()) or SATELITE_PRODUTO.get(produto or "")
        if not sat:
            raise ErroFirms(f"satélite desconhecido no CSV: {linha['satellite']!r}")
        hhmm = linha["acq_time"].strip().zfill(4)
        quando = f"{linha['acq_date'].strip()}T{hhmm[:2]}:{hhmm[2:]}:00Z"
        frp = linha.get("frp", "").strip()
        focos.append(foco(
            fonte="firms", satelite=sat, sensor="VIIRS", datahora_utc=quando, lat=lat, lon=lon,
            frp_mw=float(frp) if frp else None,
            confianca=CONFIANCA.get(linha.get("confidence", "").strip().lower()),
            dia_noite="dia" if linha["daynight"].strip().upper() == "D" else "noite"))
    return focos


def baixar(chave: str, produto: str, bbox, dias: int, sessao=None, data: str | None = None) -> str:
    """Sem data: hoje e os dias-1 anteriores (UTC). Com data (AAAA-MM-DD): de data até data+dias-1."""
    if not chave:
        raise ErroFirms("FIRMS_MAP_KEY não configurada")
    sessao = sessao or requests.Session()
    area = ",".join(str(v) for v in bbox)
    url = API.format(chave=chave, produto=produto, area=area, dias=dias) + (f"/{data}" if data else "")
    try:
        r = sessao.get(url, timeout=180)
    except requests.RequestException as e:
        raise ErroFirms(f"sem resposta do FIRMS ({type(e).__name__})") from None
    if r.status_code >= 400:
        raise ErroFirms(f"FIRMS respondeu HTTP {r.status_code}")
    return r.text


def coletar(chave: str, produtos, bbox, dias: int, sessao=None, data: str | None = None) -> tuple[list[dict], dict]:
    """Baixa cada produto. Uma falha num satélite não derruba os outros.
    Devolve (focos, situação por produto)."""
    focos, situacao = [], {}
    for produto in produtos:
        try:
            lote = ler_csv(baixar(chave, produto, bbox, dias, sessao, data), bbox, produto)
            focos += lote
            situacao[produto] = {"status": "ok", "focos": len(lote)}
            log(f"FIRMS {produto}{' desde ' + data if data else ''}: {len(lote)} focos no recorte")
        except ErroFirms as e:
            situacao[produto] = {"status": "falha", "erro": str(e)}
            log(f"FIRMS {produto}: FALHA ({e})")
    return focos, situacao
