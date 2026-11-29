"""Contexto amazônico de cada hexágono: município, terra indígena, unidade de conservação e DETER.

Lê dados/contexto/celulas_res6.json.gz (gerado por scripts/contexto/preparar.py) e o resultado do
DETER da execução. Flags por hexágono res. 6:
- ti / uc: "dentro", "perto" (a até raio_km) ou None, com o nome da área
- deter: por grupo (desmatamento, degradacao, queimada), data do alerta mais recente e área (km²)
  dentro da janela de deter_dias
Na res. 5, uma flag acende se algum filho com foco a tiver; o município é o do filho com mais focos.
"""
import gzip
import json
from collections import Counter
from pathlib import Path

import h3

from .comum import RAIZ

ORDEM_PROX = {"dentro": 2, "perto": 1, None: 0}


class Contexto:
    def __init__(self, pasta_dados: Path | None = None, pasta_publica: Path | None = None):
        pasta_dados = pasta_dados or RAIZ / "dados" / "contexto"
        pasta_publica = pasta_publica or RAIZ / "public" / "data" / "contexto"
        with gzip.open(pasta_dados / "celulas_res6.json.gz", "rt", encoding="utf-8") as f:
            c = json.load(f)
        self.raio_km = c["raio_km"]
        self._i = {k: i for i, k in enumerate(c["h3"])}
        self._c = c
        self.municipios = json.loads((pasta_publica / "municipios.json").read_text(encoding="utf-8"))
        self.ucs = json.loads((pasta_dados / "ucs.json").read_text(encoding="utf-8"))
        tis = pasta_dados / "tis.json"
        self.tis = json.loads(tis.read_text(encoding="utf-8")) if tis.exists() else None
        self.deter = None  # preenchido por usar_deter()

    @property
    def celulas(self) -> set[str]:
        return set(self._i)

    @property
    def ti_disponivel(self) -> bool:
        return self.tis is not None

    def na_amazonia_legal(self, cel6: str) -> bool:
        return cel6 in self._i

    def usar_deter(self, resultado: dict | None):
        """resultado de deter.coletar(); None se o DETER falhou nesta execução."""
        self.deter = resultado

    def _area(self, cel6, tipo, lista):
        i = self._i[cel6]
        d, p = self._c[f"{tipo}_dentro"][i], self._c[f"{tipo}_perto"][i]
        if d >= 0:
            return {"situacao": "dentro", "nome": lista[d]["nome"]}
        if p >= 0:
            return {"situacao": "perto", "nome": lista[p]["nome"]}
        return None

    def res6(self, cel6: str) -> dict | None:
        """Contexto de um hexágono res. 6, ou None se ele estiver fora da Amazônia Legal."""
        if cel6 not in self._i:
            return None
        m = self.municipios[self._c["municipio"][self._i[cel6]]]
        return {
            "municipio": m["codigo"], "municipio_nome": m["nome"], "uf": m["uf"],
            "ti": self._area(cel6, "ti", self.tis) if self.tis is not None else None,
            "uc": self._area(cel6, "uc", self.ucs),
            "deter": (self.deter["celulas"].get(cel6) if self.deter else None),
        }

    def res5(self, cel5: str, filhos_com_foco: dict[str, int]) -> dict | None:
        """filhos_com_foco: {cel6: focos}. Agrega o contexto dos filhos que têm foco."""
        ctx = {c: self.res6(c) for c in filhos_com_foco}
        ctx = {c: x for c, x in ctx.items() if x}
        if not ctx:
            return None
        principal = max(ctx, key=lambda c: (filhos_com_foco[c], c))
        out = {k: ctx[principal][k] for k in ("municipio", "municipio_nome", "uf")}
        out["municipios"] = sorted(Counter(x["municipio"] for x in ctx.values()))
        for tipo in ("ti", "uc"):
            melhores = [x[tipo] for x in ctx.values() if x[tipo]]
            out[tipo] = max(melhores, key=lambda a: ORDEM_PROX[a["situacao"]]) if melhores else None
        deter = {}
        for x in ctx.values():
            for g, e in (x["deter"] or {}).items():
                d = deter.setdefault(g, {"ultimo": e["ultimo"], "area_km2": 0.0})
                d["ultimo"] = max(d["ultimo"], e["ultimo"])
                d["area_km2"] = round(d["area_km2"] + e["area_km2"], 3)
        out["deter"] = deter or None
        return out

    @staticmethod
    def pai(cel6: str, res: int = 5) -> str:
        return h3.cell_to_parent(cel6, res)
