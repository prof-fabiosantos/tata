"""Ingestão do Tatá, de ponta a ponta.

    python -m ingestao.rodar                  (precisa de .env com CDSE_USERNAME, CDSE_PASSWORD e FIRMS_MAP_KEY)
    python -m ingestao.rodar --retroativo 15  (carga inicial: também os 15 dias anteriores, para a tendência)

Com BLOB_READ_WRITE_TOKEN, o estado vem do Vercel Blob no início e as saídas voltam para lá no fim
(TATA_BLOB=0 desliga e trabalha só com os arquivos locais).

1. Coleta: Sentinel-3 FRP (CDSE) e VIIRS (FIRMS). Uma fonte que falha não impede a outra.
2. Armazém: detecções brutas por dia em dados/deteccoes/ (só dentro da Amazônia Legal).
3. Agregados diários por hexágono (public/data/historico/diario/), janelas de 24 h, 7 e 30 dias e
   tendência (7 d contra os 7 d anteriores).
4. Contexto (município, TI, UC) e DETER (90 dias); faixas de atenção (regra + Jev).
5. Saídas em public/data/ e estado.json com a situação de cada fonte.
"""
import argparse
import datetime as dt
import gzip
import json
import os
import sys
from pathlib import Path

import h3

from . import agregar_h3 as ag
from . import armazem, blob, dedup, deter, firms, publicar, risco, sentinel3
from .comum import CACHE, DADOS, RAIZ, agora_utc, config, iso, log
from .contexto import Contexto

DETECCOES = RAIZ / "dados" / "deteccoes"
DETER_SALVO = RAIZ / "dados" / "deter_ultimo.json.gz"
JEV_CACHE = RAIZ / "dados" / "jev_perfis.json"
DIARIO = DADOS / "historico" / "diario"
PRODUTO_DO_SATELITE = {v: k for k, v in firms.SATELITE_PRODUTO.items()}


def gravar_json(caminho: Path, obj, indent=None):
    caminho.parent.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(obj, ensure_ascii=False, separators=None if indent else (",", ":"), indent=indent)
    if caminho.exists() and caminho.read_text(encoding="utf-8") == texto:
        return False
    caminho.write_text(texto, encoding="utf-8")
    return True


def coletar_firms(cfg, hoje, retroativo=0):
    f = cfg["fontes"]["firms"]
    if not f["ativo"]:
        return [], set(), {"status": "desativada"}
    chave, bbox = os.getenv("FIRMS_MAP_KEY", ""), cfg["recorte"]["bbox"]
    focos, sit = firms.coletar(chave, f["produtos"], bbox, f["dias"])
    datas = [(hoje - dt.timedelta(days=i)).isoformat() for i in range(f["dias"])]
    renovadas = {f"FIRMS:{p}:{d}" for p, s in sit.items() if s["status"] == "ok" for d in datas}
    # carga retroativa: blocos de até 5 dias, do mais antigo até o dia anterior à consulta normal
    inicio, fim = hoje - dt.timedelta(days=retroativo), hoje - dt.timedelta(days=f["dias"] - 1)
    while retroativo and inicio < fim:
        n = min(firms.MAX_DIAS, (fim - inicio).days)
        lote, sit_r = firms.coletar(chave, f["produtos"], bbox, n, data=inicio.isoformat())
        focos += lote
        bloco = [(inicio + dt.timedelta(days=i)).isoformat() for i in range(n)]
        renovadas |= {f"FIRMS:{p}:{d}" for p, s in sit_r.items() if s["status"] == "ok" for d in bloco}
        inicio += dt.timedelta(days=n)
    for x in focos:
        x["origem"] = f"FIRMS:{PRODUTO_DO_SATELITE[x['satelite']]}:{x['datahora_utc'][:10]}"
    ok = [p for p, s in sit.items() if s["status"] == "ok"]
    status = "ok" if len(ok) == len(sit) else "parcial" if ok else "falha"
    sats = sorted({x["satelite"] for x in focos})
    return focos, renovadas, {"status": status, "produtos": sit, "focos": len(focos), "satelites": sats,
                              "ultima_passagem_utc": max((x["datahora_utc"] for x in focos), default=None),
                              "erro": "; ".join(f"{p}: {s['erro']}" for p, s in sit.items() if s["status"] != "ok") or None}


def coletar_s3(cfg, agora, retroativo=0):
    f = cfg["fontes"]["sentinel3"]
    if not f["ativo"]:
        return [], set(), {"status": "desativada"}
    horas = max(cfg["busca_horas"], 24 * (retroativo + 1))
    try:
        focos, renovadas, sit = sentinel3.coletar(
            cfg["recorte"]["bbox"], agora - dt.timedelta(hours=horas), agora, f["timeliness"],
            os.getenv("CDSE_USERNAME", ""), os.getenv("CDSE_PASSWORD", ""), CACHE / "frp")
    except Exception as e:
        log(f"Sentinel-3: FALHA ({str(e)[:160]})")
        return [], set(), {"status": "falha", "erro": str(e)[:160]}
    status = "ok" if not sit["falhas"] else "parcial" if sit["lidos"] else ("falha" if sit["trechos"] else "ok")
    if not sit["trechos"]:
        sit["aviso"] = "nenhum produto no catálogo para o período"
    return focos, renovadas, {"status": status, **sit}


def coletar_deter(cfg, hoje, ctx):
    c = cfg["contexto"]
    try:
        r = deter.coletar(c["deter_dias"], c["deter_grupos"], hoje, ctx.celulas)
        r["consultado_utc"] = iso(agora_utc())
        DETER_SALVO.parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(DETER_SALVO, "wt", encoding="utf-8") as f:
            json.dump(r, f, separators=(",", ":"))
        return r, {"status": "ok", "alertas": r["alertas"], "ultimo_alerta": r["ultimo_alerta"], "desde": r["desde"]}
    except Exception as e:
        log(f"DETER: FALHA ({str(e)[:160]})")
        if DETER_SALVO.exists():
            with gzip.open(DETER_SALVO, "rt", encoding="utf-8") as f:
                r = json.load(f)
            return r, {"status": "parcial", "erro": str(e)[:160], "usando_consulta_de": r.get("consultado_utc"),
                       "ultimo_alerta": r["ultimo_alerta"], "desde": r["desde"]}
        return None, {"status": "falha", "erro": str(e)[:160]}


def main():
    ap = argparse.ArgumentParser(description="Ingestão do Tatá")
    ap.add_argument("--retroativo", type=int, default=0, help="também busca os N dias anteriores (carga inicial)")
    args = ap.parse_args()
    try:
        from dotenv import load_dotenv
        load_dotenv(RAIZ / ".env")
    except ImportError:
        pass
    cfg, agora = config(), agora_utc()
    hoje = agora.date()
    log(f"Ingestão iniciada {iso(agora)}{f' com {args.retroativo} dias retroativos' if args.retroativo else ''}")
    usar_blob = blob.ativo()
    baixados = blob.baixar_estado() if usar_blob else {}
    if not usar_blob:
        log("Blob desligado (sem BLOB_READ_WRITE_TOKEN ou TATA_BLOB=0): só arquivos locais")
    ctx = Contexto()

    # 1. Coleta
    fs, ren_f, st_firms = coletar_firms(cfg, hoje, args.retroativo)
    s3, ren_s, st_s3 = coletar_s3(cfg, agora, args.retroativo)
    novas = [x for x in fs + s3 if ctx.na_amazonia_legal(h3.latlng_to_cell(x["lat"], x["lon"], 6))]
    log(f"Coleta: {len(fs)} VIIRS + {len(s3)} Sentinel-3; {len(novas)} dentro da Amazônia Legal")
    if not ren_f and not ren_s:
        log("Nenhuma fonte de focos respondeu; os dados publicados continuam os da última execução bem-sucedida")

    # 2. Armazém
    mudaram = armazem.mesclar(DETECCOES, novas, ren_f | ren_s)
    log(f"Armazém: dias alterados {mudaram or 'nenhum'}")

    # 3. Agregados diários (recalculados para os dias ainda no armazém) e janelas
    for dia in armazem.dias_guardados(DETECCOES):
        grupos = dedup.agrupar(armazem.ler_dia(DETECCOES, dia), **dedup_cfg(cfg))
        gravar_json(DIARIO / f"{dia}.json", {"dia": dia, "res": 6, **ag.colunar(ag.agregar(grupos))})
    diarios = {p.stem: ag.de_colunar(json.loads(p.read_text(encoding="utf-8"))) for p in sorted(DIARIO.glob("*.json"))}
    tend = ag.tendencia(diarios, hoje)
    limite24 = iso(agora - dt.timedelta(hours=24))
    brutas24 = [x for dia in armazem.dias_guardados(DETECCOES) for x in armazem.ler_dia(DETECCOES, dia)
                if x["datahora_utc"] >= limite24]
    g24 = dedup.agrupar(brutas24, **dedup_cfg(cfg))
    janelas = {"24h": ag.agregar(g24)}
    for nome, dias in (("7d", 7), ("30d", 30)):
        datas = [(hoje - dt.timedelta(days=i)).isoformat() for i in range(dias)]
        janelas[nome] = ag.somar([diarios[d] for d in datas if d in diarios])

    # 4. Contexto, DETER e faixas
    det, st_deter = coletar_deter(cfg, hoje, ctx)
    ctx.usar_deter(det)
    regra = cfg["risco"]
    linhas = {(j, res): publicar.preparar_hexagonos(janelas[j], res, j, ctx, tend, regra)
              for j in janelas for res in cfg["h3"]["resolucoes"]}
    perfis = {r["perfil"] for ls in linhas.values() for r in ls}
    faixas = risco.classificar_perfis(list(perfis), regra, JEV_CACHE)
    jev_status = sorted({v["status"] for v in faixas.values()})

    # 5. Saídas
    indice_mun = {m["codigo"]: i for i, m in enumerate(ctx.municipios)}
    resumo_janelas = {}
    for (j, res), ls in linhas.items():
        gravar_json(DADOS / f"hex_{j}_r{res}.json", {"janela": j, "res": res, "gerado_utc": iso(agora),
                                                     **publicar.colunar(ls, faixas, regra, indice_mun)})
        if res == 6:
            rk = publicar.ranking_municipios(ls, faixas, ctx.municipios, regra)
            gravar_json(DADOS / f"municipios_{j}.json", {"janela": j, "gerado_utc": iso(agora), "municipios": rk})
            resumo_janelas[j] = {"focos": sum(r["focos"] for r in ls), "deteccoes": sum(r["deteccoes"] for r in ls),
                                 "hexagonos": len(ls),
                                 "por_faixa": {f["id"]: sum(faixas[risco.chave(r["perfil"])]["faixa"] == f["id"] for r in ls)
                                               for f in regra["faixas"]}}
    gravar_json(DADOS / "focos_24h.json", publicar.pontos_24h(brutas24))
    if det:
        gravar_json(DADOS / "contexto" / "deter.json", {"desde": det["desde"], "ultimo_alerta": det["ultimo_alerta"],
                                                       "campos": ["lat", "lon", "grupo", "data", "area_km2"], "pontos": det["pontos"]})
    gravar_json(DADOS / "historico" / "municipios_diario.json", publicar.municipios_diario(diarios, ctx))
    gravar_json(DADOS / "historico" / "totais_diarios.json",
                [{"dia": d, "focos": sum(a["focos"] for a in v.values()), "deteccoes": sum(a["deteccoes"] for a in v.values())}
                 for d, v in sorted(diarios.items())])

    sats = sorted(set(st_firms.get("satelites", [])) | set(st_s3.get("satelites", [])))
    estado = {
        "gerado_utc": iso(agora),
        "fontes": {"sentinel3": st_s3, "firms": st_firms},
        "deter": st_deter,
        "contexto": {"ti_disponivel": ctx.ti_disponivel, "raio_km": ctx.raio_km},
        "satelites_que_contribuiram": sats,
        "janelas": resumo_janelas,
        "tendencia": {"base_suficiente": tend["base_suficiente"], "dias_de_historico": len(diarios), **tend["total"]},
        "jev": {"status": jev_status, "modelo": next((v["modelo"] for v in faixas.values() if v["modelo"]), None)},
        "parametros": {"janelas_horas": cfg["janelas_horas"], "h3": cfg["h3"], "deduplicacao": cfg["deduplicacao"],
                       "contexto": {k: v for k, v in cfg["contexto"].items() if not k.startswith("_")},
                       "risco": {k: v for k, v in regra.items() if not k.startswith("_")}},
    }
    gravar_json(DADOS / "estado.json", estado, indent=1)
    removidos = armazem.podar(DETECCOES, cfg["armazem_dias"], hoje)
    log(f"Pronto. Satélites: {', '.join(sats) or 'nenhum'}; janelas {resumo_janelas}; brutos podados {removidos or 'nenhum'}")
    if usar_blob:
        blob.sincronizar(baixados)
    if st_firms.get("status") == "falha" and st_s3.get("status") == "falha":
        sys.exit(1)  # nenhuma fonte de focos: a execução aparece como falha no Actions


def dedup_cfg(cfg):
    d = cfg["deduplicacao"]
    return {"distancia_km_max": d["distancia_km"], "intervalo_min": d["intervalo_min"]}


if __name__ == "__main__":
    main()
