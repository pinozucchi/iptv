import os
import gzip
import re
import xml.etree.ElementTree as ET
import requests

try:
    from lxml import etree as lxml_etree
    HAS_LXML = True
except ImportError:
    HAS_LXML = False

# Settings
NAME = "pinoz"

# Paths
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
M3U_FILE = os.path.join(BASE_DIR, "playlists", "pinoz.m3u")
OUTPUT_DIR = os.path.join(BASE_DIR, "epgs")
os.makedirs(OUTPUT_DIR, exist_ok=True)

# We only define the .gz path to stay under GitHub's 100MB limit
OUTPUT_FILE_GZ = os.path.join(OUTPUT_DIR, f"{NAME}.xml.gz")

URLS = [
    'https://epgshare01.online/epgshare01/epg_ripper_IT1.xml.gz',
    'https://epg-guide.com/wltv.gz',
    'https://iptv-epg.org/files/epg-tjnjhcusad.xml.gz',
    'https://raw.githubusercontent.com/matthuisman/i.mjh.nz/refs/heads/master/PlutoTV/it.xml.gz',
    'https://raw.githubusercontent.com/matthuisman/i.mjh.nz/refs/heads/master/SamsungTVPlus/it.xml.gz'
]

def get_tvg_ids_from_m3u(file_path):
    """Legge la playlist M3U locale ed estrae l'insieme dei tvg-id validi."""
    tvg_ids = set()
    print(f"Reading local M3U filter from: {file_path}")
    if not os.path.isfile(file_path):
        print(f"  ! Local M3U file not found: {file_path}")
        return None

    try:
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()

        # Estrae tvg-id="valore" ignorando eventuali spazi o valori vuoti
        pattern = re.compile(r'tvg-id="([^"]+)"')
        for val in pattern.findall(content):
            cleaned = val.strip()
            if cleaned:
                tvg_ids.add(cleaned)

        print(f"Mapped {len(tvg_ids)} unique tvg-id values from playlist.")
        return tvg_ids
    except Exception as e:
        print(f"  ! Error reading M3U file: {e}")
        return None

def sanitize_xml_bytes(content):
    """Strip bytes that are illegal in XML 1.0 but keep valid whitespace."""
    return re.sub(rb'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', b'', content)

def parse_xml(content):
    """Try strict stdlib parse first, fall back to lxml recovery, then sanitize + retry."""
    try:
        return ET.fromstring(content)
    except ET.ParseError:
        pass

    if HAS_LXML:
        try:
            root_lxml = lxml_etree.fromstring(content, parser=lxml_etree.XMLParser(recover=True))
            return ET.fromstring(lxml_etree.tostring(root_lxml))
        except Exception:
            pass

    try:
        return ET.fromstring(sanitize_xml_bytes(content))
    except ET.ParseError as e:
        print(f"  ! Error: {e}")
        return None

def fetch_and_parse(url):
    try:
        print(f"Fetching EPG: {url.split('/')[-1]}")
        response = requests.get(url, timeout=60)
        if response.status_code != 200:
            print(f"  ! HTTP {response.status_code} for {url}")
            return None
        content = response.content
        if url.endswith('.gz') or content[:2] == b'\x1f\x8b':
            content = gzip.decompress(content)
        return parse_xml(content)
    except Exception as e:
        print(f"  ! Error: {e}")
        return None

def main():
    valid_ids = get_tvg_ids_from_m3u(M3U_FILE)

    if not valid_ids:
        print("Stopping process: could not load tvg-id filter from playlists/pinoz.m3u.")
        return

    master_root = ET.Element('tv', {"generator-info-name": "BuddyChewChew-Light-GZ-Only"})
    seen_channels = set()
    kept_programmes = 0

    for url in URLS:
        epg_data = fetch_and_parse(url)
        if epg_data is None:
            continue

        for channel in epg_data.findall('channel'):
            ch_id = (channel.get('id') or '').strip()
            if ch_id in valid_ids and ch_id not in seen_channels:
                seen_channels.add(ch_id)
                master_root.append(channel)

        for prog in epg_data.findall('programme'):
            ch_id = (prog.get('channel') or '').strip()
            if ch_id in valid_ids:
                title = prog.find('title')
                if title is not None and title.text in ['NHL Hockey', 'Live: NFL Football']:
                    sub = prog.find('sub-title')
                    if sub is not None and sub.text:
                        title.text = f"{title.text} {sub.text}"
                master_root.append(prog)
                kept_programmes += 1

    print(f"Matched {len(seen_channels)} channels and {kept_programmes} programmes.")
    print(f"Saving compressed EPG to {OUTPUT_FILE_GZ}...")
    tree = ET.ElementTree(master_root)
    with gzip.open(OUTPUT_FILE_GZ, 'wb') as f:
        tree.write(f, encoding='utf-8', xml_declaration=True)

    size_mb = os.path.getsize(OUTPUT_FILE_GZ) / (1024 * 1024)
    print(f"EPG (.gz only) generation complete. Output size: {size_mb:.2f} MB")

if __name__ == "__main__":
    main()
