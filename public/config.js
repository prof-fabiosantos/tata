/* Onde o site lê os dados gerados pela ingestão. Em produção: o store público do Vercel Blob
   (o mesmo endereço de config/tata.json → publicacao.dados_url). Localmente: public/data/.
   As camadas fixas (contexto/*.geojson, municipios.json, meta.json) sempre vêm do próprio site. */
window.TATA_DADOS = ["localhost", "127.0.0.1"].includes(location.hostname)
  ? "data/"
  : "https://zjcetjkpfvq6xlcw.public.blob.vercel-storage.com/data/";
