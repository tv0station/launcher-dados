"""Acesso ao TMDB (themoviedb.org) com cache em disco.

O token fica na variavel de ambiente TMDB_TOKEN (no GitHub: Settings > Secrets). Nunca no codigo.
"""
import json
import os
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zlib

BASE = "https://api.themoviedb.org/3"
LANG = "pt-BR"


def fold(s):
    """Minusculas, sem acentos e sem pontuacao, para comparar nomes."""
    s = unicodedata.normalize("NFD", (s or "").lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return " ".join("".join(c if c.isalnum() else " " for c in s).split())


def _load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _save(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    os.replace(tmp, path)


class TMDB:
    def __init__(self, token, cache_dir, log=print):
        self.token = token
        self.log = log
        self.calls = 0
        self.errors = 0
        self.lock = threading.Lock()
        self.cache_dir = cache_dir
        os.makedirs(cache_dir, exist_ok=True)
        self.ids_path = os.path.join(cache_dir, "ids.json")
        self.det_path = os.path.join(cache_dir, "detalhes.json")
        self.ids = _load(self.ids_path, {})
        self.det = _load(self.det_path, {})

    def save(self):
        with self.lock:
            _save(self.ids_path, self.ids)
            _save(self.det_path, self.det)

    # ---------------- pedidos ----------------

    def get(self, path, **params):
        params = {k: v for k, v in params.items() if v is not None and v != ""}
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + self.token, "Accept": "application/json",
                                                   "User-Agent": "TVStationLauncherRobo/1.0"})
        for attempt in range(5):
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    with self.lock:
                        self.calls += 1
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    with self.lock:
                        self.calls += 1
                    return None
                if e.code in (429, 500, 502, 503, 504):
                    time.sleep(1.5 * (attempt + 1))
                    continue
                with self.lock:
                    self.errors += 1
                self.log("TMDB erro %s em %s" % (e.code, path))
                return None
            except (urllib.error.URLError, TimeoutError, OSError):
                time.sleep(1.5 * (attempt + 1))
        with self.lock:
            self.errors += 1
        self.log("TMDB sem resposta em %s" % path)
        return None

    def pages(self, path, n, **params):
        out = []
        for p in range(1, n + 1):
            d = self.get(path, page=p, **params)
            if not d:
                break
            out.extend(d.get("results") or [])
            if p >= (d.get("total_pages") or 1):
                break
        return out

    # ---------------- codigos (com cache) ----------------

    def keyword_id(self, name):
        key = "kw:" + fold(name)
        if key in self.ids:
            return self.ids[key]
        d = self.get("/search/keyword", query=name) or {}
        kid = 0
        for r in d.get("results") or []:
            if fold(r.get("name")) == fold(name):
                kid = r["id"]
                break
        with self.lock:
            self.ids[key] = kid
        return kid

    def company_ids(self, name):
        """Todos os estudios com esse nome exato (ex.: ha dois 'DC Films')."""
        key = "empresas:" + fold(name)
        if key in self.ids:
            return self.ids[key]
        d = self.get("/search/company", query=name) or {}
        ids = [r["id"] for r in d.get("results") or [] if fold(r.get("name")) == fold(name)]
        with self.lock:
            self.ids[key] = ids
        return ids

    def collection(self, cid):
        """Colecao (franquia) do TMDB: (nome, [ids dos filmes ja lancados, em ordem])."""
        key = "colecao:%d" % cid
        if key in self.ids and isinstance(self.ids[key], list) and len(self.ids[key]) == 2:
            return self.ids[key][0], self.ids[key][1]
        c = self.get("/collection/%d" % cid, language=LANG) or {}
        today = time.strftime("%Y-%m-%d")
        ps = sorted((p for p in c.get("parts") or [] if p.get("release_date") and p["release_date"] <= today),
                    key=lambda p: p["release_date"])
        out = [c.get("name") or "", [p["id"] for p in ps]]
        with self.lock:
            self.ids[key] = out
        return out[0], out[1]

    def person_id(self, name):
        key = "pessoa:" + fold(name)
        if key in self.ids:
            return self.ids[key]
        d = self.get("/search/person", query=name, language=LANG) or {}
        best = None
        for r in d.get("results") or []:
            if r.get("known_for_department") not in (None, "Acting"):
                continue
            score = (fold(r.get("name")) == fold(name), r.get("popularity") or 0)
            if best is None or score > best[0]:
                best = (score, r)
        pid = best[1]["id"] if best else 0
        with self.lock:
            self.ids[key] = pid
        return pid

    def find_title(self, name, kind, year=None, cache_key=None, names=None):
        """Procura um filme (kind='m') ou serie (kind='s'). 'names' = outros nomes aceitos (ex.: o original).
        Devolve {'id', 'certeza'} ou None."""
        key = cache_key or ("busca:%s:%s:%s" % (kind, fold(name), year or ""))
        if key in self.ids:
            return self.ids[key] or None
        path = "/search/movie" if kind == "m" else "/search/tv"
        yparam = "primary_release_year" if kind == "m" else "first_air_date_year"
        accept = {fold(n) for n in [name] + list(names or []) if n}
        res = []
        if year:
            res = (self.get(path, query=name, language=LANG, **{yparam: year}) or {}).get("results") or []
        if not res:
            res = (self.get(path, query=name, language=LANG) or {}).get("results") or []
        best = None
        for r in res[:10]:
            t = r.get("title") or r.get("name") or ""
            o = r.get("original_title") or r.get("original_name") or ""
            date = r.get("release_date") or r.get("first_air_date") or ""
            exact = fold(t) in accept or fold(o) in accept
            ymatch = bool(year) and date[:4] == str(year)
            score = (exact, ymatch, min(r.get("vote_count") or 0, 5000), r.get("popularity") or 0)
            if best is None or score > best[0]:
                best = (score, r)
        out = None
        if best:
            out = {"id": best[1]["id"], "certeza": "alta" if best[0][0] else "baixa"}
        with self.lock:
            self.ids[key] = out or 0
        return out

    # ---------------- detalhes (com cache) ----------------

    def details(self, tid, max_age_days=7):
        """tid = 'm123' (filme) ou 's456' (serie). Devolve um dicionario compacto."""
        now = time.time()
        with self.lock:
            c = self.det.get(tid)
        # espalha a renovacao: cada titulo vence num dia diferente
        jitter = (zlib.crc32(tid.encode()) % 1000) / 1000.0 * 86400
        if c and now - c.get("t", 0) < max_age_days * 86400 - jitter:
            return c.get("d")
        kind, num = tid[0], tid[1:]
        path = ("/movie/" if kind == "m" else "/tv/") + num
        extra = "videos,watch/providers,translations" + (",release_dates" if kind == "m" else "")
        d = self.get(path, language=LANG, append_to_response=extra, include_video_language="pt,en,null")
        if d is None:
            if c:
                return c.get("d")
            return None
        compact = compact_details(d, kind)
        with self.lock:
            self.det[tid] = {"t": now, "d": compact}
        return compact


def _trailer(d):
    vids = (d.get("videos") or {}).get("results") or []
    best = None
    for v in vids:
        if v.get("site") != "YouTube" or not v.get("key"):
            continue
        score = (v.get("type") == "Trailer", v.get("iso_639_1") == "pt", v.get("iso_639_1") == "en", v.get("official", False))
        if v.get("type") not in ("Trailer", "Teaser"):
            continue
        if best is None or score > best[0]:
            best = (score, v["key"])
    return best[1] if best else ""


def _overview(d):
    ov = (d.get("overview") or "").strip()
    if ov:
        return ov
    for t in (d.get("translations") or {}).get("translations") or []:
        if t.get("iso_639_1") == "pt":
            o = ((t.get("data") or {}).get("overview") or "").strip()
            if o:
                return o
    return ""


def compact_details(d, kind):
    prov = ((d.get("watch/providers") or {}).get("results") or {}).get("BR") or {}
    br = any(prov.get(k) for k in ("flatrate", "free", "ads"))
    out = {
        "nome": (d.get("title") or d.get("name") or "").strip(),
        "orig": (d.get("original_title") or d.get("original_name") or "").strip(),
        "data": d.get("release_date") or d.get("first_air_date") or "",
        "nota": round(float(d.get("vote_average") or 0), 1),
        "votos": int(d.get("vote_count") or 0),
        "pop": round(float(d.get("popularity") or 0), 1),
        "generos": [g["id"] for g in d.get("genres") or []],
        "lingua": d.get("original_language") or "",
        "paises": d.get("origin_country") or [c.get("iso_3166_1") for c in d.get("production_countries") or []],
        "sinopse": _overview(d),
        "capa": d.get("poster_path") or "",
        "fundo": d.get("backdrop_path") or "",
        "trailer": _trailer(d),
        "br": br,
    }
    if kind == "m":
        out["duracao"] = int(d.get("runtime") or 0)
        cine = ""
        for r in (d.get("release_dates") or {}).get("results") or []:
            if r.get("iso_3166_1") != "BR":
                continue
            for x in r.get("release_dates") or []:
                if x.get("type") in (2, 3) and x.get("release_date"):
                    dt = x["release_date"][:10]
                    if not cine or dt < cine:
                        cine = dt
        out["cinema_br"] = cine
        col = d.get("belongs_to_collection") or {}
        if col.get("id"):
            out["colecao"] = [col["id"], col.get("name") or ""]
    else:
        out["temporadas"] = int(d.get("number_of_seasons") or 0)
        out["status"] = d.get("status") or ""
        out["episodios"] = int(d.get("number_of_episodes") or 0)
    return out
