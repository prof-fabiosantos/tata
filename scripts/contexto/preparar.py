"""Prepara as camadas de contexto do Tatá (roda uma vez e quando as fontes forem atualizadas).

    python scripts/contexto/preparar.py

Entradas (baixadas para cache/contexto/, fora do Git):
- IBGE, Amazônia Legal 2024: limite e municípios (geoftp do IBGE). Nomes dos municípios pela API de
  localidades do IBGE (o DBF do shapefile tem bytes inválidos em alguns nomes).
- MMA, CNUC 2025_08 (polígonos das unidades de conservação), CC BY. O CNUC 2026_07 só está num link
  de SharePoint; para usá-lo, baixe o zip no navegador e passe --cnuc caminho.zip.
- FUNAI, terras indígenas: o GeoServer da FUNAI recusa clientes automatizados (HTTP 403). Baixe o
  shapefile no navegador (https://www.gov.br/funai/pt-br/atuacao/terras-indigenas/geoprocessamento-e-mapas)
  e passe --tis caminho (zip ou geojson). Sem ele, a camada de TI fica marcada como indisponível.

Saídas:
- dados/contexto/celulas_res6.json.gz: cada hexágono H3 res. 6 com centro na Amazônia Legal →
  município e índices de TI/UC (dentro / a até RAIO km). Usado pela ingestão.
- public/data/contexto/*.geojson: limite, estados, TIs e UCs simplificados para o mapa.
- public/data/contexto/municipios.json e meta.json (fontes, versões, licenças, data).
"""
import argparse
import datetime as dt
import gzip
import json
import struct
import sys
import zipfile
from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import requests
import shapely
from shapely.geometry import mapping

RAIZ = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(RAIZ))
from ingestao.comum import config, log  # noqa: E402

CACHE = RAIZ / "cache" / "contexto"
SAIDA_DADOS = RAIZ / "dados" / "contexto"
SAIDA_PUBLICA = RAIZ / "public" / "data" / "contexto"
IBGE = "https://geoftp.ibge.gov.br/organizacao_do_territorio/estrutura_territorial/amazonia_legal/2024"
FONTES = {
    "limite": f"{IBGE}/Limites_Amazonia_Legal_2024_shp.zip",
    "municipios": f"{IBGE}/Mun_Amazonia_Legal_2024_shp.zip",
    "cnuc": "https://dados.mma.gov.br/dataset/44b6dc8a-dc82-4a84-8d95-1b0da7c85dac/resource/"
            "6ba9a557-87e8-4882-acb7-b3e0f0ea192d/download/shp_cnuc_2025_08.zip",
}
NOMES_IBGE = "https://servicodados.ibge.gov.br/api/v1/localidades/municipios?view=nivelado"
ALBERS = "ESRI:102033"  # South America Albers Equal Area: buffer em metros
RES = 6
SIMPLIFICA_GRAUS = 0.005  # ~500 m, só para o mapa e o buffer; a pertinência usa a geometria original
CAMPOS_TI = {"nome": ["terrai_nom", "nome_ti", "nome", "NOME", "TERRAI_NOM", "ti_nome"],
             "etnia": ["etnia_nome", "etnia", "ETNIA_NOME", "povo"],
             "fase": ["fase_ti", "fase", "FASE_TI", "situacao"],
             "codigo": ["terrai_cod", "TERRAI_COD", "codigo", "cod_ti", "id"]}


def baixar(nome: str, url: str) -> Path:
    destino = CACHE / Path(url).name
    if destino.exists() and destino.stat().st_size > 0:
        log(f"{nome}: usando cache {destino.name}")
        return destino
    CACHE.mkdir(parents=True, exist_ok=True)
    log(f"{nome}: baixando {url}")
    with requests.get(url, stream=True, timeout=600) as r:
        r.raise_for_status()
        with open(destino.with_suffix(".parcial"), "wb") as f:
            for bloco in r.iter_content(1 << 20):
                f.write(bloco)
    destino.with_suffix(".parcial").rename(destino)
    return destino


def ler_dbf_utf8(zip_path: Path, nome_dbf: str, campos: list[str], codificacao: str = "utf-8") -> list[dict]:
    """Lê os atributos de um DBF dentro do zip, decodificando com substituição só dos bytes
    inválidos (o CNUC tem campos cortados no meio de um caractere acentuado). A biblioteca de leitura
    erra os acentos desses arquivos, por isso o DBF é lido aqui."""
    with zipfile.ZipFile(zip_path) as z:
        b = z.read(nome_dbf)
    n, tam_cab, tam_reg = struct.unpack("<IHH", b[4:12])
    defs, pos = [], 32
    while b[pos] != 0x0D:
        nome = b[pos:pos + 11].split(b"\x00")[0].decode("ascii")
        defs.append((nome, b[pos + 16]))
        pos += 32
    out = []
    for i in range(n):
        reg = b[tam_cab + i * tam_reg: tam_cab + (i + 1) * tam_reg]
        if reg[:1] == b"*":
            out.append(None)  # apagado; mantém a ordem alinhada à geometria
            continue
        p, linha = 1, {}
        for nome, largura in defs:
            if nome in campos:
                linha[nome] = reg[p:p + largura].decode(codificacao, errors="replace").strip()
            p += largura
        out.append(linha)
    return out


def nomes_municipios() -> dict[str, str]:
    r = requests.get(NOMES_IBGE, timeout=120)
    r.raise_for_status()
    return {str(m["municipio-id"]): m["municipio-nome"] for m in r.json()}


def celulas_do_poligono(geom, res=RES) -> set[str]:
    if geom is None or geom.is_empty:
        return set()
    forma = h3.geo_to_h3shape(mapping(geom))
    return set(h3.h3shape_to_cells_experimental(forma, res, contain="overlap"))


def codificacao_do_zip(z: zipfile.ZipFile, base: str) -> str:
    """Codificação declarada no .cst (FUNAI) ou no .cpg; UTF-8 se não houver."""
    for ext in (".cst", ".cpg"):
        if base + ext in z.namelist():
            nome = z.read(base + ext).decode("ascii", errors="ignore").strip().lower()
            return {"iso-8859-1": "latin-1", "88591": "latin-1", "1252": "cp1252"}.get(nome, nome or "utf-8")
    return "utf-8"


def ler_tis(caminho: Path) -> gpd.GeoDataFrame:
    if caminho.suffix == ".zip":
        with zipfile.ZipFile(caminho) as z:
            shp = next(n for n in z.namelist() if n.endswith(".shp"))
            cod = codificacao_do_zip(z, shp[:-4])
        campos = [c for opcoes in CAMPOS_TI.values() for c in opcoes]
        attrs = ler_dbf_utf8(caminho, shp[:-4] + ".dbf", campos, cod)
        gdf = gpd.read_file(f"zip://{caminho}!{shp}", columns=[])
        attrs = [a for a in attrs if a is not None]
        if len(attrs) != len(gdf):
            raise SystemExit(f"TIs: {len(attrs)} registros no DBF e {len(gdf)} geometrias; não dá para alinhar")
        for c in sorted({k for a in attrs for k in a}):
            gdf[c] = [a.get(c) for a in attrs]
        log(f"TIs: {len(gdf)} polígonos (atributos em {cod})")
    else:
        gdf = gpd.read_file(caminho)
    log(f"TIs: {len(gdf)} polígonos; campos: {[c for c in gdf.columns if c != 'geometry']}")
    escolhidos = {}
    for alvo, opcoes in CAMPOS_TI.items():
        escolhidos[alvo] = next((c for c in opcoes if c in gdf.columns), None)
    log(f"TIs: campos usados {escolhidos}")
    if not escolhidos["nome"]:
        raise SystemExit("Não achei o campo com o nome da TI. Confira os campos listados acima e ajuste CAMPOS_TI.")
    out = gpd.GeoDataFrame({k: (gdf[v].astype(str) if v else None) for k, v in escolhidos.items()},
                           geometry=gdf.geometry, crs=gdf.crs)
    return out.to_crs(4326)


def flags(areas: gpd.GeoDataFrame, celulas_al: set[str], raio_km: float, rotulo: str):
    """{celula: índice da área} para 'dentro' e para 'a até raio_km'. Uma célula em mais de uma
    área fica com a de menor índice (as áreas vêm ordenadas por nome)."""
    dentro, perto = {}, {}
    buffer = areas.to_crs(ALBERS).geometry.simplify(SIMPLIFICA_GRAUS * 111_000).buffer(raio_km * 1000).to_crs(4326)
    for i, (g, gb) in enumerate(zip(areas.geometry, buffer)):
        for c in celulas_do_poligono(g) & celulas_al:
            dentro.setdefault(c, i)
        for c in celulas_do_poligono(gb) & celulas_al:
            perto.setdefault(c, i)
    log(f"{rotulo}: {len(dentro)} células dentro, {len(perto)} a até {raio_km:g} km")
    return dentro, perto


def geojson_simplificado(gdf: gpd.GeoDataFrame, props: list[str], destino: Path, tolerancia=SIMPLIFICA_GRAUS):
    g = gdf[props + ["geometry"]].copy()
    g["geometry"] = shapely.set_precision(g.geometry.simplify(tolerancia, preserve_topology=True), 0.001)
    g = g[~g.geometry.is_empty]
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(g.to_json(drop_id=True, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    log(f"  gravado {destino.relative_to(RAIZ)} ({destino.stat().st_size // 1024} KB, {len(g)} feições)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tis", type=Path, help="shapefile (zip) ou geojson das TIs, baixado da FUNAI")
    ap.add_argument("--cnuc", type=Path, help="zip do CNUC mais novo, se baixado à mão")
    a = ap.parse_args()
    cfg = config()
    raio = cfg["contexto"]["raio_km"]

    # 1. Limite e células da Amazônia Legal
    limite = gpd.read_file(f"zip://{baixar('limite', FONTES['limite'])}").to_crs(4326)
    geom_al = shapely.union_all(limite.geometry.values)
    candidatas = celulas_do_poligono(geom_al)
    cel = sorted(candidatas)
    centros = np.array([h3.cell_to_latlng(c) for c in cel])
    pts = shapely.points(centros[:, 1], centros[:, 0])
    shapely.prepare(geom_al)
    dentro_al = shapely.contains(geom_al, pts)
    cel = [c for c, ok in zip(cel, dentro_al) if ok]
    pts = pts[dentro_al]
    log(f"Amazônia Legal: {len(cel)} células H3 res. {RES} com centro dentro do limite")

    # 2. Município de cada célula (pelo centro)
    mun = gpd.read_file(f"zip://{baixar('municipios', FONTES['municipios'])}", columns=["CD_MUN", "SIGLA_UF"]).to_crs(4326)
    nomes = nomes_municipios()
    mun["nome"] = mun.CD_MUN.map(nomes)
    sem_nome = mun[mun.nome.isna()]
    if len(sem_nome):
        raise SystemExit(f"Municípios sem nome na API do IBGE: {list(sem_nome.CD_MUN)[:5]}")
    mun = mun.sort_values("CD_MUN").reset_index(drop=True)
    arvore = shapely.STRtree(mun.geometry.values)
    i_pt, i_mun = arvore.query(pts, predicate="within")
    mun_da_celula = np.full(len(cel), -1)
    mun_da_celula[i_pt] = i_mun
    faltam = np.where(mun_da_celula < 0)[0]
    if len(faltam):  # centro caiu num vão entre polígonos (borda, rio): município mais próximo
        mun_da_celula[faltam] = arvore.query_nearest(pts[faltam], return_distance=False)[1]
    log(f"Municípios: {len(mun)}; {len(faltam)} células atribuídas pelo município mais próximo")
    celulas_al = set(cel)

    # 3. Unidades de conservação
    cnuc_zip = a.cnuc or baixar("cnuc", FONTES["cnuc"])
    with zipfile.ZipFile(cnuc_zip) as z:
        shp = next(n for n in z.namelist() if n.endswith(".shp") and "pontos" not in n)
    attrs = ler_dbf_utf8(cnuc_zip, shp[:-4] + ".dbf", ["cd_cnuc", "nome_uc", "categoria", "grupo", "esfera", "situacao"])
    ucs = gpd.read_file(f"zip://{cnuc_zip}!{shp}", columns=[]).to_crs(4326)
    for campo in ("cd_cnuc", "nome_uc", "categoria", "grupo", "esfera"):
        ucs[campo] = [(r or {}).get(campo, "") for r in attrs]
    ucs = ucs[ucs.geometry.notna() & ucs.intersects(geom_al)].sort_values("nome_uc").reset_index(drop=True)
    log(f"UCs na Amazônia Legal: {len(ucs)} (CNUC {Path(cnuc_zip).stem})")
    uc_dentro, uc_perto = flags(ucs, celulas_al, raio, "UC")

    # 4. Terras indígenas (opcional)
    ti_dentro, ti_perto, tis = {}, {}, None
    if a.tis:
        tis = ler_tis(a.tis)
        tis = tis[tis.geometry.notna() & tis.intersects(geom_al)].sort_values("nome").reset_index(drop=True)
        log(f"TIs na Amazônia Legal: {len(tis)}")
        ti_dentro, ti_perto = flags(tis, celulas_al, raio, "TI")
    else:
        log("TIs: arquivo não informado (--tis); camada marcada como indisponível")

    # 5. Saídas
    SAIDA_DADOS.mkdir(parents=True, exist_ok=True)
    gerado = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    menos1 = lambda d, c: d.get(c, -1)  # noqa: E731
    celulas = {"res": RES, "gerado_utc": gerado, "raio_km": raio,
               "colunas": ["municipio", "ti_dentro", "ti_perto", "uc_dentro", "uc_perto"],
               "h3": cel,
               "municipio": [int(i) for i in mun_da_celula],
               "ti_dentro": [menos1(ti_dentro, c) for c in cel], "ti_perto": [menos1(ti_perto, c) for c in cel],
               "uc_dentro": [menos1(uc_dentro, c) for c in cel], "uc_perto": [menos1(uc_perto, c) for c in cel]}
    with gzip.open(SAIDA_DADOS / "celulas_res6.json.gz", "wt", encoding="utf-8") as f:
        json.dump(celulas, f, separators=(",", ":"))
    log(f"  gravado dados/contexto/celulas_res6.json.gz ({(SAIDA_DADOS / 'celulas_res6.json.gz').stat().st_size // 1024} KB)")

    SAIDA_PUBLICA.mkdir(parents=True, exist_ok=True)
    municipios = [{"codigo": r.CD_MUN, "nome": r.nome, "uf": r.SIGLA_UF} for r in mun.itertuples()]
    (SAIDA_PUBLICA / "municipios.json").write_text(json.dumps(municipios, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (SAIDA_DADOS / "ucs.json").write_text(json.dumps(
        [{"codigo": r.cd_cnuc, "nome": r.nome_uc, "categoria": r.categoria, "grupo": r.grupo, "esfera": r.esfera}
         for r in ucs.itertuples()], ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    if tis is not None:
        (SAIDA_DADOS / "tis.json").write_text(json.dumps(
            [{"codigo": r.codigo, "nome": r.nome, "etnia": r.etnia, "fase": r.fase} for r in tis.itertuples()],
            ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    geojson_simplificado(limite.assign(nome="Amazônia Legal"), ["nome"], SAIDA_PUBLICA / "amazonia_legal.geojson")
    estados = mun.dissolve(by="SIGLA_UF").reset_index().rename(columns={"SIGLA_UF": "uf"})
    estados["geometry"] = estados.geometry.intersection(geom_al)
    geojson_simplificado(estados, ["uf"], SAIDA_PUBLICA / "estados.geojson")
    geojson_simplificado(ucs.rename(columns={"nome_uc": "nome"}), ["nome", "categoria", "grupo"], SAIDA_PUBLICA / "uc.geojson")
    if tis is not None:
        geojson_simplificado(tis, ["nome", "etnia", "fase"], SAIDA_PUBLICA / "ti.geojson")

    meta = {"gerado_utc": gerado, "h3_res": RES, "raio_km": raio, "celulas": len(cel),
            "fontes": {
                "amazonia_legal": {"fonte": "IBGE, Amazônia Legal 2024", "url": FONTES["limite"], "licenca": "uso livre com citação da fonte (IBGE)"},
                "municipios": {"fonte": "IBGE, municípios da Amazônia Legal 2024 + API de localidades", "url": FONTES["municipios"],
                               "licenca": "uso livre com citação da fonte (IBGE)", "quantidade": len(mun)},
                "uc": {"fonte": f"MMA, Cadastro Nacional de Unidades de Conservação ({Path(cnuc_zip).stem})",
                       "url": str(a.cnuc or FONTES["cnuc"]), "licenca": "CC BY (dados.mma.gov.br)", "quantidade": len(ucs)},
                "ti": ({"fonte": "FUNAI, terras indígenas", "arquivo": a.tis.name, "licenca": "dados abertos da FUNAI (citar a fonte)",
                        "quantidade": len(tis)} if tis is not None else {"fonte": "FUNAI", "indisponivel": True,
                        "motivo": "arquivo da FUNAI ainda não carregado"})}}
    (SAIDA_PUBLICA / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    log("Contexto pronto.")


if __name__ == "__main__":
    main()
