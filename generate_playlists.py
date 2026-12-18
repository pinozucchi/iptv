import gzip
import json
import logging
import os
import random
import time
from io import BytesIO
import requests

# --- Configurazione ---
CARTELLA_OUTPUT = "playlists"
FILE_UNICO_PINOZ = "pinoz.m3u"
FILE_LISTA_START_GITHUB = "start_github.m3u"

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"
)
TIMEOUT_RICHIESTA = 30
REGIONE_TARGET = "it"

URL_EPG_IT = (
    "https://raw.githubusercontent.com/pinozucchi/iptv/refs/heads/main/epgs/pinoz.xml.gz"
)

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

def risolvi_percorso_start_github():
    """Individua start_github.m3u nella directory corrente, accanto allo script o in CARTELLA_OUTPUT."""
    base_script = os.path.dirname(os.path.abspath(__file__))
    candidati = [
        FILE_LISTA_START_GITHUB,
        os.path.join(base_script, FILE_LISTA_START_GITHUB),
        os.path.join(CARTELLA_OUTPUT, FILE_LISTA_START_GITHUB),
        os.path.join(base_script, CARTELLA_OUTPUT, FILE_LISTA_START_GITHUB),
    ]
    for percorso in candidati:
        if os.path.isfile(percorso):
            return percorso
    return candidati[0]


def scarica_url(session, url, is_json=True, is_gzipped=False, tentativi=3):
    for i in range(tentativi):
        try:
            risposta = session.get(url, timeout=TIMEOUT_RICHIESTA)
            if risposta.status_code == 429:
                attesa = (i + 1) * 10 + random.uniform(0, 5)
                logger.warning(f"Troppe richieste (429) su {url}. Attesa di {attesa:.1f}s...")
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
            logger.warning(f"Download fallito da {url} (tentativo {i + 1}/{tentativi}): {e}")
            if i < tentativi - 1:
                time.sleep(5)
    return None


def scrivi_file_m3u(nome_file, contenuto):
    os.makedirs(CARTELLA_OUTPUT, exist_ok=True)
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

def genera_m3u_start_github():
    logger.info(f"Avvio caricamento playlist locale {FILE_LISTA_START_GITHUB}...")
    percorso_file = risolvi_percorso_start_github()
    if not os.path.isfile(percorso_file):
        logger.warning(f"File locale non trovato: {percorso_file}")
        return None

    with open(percorso_file, "r", encoding="utf-8", errors="replace") as f:
        contenuto_m3u = f.read()

    if not contenuto_m3u or "#EXTINF:" not in contenuto_m3u:
        logger.warning(f"File {percorso_file}: contenuto non valido o vuoto.")
        return None

    contenuto_normalizzato = contenuto_m3u.replace("\r\n", "\n").replace("\r", "\n")
    if not contenuto_normalizzato.lstrip().startswith("#EXTM3U"):
        contenuto_normalizzato = "#EXTM3U\n" + contenuto_normalizzato.lstrip()

    conteggio = sum(
        1 for riga in contenuto_normalizzato.splitlines() if riga.strip().startswith("#EXTINF:")
    )
    logger.info(f"File {percorso_file}: recuperati {conteggio} canali in memoria.")
    return contenuto_normalizzato


def genera_m3u_provider_it(session, nome_servizio, url_json, prefisso_url, slug_template=None):
    logger.info(f"Avvio generazione playlist {nome_servizio} Italia...")
    dati = scarica_url(session, url_json, is_json=True, is_gzipped=True)
    if not dati or "regions" not in dati:
        logger.warning(f"{nome_servizio}: dati non disponibili.")
        return None

    dati_regione = dati["regions"].get(REGIONE_TARGET, {}).get("channels", {})
    if not dati_regione:
        logger.warning(f"{nome_servizio}: nessun canale trovato per '{REGIONE_TARGET}'.")
        return None

    slug = dati.get("slug", "{id}.m3u8") if slug_template is None else slug_template
    righe = [
        f'#EXTM3U url-tvg="https://github.com/matthuisman/i.mjh.nz/raw/master/{nome_servizio}/{REGIONE_TARGET}.xml.gz"\n'
    ]
    canali_ordinati = sorted(dati_regione.items(), key=lambda x: x[1].get("name", "").lower())

    for c_id, ch in canali_ordinati:
        nome = ch.get("name", "Sconosciuto")
        righe.extend([
            formatta_extinf(
                c_id, c_id, ch.get("chno"), nome, ch.get("logo", ""),
                traduci_gruppo(ch.get("group", "Altro")), nome,
            ),
            f"{prefisso_url}{slug.replace('{id}', c_id)}\n",
        ])

    logger.info(f"{nome_servizio} Italia: preparati {len(canali_ordinati)} canali.")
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
    contenuti_sorgente = []

    try:
        contenuto_start = genera_m3u_start_github()
        if contenuto_start:
            contenuti_sorgente.append(contenuto_start)
    except Exception as e:
        logger.error(f"Errore durante il caricamento di {FILE_LISTA_START_GITHUB}: {e}")

    with requests.Session() as session:
        session.headers.update({"User-Agent": USER_AGENT})

        provider_it = [
            (
                "PlutoTV",
                "https://github.com/matthuisman/i.mjh.nz/raw/refs/heads/master/PlutoTV/.channels.json.gz",
                "https://jmp2.uk/plu-",
                "{id}.m3u8",
            ),
            (
                "SamsungTVPlus",
                "https://github.com/matthuisman/i.mjh.nz/raw/refs/heads/master/SamsungTVPlus/.channels.json.gz",
                "https://jmp2.uk/",
                None,
            ),
        ]

        for nome_servizio, url_json, prefisso_url, slug_template in provider_it:
            try:
                contenuto_creato = genera_m3u_provider_it(
                    session, nome_servizio, url_json, prefisso_url, slug_template
                )
                if contenuto_creato:
                    contenuti_sorgente.append(contenuto_creato)
            except Exception as e:
                logger.error(f"Errore durante la generazione di {nome_servizio}: {e}")

    try:
        genera_m3u_pinoz(contenuti_sorgente)
    except Exception as e:
        logger.error(f"Errore durante la generazione di {FILE_UNICO_PINOZ}: {e}")

    logger.info("Generazione pinoz.m3u completata.")


if __name__ == "__main__":
    main()
