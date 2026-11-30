"""Copernicus Data Space Ecosystem: busca e download do produto Sentinel-3 SLSTR FRP (SL_2_FRP___).

- Busca: catálogo OData, público (não precisa de token).
- Download: exige o token do Keycloak do CDSE obtido com usuário e senha (client_id "cdse-public").
  O token do cliente OAuth do Sentinel Hub (client_credentials, usado no Pytu e no Akub) recebe
  401 no download OData (conferido em 29/11/2026).
- Só o arquivo FRP_in.nc é baixado, pela API de nós do OData, em vez do zip inteiro
  (~2 MB no NRT, ~70 MB no NT).

Versões do mesmo trecho de órbita: NR (quase em tempo real, ~1,5 h depois da passagem) e NT
(definitivo, ~1,5 dia depois). Ficamos com uma só por trecho: a NT quando existe, senão a NR.
"""
import datetime as dt
import re
import time
from pathlib import Path

import requests

from .comum import log

CATALOGO = "https://catalogue.dataspace.copernicus.eu/odata/v1/Products"
DOWNLOAD = "https://download.dataspace.copernicus.eu/odata/v1/Products"
TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
ARQUIVO = "FRP_in.nc"
# O arquivo de medição muda com a versão do produto (conferido em arquivos reais em 29 e 30/11/2026):
#   NT, baseline 005 (ESA): FRP_in.nc
#   NR, baseline 003 (EUMETSAT, IPF 04.05): FRP_MWIR1km_standard.nc, o "FRP de referência"; o mesmo
#   produto traz ainda FRP_MWIR1km_alternative, FRP_SWIR500m e um arquivo combinado, não usados.
ARQUIVOS = ("FRP_in.nc", "FRP_MWIR1km_standard.nc")
PRIORIDADE = {"NT": 2, "ST": 1, "NR": 0}  # NT definitivo > ST > NR

# S3B_SL_2_FRP____20261127T150653_20261127T150953_20261127T164453_0179_127_196______MAR_O_NR_003.SEN3
NOME = re.compile(
    r"^(?P<missao>S3[AB])_SL_2_FRP____(?P<inicio>\d{8}T\d{6})_(?P<fim>\d{8}T\d{6})_(?P<criacao>\d{8}T\d{6})_"
    r".*_(?P<timeliness>NR|NT|ST)_(?P<baseline>\d{3})\.SEN3$")


def _t(s: str) -> dt.datetime:
    return dt.datetime.strptime(s, "%Y%m%dT%H%M%S").replace(tzinfo=dt.timezone.utc)


def ler_nome(nome: str) -> dict | None:
    """Campos do nome do produto. Devolve None se o nome não for de um FRP do SLSTR."""
    m = NOME.match(nome)
    if not m:
        return None
    g = m.groupdict()
    return {"missao": g["missao"], "inicio": _t(g["inicio"]), "fim": _t(g["fim"]),
            "criacao": _t(g["criacao"]), "timeliness": g["timeliness"], "baseline": g["baseline"]}


def escolher_versoes(produtos: list[dict], aceitas=("NR", "NT")) -> list[dict]:
    """Uma versão por trecho de órbita (missão + início + fim): a de maior prioridade e, empatando,
    a criada por último. `produtos` são itens do catálogo com 'Name' (e o resto é preservado)."""
    melhor = {}
    for p in produtos:
        n = ler_nome(p["Name"])
        if not n or n["timeliness"] not in aceitas:
            continue
        chave = (n["missao"], n["inicio"], n["fim"])
        nota = (PRIORIDADE[n["timeliness"]], n["criacao"])
        if chave not in melhor or nota > melhor[chave][0]:
            melhor[chave] = (nota, {**p, "_nome": n})
    return sorted((v for _, v in melhor.values()), key=lambda p: (p["_nome"]["inicio"], p["_nome"]["missao"]))


def filtro_busca(bbox, inicio: dt.datetime, fim: dt.datetime) -> str:
    o, s, l, n = bbox
    poligono = f"POLYGON(({o} {s},{l} {s},{l} {n},{o} {n},{o} {s}))"
    fmt = "%Y-%m-%dT%H:%M:%S.000Z"
    return (f"Collection/Name eq 'SENTINEL-3' and contains(Name,'SL_2_FRP___') "
            f"and ContentDate/Start ge {inicio.strftime(fmt)} and ContentDate/Start lt {fim.strftime(fmt)} "
            f"and OData.CSC.Intersects(area=geography'SRID=4326;{poligono}')")


def buscar(bbox, inicio: dt.datetime, fim: dt.datetime, sessao=None) -> list[dict]:
    """Todos os produtos FRP que cruzam o bbox no intervalo (paginando)."""
    sessao = sessao or requests.Session()
    params = {"$filter": filtro_busca(bbox, inicio, fim), "$top": 200, "$orderby": "ContentDate/Start asc",
              "$select": "Id,Name,ContentLength,PublicationDate,ContentDate,Online"}
    url, itens = CATALOGO, []
    while url:
        r = sessao.get(url, params=params, timeout=60)
        r.raise_for_status()
        j = r.json()
        itens += j.get("value", [])
        url, params = j.get("@odata.nextLink"), None  # o nextLink já traz os parâmetros
    return itens


class Token:
    """Token de download do CDSE (Keycloak). Renova sozinho antes de expirar."""

    def __init__(self, usuario: str, senha: str, sessao=None):
        if not usuario or not senha:
            raise RuntimeError("CDSE_USERNAME e CDSE_PASSWORD não configurados")
        self._dados = {"grant_type": "password", "client_id": "cdse-public", "username": usuario, "password": senha}
        self._sessao = sessao or requests.Session()
        self._valor, self._expira, self._refresh = None, 0.0, None

    def _pedir(self, dados):
        r = self._sessao.post(TOKEN_URL, data=dados, timeout=30)
        if r.status_code >= 400:
            # Não repassa o corpo da resposta: pode ecoar dados da conta.
            raise RuntimeError(f"CDSE recusou o token (HTTP {r.status_code})")
        j = r.json()
        self._valor, self._refresh = j["access_token"], j.get("refresh_token")
        self._expira = time.time() + int(j.get("expires_in", 600)) - 60

    def __call__(self) -> str:
        if not self._valor or time.time() >= self._expira:
            if self._refresh:
                try:
                    self._pedir({"grant_type": "refresh_token", "client_id": "cdse-public", "refresh_token": self._refresh})
                    return self._valor
                except RuntimeError:
                    pass
            self._pedir(self._dados)
        return self._valor


def _url_nos(produto: dict, caminho: list[str]) -> str:
    return f"{DOWNLOAD}({produto['Id']})" + "".join(f"/Nodes({c})" for c in caminho)


def extrair_do_zip(zip_path, destino, nomes=ARQUIVOS) -> int:
    """Copia de dentro do zip o primeiro arquivo com um dos `nomes` (na ordem dada), em qualquer pasta."""
    import shutil
    import zipfile
    with zipfile.ZipFile(zip_path) as z:
        por_nome = {m.rsplit("/", 1)[-1]: m for m in z.namelist()}
        membro = next((por_nome[n] for n in nomes if n in por_nome), None)
        if membro is None:
            raise RuntimeError(f"nenhum de {list(nomes)} no produto")
        with z.open(membro) as origem, open(destino, "wb") as saida:
            shutil.copyfileobj(origem, saida)
    return Path(destino).stat().st_size


def baixar_frp(produto: dict, token: Token, destino, sessao=None) -> int:
    """Baixa só o arquivo de medição do FRP (ver ARQUIVOS) para `destino`. Devolve o número de bytes.
    Tenta cada nome pela API de nós do OData. Se nenhum estiver no caminho padrão (produtos NT do S3B
    de 25 e 26/11/2026 trazem o arquivo em data/WORK/PUG_S3B_SL_2_FRP-03.51/<número>/, e a API
    responde 404 ali), baixa o zip do produto (~70 MB), extrai o arquivo e apaga o zip."""
    sessao = sessao or requests.Session()
    pasta = produto["Name"]
    for nome in ARQUIVOS:
        try:
            return _baixar(_url_nos(produto, [pasta, nome]) + "/$value", pasta, token, destino, sessao)
        except ArquivoAusente:
            continue
    log(f"  {pasta[:47]}…: arquivo de FRP fora do caminho padrão; baixando o produto inteiro")
    zip_path = Path(str(destino) + ".zip")
    try:
        _baixar(f"{DOWNLOAD}({produto['Id']})/$value", pasta, token, zip_path, sessao)
        return extrair_do_zip(zip_path, destino)
    finally:
        zip_path.unlink(missing_ok=True)


class ArquivoAusente(RuntimeError):
    pass


def _baixar(url: str, pasta: str, token: Token, destino, sessao) -> int:
    for tentativa in range(3):
        # O servidor de download redireciona; o requests tira o Authorization ao mudar de host,
        # então seguimos o redirecionamento à mão, mantendo o token.
        r = sessao.get(url, headers={"Authorization": f"Bearer {token()}"}, allow_redirects=False, timeout=120)
        while r.status_code in (301, 302, 303, 307, 308):
            r = sessao.get(r.headers["Location"], headers={"Authorization": f"Bearer {token()}"},
                           allow_redirects=False, timeout=120, stream=True)
        if r.status_code == 200:
            n = 0
            with open(destino, "wb") as f:
                for bloco in r.iter_content(1 << 16):
                    f.write(bloco)
                    n += len(bloco)
            return n
        if r.status_code == 404:
            raise ArquivoAusente("arquivo ausente no caminho padrão")
        if r.status_code in (429, 500, 502, 503, 504) and tentativa < 2:
            espera = int(r.headers.get("Retry-After", 10 * (tentativa + 1)))
            log(f"  download {pasta[:31]}…: HTTP {r.status_code}, nova tentativa em {espera} s")
            time.sleep(min(espera, 120))
            continue
        raise RuntimeError(f"download recusado (HTTP {r.status_code})")
    raise RuntimeError("download falhou depois de 3 tentativas")
