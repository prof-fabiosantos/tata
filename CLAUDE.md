# Tatá — notas para o Claude

Focos de calor na Amazônia Legal (Sentinel-3 FRP + VIIRS) com contexto (TI, UC, DETER), faixas pelo Jev e agente (Jev + Gemini). Visão geral, fontes e operação: [README](README.md). Aqui fica só o que não dá para deduzir do código.

## Ambiente

- Windows, PowerShell 5.1. Use `.\.venv\Scripts\python`. Não instale nada no Python do sistema.
- Testes: `python -m pytest -q tests` (sem rede, sem chaves). Ingestão local sem mexer no Blob: `TATA_BLOB=0`.
- O relógio desta máquina já esteve ~45 min atrasado (como no Pytu). Para hora real, use o cabeçalho `Date` de um servidor.
- Não instale `httpx2` (o starlette sugeriu para o TestClient; parece typosquat). Teste o servidor com uvicorn em segundo plano + curl.

## Princípios (não violar)

- Nunca inventar dados. Fonte que falha aparece como “indisponível”, nunca como zero. Sem 14 dias de histórico, não há tendência.
- IA nunca é fonte de número: o Jev escolhe a faixa e o servidor confere pela regra; o Gemini só redige com os FATOS e cada número é conferido.
- Linguagem: “foco de calor”, nunca “incêndio confirmado”; não atribuir causa ao fogo.
- Segredos só em variáveis de ambiente. O `.env.example` nunca tem valores. Logs com prefixo `TATA:` e sem tokens (a chave do FIRMS vai na URL: não registrar URLs nem exceções do requests).
- Não contornar bloqueios de acesso (por exemplo, trocar User-Agent para passar pelo 403 do GeoServer da FUNAI).
- Textos, comentários e commits em português.

## Git e deploy

- Branch + PR para `main`; o merge é do autor. Commits pequenos por etapa, com `git commit -F arquivo` (acentos).
- Adicione arquivos pelo nome; nada de `git add -A` (já apagou o `.env.example` por engano).
- Vercel: projeto `tata` (time proffabiosantos-projects), produção em https://tata-black.vercel.app. `"framework": null` no `vercel.json` é obrigatório.

## Dados

- Vercel Blob, store público `tata-dados` (id `store_ZJCETJKpFvQ6XlCW`, gru1): `https://zjcetjkpfvq6xlcw.public.blob.vercel-storage.com/`. O endereço está em `config/tata.json` e `public/config.js`.
- CDSE: o download OData exige o token Keycloak com `cdse-public` + usuário/senha. O cliente do Sentinel Hub dá 401. O fluxo NR do FRP pode parar por dias; o NT chega ~33 h depois e substitui o NR do mesmo trecho.
- NR e NT têm formatos diferentes: NT = `FRP_in.nc` (dimensão `fires`); NR = `FRP_MWIR1km_standard.nc` (dimensão `fires_MWIR1km_standard`, com confiança). O parser reconhece pela dimensão. Antes de 30/11/2026 o código só conhecia o NT, porque o NR estava parado.
- Vercel Blob: o token do store já foi invalidado uma vez (entre 29/11 19h39 e 30/11 03h22 UTC), e a ingestão falhou com "Token mismatch". Correção: copiar o token atual do store para o `.env` e para o secret do GitHub.
- GitHub Actions: as execuções agendadas atrasaram horas ou foram puladas nos primeiros dias. Confira a aba Actions.
- FIRMS: `dias` vai de 1 a 5; sem data cobre hoje e os anteriores, com data cobre de data em diante. O S-NPP vinha com 0 focos em 29/11/2026.
- FUNAI: GetFeature dá 403 para clientes automatizados. O arquivo de TIs é baixado à mão.
