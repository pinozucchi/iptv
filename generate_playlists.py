import gzip
import json
import logging
import os
import random
import time
from io import BytesIO
from urllib.parse import urlsplit, urlunsplit
import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# --- Configurazione ---
CARTELLA_OUTPUT = "playlists"
FILE_UNICO_PINOZ = "pinoz.m3u"
ENV_URL_LISTA_ESTERNA_CM = "URL_LISTA_ESTERNA_CM"
URL_LISTA_ESTERNA_CM_FALLBACK = None

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)
TIMEOUT_RICHIESTA = 30
REGIONE_TARGET = "it"

URL_EPG_IT = ",".join([
    "https://raw.githubusercontent.com/pinozucchi/iptv/refs/heads/main/epgs/pinoz.xml.gz"
])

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
    """Nasconde la query string nei log per non esporre eventuali token."""
    try:
        parti = urlsplit(url)
        if parti.query:
            return urlunsplit((parti.scheme, parti.netloc, parti.path, "***", ""))
        return url
    except Exception:
        return "<url>"


def risolvi_url_lista_esterna():
    """Restituisce l'URL della lista esterna da variabile d'ambiente o fallback."""
    valore_env = os.getenv(ENV_URL_LISTA_ESTERNA_CM)
    if valore_env is not None:
        candidato = valore_env.strip().strip('"').strip("'")
        if candidato.startswith(("http://", "https://")):
            logger.info(f"Lista esterna: URL caricato da '{ENV_URL_LISTA_ESTERNA_CM}'.")
            return candidato
        logger.warning(f"Lista esterna: valore non valido in '{ENV_URL_LISTA_ESTERNA_CM}'.")

    if isinstance(URL_LISTA_ESTERNA_CM_FALLBACK, str):
        fallback = URL_LISTA_ESTERNA_CM_FALLBACK.strip().strip('"').strip("'")
        if fallback.startswith(("http://", "https://")):
            return fallback

    logger.warning("Lista esterna: nessun URL valido disponibile.")
    return None


def assicura_cartella_output():
    os.makedirs(CARTELLA_OUTPUT, exist_ok=True)


def fotografa_file(prefissi):
    if not os.path.exists(CARTELLA_OUTPUT):
        return set()
    return {
        nome
        for nome in os.listdir(CARTELLA_OUTPUT)
        if any(nome.startswith(p) for p in prefissi)
    }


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
    tentativi=3,
    maschera_query_log=False,
):
    headers = headers or {"User-Agent": USER_AGENT}
    url_log = maschera_url_log(url) if maschera_query_log else url
    for i in range(tentativi):
        try:
            risposta = requests.get(url, headers=headers, timeout=TIMEOUT_RICHIESTA)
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
                        testo = f.read().decode("utf-8")
                except (OSError, gzip.BadGzipFile):
                    testo = contenuto.decode("utf-8", errors="replace")
            else:
                testo = contenuto.decode("utf-8", errors="replace")
            return json.loads(testo) if is_json else testo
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


def estrai_voci_da_testo_m3u(contenuto_m3u):
    if not contenuto_m3u:
        return []

    voci = []
    blocco_corrente = []
    in_voce = False

    for riga in contenuto_m3u.splitlines():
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
    logger.info("Avvio download playlist M3U esterna...")
    url_esterna = risolvi_url_lista_esterna()
    if not url_esterna:
        return None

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

    conteggio = sum(
        1 for riga in contenuto_normalizzato.splitlines() if riga.strip().startswith("#EXTINF:")
    )
    logger.info(f"Lista esterna: recuperati {conteggio} canali in memoria.")
    return contenuto_normalizzato


def genera_m3u_pluto_it():
    logger.info("Avvio generazione playlist Pluto TV Italia...")
    dati = scarica_url(
        "https://github.com/matthuisman/i.mjh.nz/raw/refs/heads/master/PlutoTV/.channels.json.gz",
        is_json=True,
        is_gzipped=True,
    )
    if not dati or "regions" not in dati:
        logger.warning("Pluto TV: dati non disponibili.")
        return None

    dati_regione = dati["regions"].get(REGIONE_TARGET, {}).get("channels", {})
    if not dati_regione:
        logger.warning(f"Pluto TV: nessun canale trovato per '{REGIONE_TARGET}'.")
        return None

    righe = [
        f'#EXTM3U url-tvg="https://github.com/matthuisman/i.mjh.nz/raw/master/PlutoTV/{REGIONE_TARGET}.xml.gz"\n'
    ]
    canali_ordinati = sorted(dati_regione.items(), key=lambda x: x[1].get("name", "").lower())

    for c_id, ch in canali_ordinati:
        nome = ch.get("name", "Sconosciuto")
        righe.extend([
            formatta_extinf(
                c_id, c_id, ch.get("chno"), nome, ch.get("logo", ""),
                traduci_gruppo(ch.get("group", "Altro")), nome,
            ),
            f"https://jmp2.uk/plu-{c_id}.m3u8\n",
        ])

    logger.info(f"Pluto TV Italia: preparati {len(canali_ordinati)} canali.")
    return "".join(righe)


def genera_m3u_samsungtvplus_it():
    logger.info("Avvio generazione playlist Samsung TV Plus Italia...")
    dati = scarica_url(
        "https://github.com/matthuisman/i.mjh.nz/raw/refs/heads/master/SamsungTVPlus/.channels.json.gz",
        is_json=True,
        is_gzipped=True,
    )
    if not dati or "regions" not in dati:
        logger.warning("Samsung TV Plus: dati non disponibili.")
        return None

    template_slug = dati.get("slug", "{id}.m3u8")
    dati_regione = dati["regions"].get(REGIONE_TARGET, {}).get("channels", {})
    if not dati_regione:
        logger.warning(f"Samsung TV Plus: nessun canale trovato per '{REGIONE_TARGET}'.")
        return None

    righe = [
        f'#EXTM3U url-tvg="https://github.com/matthuisman/i.mjh.nz/raw/master/SamsungTVPlus/{REGIONE_TARGET}.xml.gz"\n'
    ]
    canali_ordinati = sorted(dati_regione.items(), key=lambda x: x[1].get("name", "").lower())

    for c_id, ch in canali_ordinati:
        nome = ch.get("name", "Sconosciuto")
        righe.extend([
            formatta_extinf(
                c_id, c_id, ch.get("chno"), nome, ch.get("logo", ""),
                traduci_gruppo(ch.get("group", "Altro")), nome,
            ),
            f"https://jmp2.uk/{template_slug.replace('{id}', c_id)}\n",
        ])

    logger.info(f"Samsung TV Plus Italia: preparati {len(canali_ordinati)} canali.")
    return "".join(righe)


def genera_m3u_pinoz(contenuti_sorgente):
    """Unisce i canali nell'ordine di contenuti_sorgente in pinoz.m3u."""
    logger.info(f"Avvio generazione file unificato {FILE_UNICO_PINOZ}...")
    voci_uniche = []
    url_visti = set()

    for contenuto_m3u in contenuti_sorgente:
        for extinf, url in estrai_voci_da_testo_m3u(contenuto_m3u):
            url_chiave = url.strip()
            if url_chiave in url_visti:
                continue
            url_visti.add(url_chiave)
            voci_uniche.append((extinf, url))

    if not voci_uniche:
        logger.warning("Nessun canale disponibile per creare pinoz.m3u.")
        return None

    righe = [f'#EXTM3U url-tvg="{URL_EPG_IT}" url-tvg-url="{URL_EPG_IT}"\n']
    for extinf, url in voci_uniche:
        righe.extend([extinf, url])

    scrivi_file_m3u(FILE_UNICO_PINOZ, "".join(righe))
    logger.info(f"Generato {FILE_UNICO_PINOZ} con {len(voci_uniche)} canali totali.")
    return FILE_UNICO_PINOZ


# --- Esecuzione Principale ---

def main():
    assicura_cartella_output()
    prefissi = ("esterna_", "plutotv_", "plex_", "samsungtvplus_", "pinoz")
    file_precedenti = fotografa_file(prefissi)
    file_generati = set()
    contenuti_sorgente = []

    try:
        contenuto_esterno = genera_m3u_esterna_cm()
        if contenuto_esterno:
            contenuti_sorgente.append(contenuto_esterno)
    except Exception as e:
        logger.error(f"Errore durante il download della lista esterna: {e}")

    generatori = [
        genera_m3u_pluto_it,
        genera_m3u_samsungtvplus_it,
    ]

    for funzione_generatore in generatori:
        try:
            contenuto_creato = funzione_generatore()
            if contenuto_creato:
                contenuti_sorgente.append(contenuto_creato)
        except Exception as e:
            logger.error(f"Errore durante l'esecuzione di {funzione_generatore.__name__}: {e}")

    try:
        file_pinoz = genera_m3u_pinoz(contenuti_sorgente)
        if file_pinoz:
            file_generati.add(file_pinoz)
    except Exception as e:
        logger.error(f"Errore durante la generazione di {FILE_UNICO_PINOZ}: {e}")

    file_obsoleti = file_precedenti - file_generati
    if file_obsoleti:
        logger.info(f"Pulizia di {len(file_obsoleti)} file obsoleti...")
        rimuovi_file(file_obsoleti)

    logger.info("Generazione pinoz.m3u completata.")


if __name__ == "__main__":
    main()
