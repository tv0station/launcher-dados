"""Leitura minima de alguns rankings do JustWatch Brasil (so os nomes, na ordem).

Uma pagina por ranking, uma vez por dia. Se o site mudar ou bloquear, devolve lista vazia
e o robo usa o TMDB no lugar (a tela nunca fica vazia).
"""
import html
import re
import urllib.error
import urllib.request

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


def fetch(url, log=print):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "pt-BR,pt;q=0.9",
                                               "Accept": "text/html,application/xhtml+xml"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            return r.read().decode("utf-8", "ignore")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        log("JustWatch: nao abriu %s (%s)" % (url, e))
        return ""


def _year_from_slug(slug):
    m = re.search(r"-((?:19|20)\d\d)$", slug)
    return int(m.group(1)) if m else None


def parse_chart(page):
    """Ranking (streaming-charts): [(nome, tipo 'm'|'s', slug, ano?)] na ordem da tabela."""
    i = page.find('class="charts__list"')
    if i < 0:
        return []
    out = []
    for row in re.findall(r'<tr class="list__row" .*?</tr>', page[i:], re.S):
        href = re.search(r'href="/br/(filme|serie)/([^"/?#]+)"', row)
        alt = re.search(r'alt="([^"]+)"', row)
        if not href or not alt:
            continue
        kind = "m" if href.group(1) == "filme" else "s"
        slug = href.group(2)
        out.append((html.unescape(alt.group(1)).strip(), kind, slug, _year_from_slug(slug)))
    return out


def parse_grid(page):
    """Lista de catalogo (filmes?... / series?...): [(nome, tipo, slug, ano?)] na ordem da pagina."""
    out, seen = [], set()
    for m in re.finditer(r'href="/br/(filme|serie)/([^"/?#]+)"', page):
        kind = "m" if m.group(1) == "filme" else "s"
        slug = m.group(2)
        if (kind, slug) in seen:
            continue
        alt = re.search(r'alt="([^"]+)"', page[m.end():m.end() + 3000])
        if not alt:
            continue
        seen.add((kind, slug))
        out.append((html.unescape(alt.group(1)).strip(), kind, slug, _year_from_slug(slug)))
    return out


def title_info(kind, slug, log=print):
    """Pagina do titulo: (nome original, ano). Usado so para os rankings curtos (em alta)."""
    page = fetch("https://www.justwatch.com/br/%s/%s" % ("filme" if kind == "m" else "serie", slug), log)
    if not page:
        return None, None
    i = page.find('title-detail-hero__details__title"')
    seg = page[i:i + 3000] if i >= 0 else ""
    y = re.search(r'class="release-year"[^>]*>\s*\((\d{4})\)', seg)
    o = re.search(r'class="original-title"[^>]*>[^:<]*:\s*([^<]+)<', seg)
    return (html.unescape(o.group(1)).strip() if o else None), (int(y.group(1)) if y else None)


def read(url, log=print):
    page = fetch(url, log)
    if not page:
        return []
    items = parse_chart(page) if "streaming-charts" in url else parse_grid(page)
    if not items:
        log("JustWatch: nenhum titulo achado em %s (o site pode ter mudado)" % url)
    return items
