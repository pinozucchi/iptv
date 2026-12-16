import gzip
import json
import logging
import os
import random
import time
import uuid
from io import BytesIO
from urllib.parse import urlsplit, urlunsplit
import requests
import urllib3

# Disabilita gli avvisi per richieste non verificate
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# --- Configurazione ---
CARTELLA_OUTPUT = "playlists"
FILE_UNICO_PINOZ = "pinoz.m3u"
ENV_URL_LISTA_ESTERNA_CM = "URL_LISTA_ESTERNA_CM"
URL_LISTA_ESTERNA_CM_FALLBACK = (
    "https://www.davidefulgione.com/cm_test_m3u.php"
    "?t=22bf76b4b7f7d675bb72df82eceb10251da3ba284571e5fd12e1440fcecbe260"
)
FILE_LISTA_ESTERNA_CM = "esterna_cm.m3u"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
TIMEOUT_RICHIESTA = 30
REGIONE_TARGET = "it"
NOME_PAESE = "Italia"

URL_EPG_IT = ",".join([
    "https://raw.githubusercontent.com/pinozucchi/epg/main/epgs/light-epg.xml.gz"
])

# Traduzione / normalizzazione delle categorie in italiano
MAPPA_GRUPPI_IT = {
    "News": "Notizie",
    "News & Opinion": "Notizie",
    "Entertainment": "Intrattenimento",
    "Movies": "Film",
    "Cinema": "Film",
    "Drama": "Serie TV & Drama",
    "Comedy": "Commedia",
    "Crime": "Crime & Gialli",
    "Reality": "Reality",
    "Lifestyle": "Lifestyle",
    "Music": "Musica",
    "Kids": "Bambini",
    "Anime": "Anime",
    "Sports": "Sport",
    "Sport": "Sport",
    "Documentary": "Documentari",
    "Science & Tech": "Scienza e Tecnologia",
    "History": "Storia",
    "Travel": "Viaggi",
    "Food": "Cucina",
    "Gaming": "Gaming",
    "Other": "Altro",
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
)
logger = logging.getLogger(__name__)


# --- Funzioni di Supporto ---

def maschera_url_log(url):
    """Rimuove la query string dall'URL per evitare di esporre token nei log."""
    try:
        parti = urlsplit(url)
        if parti.query:
            return urlunsplit((parti.scheme, parti.netloc, parti.path, "***", ""))
        return url
    except Exception:
        return "<url>"


def risolvi_url_lista_esterna():
    """Legge l'URL da variabile d'ambiente / GitHub Secret con fallback sicuro."""
    valore_env = os.getenv(ENV_URL_LISTA_ESTERNA_CM)
    if valore_env is not None:
        candidato = valore_env.strip().strip('"').strip("'")
        if candidato.startswith(("http://", "https://")):
            logger.info(
                f"Lista esterna: URL caricato da variabile d'ambiente '{ENV_URL_LISTA_ESTERNA_CM}'."
            )
            return candidato
        logger.warning(
            f"Lista esterna: valore non valido in '{ENV_URL_LISTA_ESTERNA_CM}'; "
            "uso il fallback configurato."
        )
    else:
        logger.info(
            f"Lista esterna: variabile '{ENV_URL_LISTA_ESTERNA_CM}' non impostata; "
            "uso il fallback configurato."
        )
    return URL_LISTA_ESTERNA_CM_FALLBACK


def assicura_cartella_output():
    os.makedirs(CARTELLA_OUTPUT, exist_ok=True)


def fotografa_file(prefissi):
    """Restituisce l'insieme dei file esistenti in CARTELLA_OUTPUT con i prefissi indicati."""
    esistenti = set()
    if not os.path.exists(CARTELLA_OUTPUT):
        return esistenti
    for nome_file in os.listdir(CARTELLA_OUTPUT):
        if any(nome_file.startswith(p) for p in prefissi):
            esistenti.add(nome_file)
    return esistenti


def rimuovi_file(nomi_file):
    for nome_file in nomi_file:
        percorso = os.path.join(CARTELLA_OUTPUT, nome_file)
        try:
            if os.path.isfile(percorso) or os.path.islink(percorso):
                os.unlink(percorso)
                logger.info(f"Rimosso file obsoleto: {percorso}")
        except Exception as e:
            logger.error(f"Impossibile eliminare {percorso}: {e}")


def scarica_url(
    url,
    is_json=True,
    is_gzipped=False,
    headers=None,
    stream=False,
    tentativi=3,
    maschera_query_log=False,
):
    headers = headers or {"User-Agent": USER_AGENT}
    url_log = maschera_url_log(url) if maschera_query_log else url
    for i in range(tentativi):
        try:
            risposta = requests.get(
                url, headers=headers, timeout=TIMEOUT_RICHIESTA, stream=stream
            )
            if risposta.status_code == 429:
                attesa = (i + 1) * 10 + random.uniform(0, 5)
                logger.warning(f"Troppe richieste (429) su {url_log}. Attesa di {attesa:.1f}s...")
                time.sleep(attesa)
                continue
            risposta.raise_for_status()
            contenuto = risposta.content
            if is_gzipped:
                try:
                    with gzip.GzipFile(fileobj=BytesIO(contenuto), mode="rb") as f:
                        contenuto = f.read().decode("utf-8")
                except (OSError, gzip.BadGzipFile):
                    contenuto = contenuto.decode("utf-8")
            else:
                contenuto = contenuto.decode("utf-8", errors="replace")
            return json.loads(contenuto) if is_json else contenuto
        except Exception as e:
            logger.warning(f"Download fallito da {url_log} (tentativo {i + 1}/{tentativi}): {e}")
            if i < tentativi - 1:
                time.sleep(5)
    return None


def scrivi_file_m3u(nome_file, contenuto):
    percorso = os.path.join(CARTELLA_OUTPUT, nome_file)
    with open(percorso, "w", encoding="utf-8") as f:
        f.write(contenuto)
    logger.info(f"File salvato: {percorso}")


def traduci_gruppo(nome_gruppo):
    if not nome_gruppo:
        return "Altro"
    return MAPPA_GRUPPI_IT.get(nome_gruppo.strip(), nome_gruppo.strip())


def formatta_extinf(channel_id, tvg_id, tvg_chno, tvg_name, tvg_logo, group_title, nome_visualizzato):
    chno_str = str(tvg_chno) if tvg_chno and str(tvg_chno).isdigit() else ""
    nome_pulito = tvg_name.replace('"', "'")
    gruppo_pulito = group_title.replace('"', "'")
    titolo_pulito = nome_visualizzato.replace(",", "")
    return (
        f'#EXTINF:-1 channel-id="{channel_id}" tvg-id="{tvg_id}" tvg-chno="{chno_str}" '
        f'tvg-name="{nome_pulito}" tvg-logo="{tvg_logo}" '
        f'group-title="{gruppo_pulito}",{titolo_pulito}\n'
    )


def estrai_voci_m3u(nome_file):
    """Legge un file M3U in CARTELLA_OUTPUT e restituisce una lista di tuple (blocco_extinf, url)."""
    percorso = os.path.join(CARTELLA_OUTPUT, nome_file)
    if not os.path.isfile(percorso):
        return []

    voci = []
    blocco_corrente = []
    in_voce = False

    with open(percorso, "r", encoding="utf-8", errors="replace") as f:
        for riga in f:
            riga_pulita = riga.strip()
            if not riga_pulita or riga_pulita.startswith("#EXTM3U"):
                continue
            if riga_pulita.startswith("#EXTINF:"):
                blocco_corrente = [riga_pulita + "\n"]
                in_voce = True
            elif in_voce:
                if riga_pulita.startswith("#"):
                    blocco_corrente.append(riga_pulita + "\n")
                else:
                    voci.append(("".join(blocco_corrente), riga_pulita + "\n"))
                    blocco_corrente = []
                    in_voce = False
    return voci


# --- Generatori Servizi ---

def genera_m3u_esterna_cm():
    """Scarica e salva la lista M3U esterna da inserire prima dei canali generati."""
    logger.info("Avvio download playlist M3U esterna...")
    url_esterna = risolvi_url_lista_esterna()
    contenuto_m3u = scarica_url(
        url_esterna,
        is_json=False,
        is_gzipped=False,
        maschera_query_log=True,
    )
    if not contenuto_m3u or "#EXTINF:" not in contenuto_m3u:
        logger.warning("Lista esterna: contenuto non valido o vuoto.")
        return None

    contenuto_normalizzato = contenuto_m3u.replace("\r\n", "\n").replace("\r", "\n")
    if not contenuto_normalizzato.lstrip().startswith("#EXTM3U"):
        contenuto_normalizzato = "#EXTM3U\n" + contenuto_normalizzato.lstrip()

    scrivi_file_m3u(FILE_LISTA_ESTERNA_CM, contenuto_normalizzato)
    conteggio_canali = sum(
        1 for riga in contenuto_normalizzato.splitlines() if riga.strip().startswith("#EXTINF:")
    )
    logger.info(f"Lista esterna: salvati {conteggio_canali} canali in {FILE_LISTA_ESTERNA_CM}.")
    return FILE_LISTA_ESTERNA_CM


def ottieni_token_anonimo_plex(regione: str = REGIONE_TARGET) -> str | None:
    headers = {
        "Accept": "application/json",
        "User-Agent": USER_AGENT,
        "X-Plex-Product": "Plex Web",
        "X-Plex-Version": "4.150
