"""Caminhos, configuração e log da ingestão."""
import datetime as dt
import json
import os
from pathlib import Path

# TATA_RAIZ permite rodar os testes numa pasta separada, sem tocar nos dados publicados.
RAIZ = Path(os.getenv("TATA_RAIZ", Path(__file__).resolve().parent.parent))
CACHE = RAIZ / "cache"
DADOS = RAIZ / "public" / "data"
CONFIG = Path(__file__).resolve().parent.parent / "config" / "tata.json"


def config() -> dict:
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def agora_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def iso(t: dt.datetime) -> str:
    return t.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def log(msg: str):
    """Logs com prefixo fixo. Nunca imprimir tokens, senhas ou respostas com dados sensíveis."""
    print(f"TATA: {msg}", flush=True)
