#!/usr/bin/env python3
"""Robo do arquivo do dia do Launcher (estilo Moderno): filmes, series, temas, rankings, atores e cinema.

Uso:  TMDB_TOKEN=... python3 robo.py --saida site
Gera site/conteudo.json (o arquivo que as TVs baixam) e site/relatorio.txt (resumo para o vendedor).
O formato e o que o app le em Catalog.java (versao 1). Os jogos vem de outro arquivo (o Coletor).
"""
import argparse
import datetime
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import justwatch
from tmdb import TMDB, fold

HERE = os.path.dirname(os.path.abspath(__file__))
IMG = "https://image.tmdb.org/t/p/"
LANG = "pt-BR"

# Genero da busca do app (10 generos) a partir dos generos do TMDB, na ordem em que o TMDB lista.
G_FILME = {28: "Ação", 12: "Aventura", 35: "Comédia", 80: "Suspense", 99: "Documentário", 18: "Drama", 10751: "Comédia",
           14: "Fantasia", 36: "Drama", 27: "Terror", 10402: "Drama", 9648: "Suspense", 10749: "Romance",
           878: "Ficção científica", 53: "Suspense", 10752: "Ação", 37: "Ação"}
G_SERIE = {10759: "Ação", 35: "Comédia", 80: "Suspense", 99: "Documentário", 18: "Drama", 10751: "Comédia", 10762: "Comédia",
           9648: "Suspense", 10765: "Ficção científica", 10768: "Drama", 37: "Ação"}
# Subgeneros da busca do app (os mesmos de ModernPages.SUBGENRES)
SUBGENEROS = {
    "Ação": ["Artes marciais", "Policial", "Militar", "Espionagem"],
    "Comédia": ["Romântica", "Pastelão", "Família", "Paródia"],
    "Drama": ["Biografia", "Histórico", "Tribunal", "Esporte"],
    "Suspense": ["Policial", "Psicológico", "Mistério", "Espionagem", "Tribunal", "Sequestro"],
    "Terror": ["Sobrenatural", "Slasher", "Zumbis", "Monstros"],
    "Romance": ["Comédia romântica", "Drama romântico", "Época"],
    "Aventura": ["Fantasia", "Exploração", "Sobrevivência"],
    "Documentário": ["Natureza", "Crime real", "Música", "Esporte"],
    "Ficção científica": ["Espaço", "Viagem no tempo", "IA e robôs", "Distopia"],
    "Fantasia": ["Mágica", "Medieval", "Contos de fadas"],
}
SUB_POR_GENERO = [(80, "Policial"), (9648, "Mistério"), (36, "Histórico"), (10752, "Militar"), (10751, "Família"),
                  (10749, "Romântica"), (10749, "Drama romântico"), (12, "Exploração"), (14, "Fantasia")]
SUB_POR_TEMA = {
    "Espiões": ["Espionagem"], "Lutas": ["Artes marciais"], "Crime e policial": ["Policial"], "Guerra": ["Militar"],
    "Baseados em fatos reais": ["Biografia", "Crime real"], "Advogados, tribunal e julgamentos": ["Tribunal"],
    "Esportes": ["Esporte"], "Épicos e Idade Média": ["Histórico", "Medieval", "Época"],
    "Comédia romântica": ["Romântica", "Comédia romântica"], "Família": ["Família"], "Terror paranormal": ["Sobrenatural"],
    "Vampiros, lobisomens, bruxas e zumbis": ["Zumbis"], "Monstros e predadores": ["Monstros"], "Mistério": ["Mistério"],
    "Suspense psicológico": ["Psicológico"], "Universo, espaço e viagem no tempo": ["Espaço", "Viagem no tempo"],
    "Máquinas, IA e alienígenas": ["IA e robôs"], "Sobrevivência": ["Sobrevivência"], "Música e cantores": ["Música"],
    "Serial killers": ["Policial", "Slasher"], "Assaltos e golpes": ["Policial"], "Animais": ["Natureza"],
}
CORES = {"Ação": "#5A2A2A", "Aventura": "#5A452A", "Comédia": "#4A4A2A", "Drama": "#3B2F5C", "Suspense": "#2A3D5A",
         "Terror": "#4A2F2F", "Romance": "#4E2F4A", "Documentário": "#2F4A3A", "Ficção científica": "#1F4E5A", "Fantasia": "#33335A"}
SEM_GENEROS_FILME = "99,10770"            # documentario, filme de TV
SEM_GENEROS_SERIE = "99,10763,10764,10766,10767"  # documentario, noticias, reality, novela, entrevistas


def load(name):
    with open(os.path.join(HERE, "config", name), encoding="utf-8") as f:
        return json.load(f)


def year_of(date):
    try:
        return int((date or "")[:4])
    except ValueError:
        return 0


class Robo:
    def __init__(self, token, out_dir, log):
        self.log = log
        self.out_dir = out_dir
        self.rules = load("regras.json")
        self.temas = load("temas.json")
        self.fontes = load("fontes.json")
        self.adm_cfg = load("adm.json")
        self.atores_cfg = load("atores.json")
        self.tm = TMDB(token, os.path.join(HERE, "cache"), log)
        self.today = datetime.date.today()
        self.quick = {}   # tid -> resultado de lista (para pre-filtrar sem buscar detalhes)
        self.det = {}     # tid -> detalhes compactos
        self.report = []  # linhas do relatorio
        self.theme_of = {}  # tid -> [temas] (para o subgenero)

    # ---------------- ajudas ----------------

    def tid(self, r, kind):
        return kind + str(r["id"])

    def remember(self, r, kind):
        t = self.tid(r, kind)
        if t not in self.quick:
            self.quick[t] = {"data": r.get("release_date") or r.get("first_air_date") or "",
                             "votos": r.get("vote_count") or 0, "generos": r.get("genre_ids") or [],
                             "lingua": r.get("original_language") or ""}
        return t

    def old_ok(self, date, votes, generos, exempt=False):
        """Regra de 1980: antigo so entra se for muito votado. Animacao fica livre."""
        if exempt or 16 in (generos or []):
            return True
        y = year_of(date)
        return not (0 < y < self.rules["ano_corte"] and votes < self.rules["votos_para_antigo"])

    def discover(self, kind, generos="", palavras=None, sem_palavras=None, pais="", votos=0,
                 sort="vote_average.desc", paginas=3, br=True, extra=None, empresas=None, sem_empresas=None):
        params = {"language": LANG, "sort_by": sort, "include_adult": "false"}
        if empresas:
            ids = [i for n in empresas for i in self.tm.company_ids(n)]
            if not ids:
                self.report.append("Estudio nao achado no TMDB: " + ", ".join(empresas))
                return []
            params["with_companies"] = "|".join(str(i) for i in ids)
        if sem_empresas:
            ids = [i for n in sem_empresas for i in self.tm.company_ids(n)]
            if ids:
                params["without_companies"] = ",".join(str(i) for i in ids)
        if votos:
            params["vote_count.gte"] = votos
        if generos:
            params["with_genres"] = generos
        if palavras:
            ids = [self.tm.keyword_id(k) for k in palavras]
            miss = [k for k, i in zip(palavras, ids) if not i]
            if miss:
                self.report.append("Palavra-chave nao achada no TMDB: " + ", ".join(miss))
            ids = [i for i in ids if i]
            if not ids:
                return []
            params["with_keywords"] = "|".join(str(i) for i in ids)
        if sem_palavras:
            ids = [i for i in (self.tm.keyword_id(k) for k in sem_palavras) if i]
            if ids:
                params["without_keywords"] = ",".join(str(i) for i in ids)
        if pais:
            params["with_origin_country"] = pais
        if br:
            params["watch_region"] = "BR"
            params["with_watch_monetization_types"] = self.rules["streamings_br"]
        params["without_genres"] = SEM_GENEROS_FILME if kind == "m" else SEM_GENEROS_SERIE
        if extra:
            params.update(extra)
        path = "/discover/movie" if kind == "m" else "/discover/tv"
        return self.tm.pages(path, paginas, **params)

    def pick(self, results, kind, n, exempt=False):
        out = []
        for r in results:
            t = self.remember(r, kind)
            q = self.quick[t]
            if not self.old_ok(q["data"], q["votos"], q["generos"], exempt):
                continue
            if t not in out:
                out.append(t)
            if len(out) >= n:
                break
        return out

    # ---------------- coletas ----------------

    def match_jw(self, items, limit, detail_page=False):
        """Liga os nomes do JustWatch aos titulos do TMDB (com cache por endereco)."""
        out = []

        def one(it):
            name, kind, slug, year = it
            key = "jw:%s:%s" % (kind, slug)
            if key in self.tm.ids:
                r = self.tm.ids[key] or None
            else:
                orig = None
                if detail_page:
                    orig, y2 = justwatch.title_info(kind, slug, self.log)
                    year = y2 or year
                r = None
                if orig:
                    r = self.tm.find_title(orig, kind, year, cache_key=key + ":o", names=[name])
                if not r or r.get("certeza") != "alta":
                    r2 = self.tm.find_title(name, kind, year, cache_key=key + ":p", names=[orig] if orig else None)
                    if r2 and (not r or r2.get("certeza") == "alta"):
                        r = r2
                with self.tm.lock:
                    self.tm.ids[key] = r or 0
            return (kind + str(r["id"])) if r else None

        with ThreadPoolExecutor(4 if detail_page else 6) as ex:
            for t in ex.map(one, items[:limit]):
                if t and t not in out:
                    out.append(t)
        return out

    def collect_rankings(self):
        jw = {}
        for key, url in self.fontes["justwatch"].items():
            items = justwatch.read(url, self.log)
            jw[key] = items
            self.report.append("JustWatch %s: %d titulos lidos" % (key, len(items)))
        self.jw_ok = {k: bool(v) for k, v in jw.items()}
        self.jw_alta_f = self.match_jw([i for i in jw["filmes_em_alta"] if i[1] == "m"], 20, detail_page=True)
        self.jw_alta_s = self.match_jw([i for i in jw["series_em_alta"] if i[1] == "s"], 20, detail_page=True)
        self.jw_best_f = self.match_jw([i for i in jw["melhores_filmes"] if i[1] == "m"], 80)
        self.jw_best_s = self.match_jw([i for i in jw["melhores_series"] if i[1] == "s"], 60)
        self.trend_f = [self.remember(r, "m") for r in self.tm.pages("/trending/movie/week", 2, language=LANG)]
        self.trend_s = [self.remember(r, "s") for r in self.tm.pages("/trending/tv/week", 2, language=LANG)]
        self.anim = self.pick(self.discover("s", generos="16", votos=50, sort="popularity.desc", paginas=2), "s", 40, exempt=True)
        old = self.discover("s", generos="16", votos=30, sort="vote_count.desc", paginas=3, br=False,
                            extra={"first_air_date.lte": "1999-12-31"})
        self.old_cartoons = self.pick(old, "s", 60, exempt=True)
        self.best_f_tmdb = self.pick(self.discover("m", votos=5000, paginas=3), "m", 60)
        self.best_s_tmdb = self.pick(self.discover("s", votos=2500, paginas=3), "s", 60)
        for t in self.jw_alta_f + self.jw_alta_s + self.jw_best_f + self.jw_best_s:
            self.quick.setdefault(t, {"data": "", "votos": 0, "generos": [], "lingua": ""})

    def collect_themes(self, limit=None):
        pad = self.temas["padrao"]
        self.theme_lists = []
        count = 0
        for g in self.temas["grupos"]:
            gl = []
            for th in g["temas"]:
                count += 1
                if limit and count > limit:
                    break
                nf = th.get("filmes", pad["filmes"])
                ns = th.get("series", pad["series"])
                vf = th.get("votos_filme", pad["votos_filme"])
                vs = th.get("votos_serie", pad["votos_serie"])
                pal = th.get("palavras")
                films, series = [], []
                emp, semp = th.get("empresas"), th.get("sem_empresas")
                if th.get("f_generos") or th.get("f_palavras") or pal or th.get("pais") or emp:
                    res = self.discover("m", generos=th.get("f_generos", ""), palavras=th.get("f_palavras") or pal,
                                        sem_palavras=th.get("sem_palavras"), pais=th.get("pais", ""), votos=vf,
                                        paginas=4 if nf > 20 else 3, empresas=emp, sem_empresas=semp)
                    films = self.pick(res, "m", nf + 20)
                if ns > 0 and (th.get("s_generos") or th.get("s_palavras") or pal or th.get("pais") or emp):
                    res = self.discover("s", generos=th.get("s_generos", ""), palavras=th.get("s_palavras") or pal,
                                        sem_palavras=th.get("sem_palavras"), pais=th.get("pais", ""), votos=vs,
                                        paginas=3 if ns > 10 else 2, empresas=emp, sem_empresas=semp)
                    series = self.pick(res, "s", ns + 15)
                for t in films + series:
                    self.theme_of.setdefault(t, []).append(th["nome"])
                gl.append({"nome": th["nome"], "filmes": films, "series": series, "nf": nf, "ns": ns})
            self.theme_lists.append({"grupo": g["grupo"], "cor": g["cor"], "temas": gl})

    def collect_adm(self):
        import difflib
        import re as _re
        trocas = self.adm_cfg.get("trocas", {})
        jobs = []
        for n in self.adm_cfg["filmes"]:
            for x in trocas.get(n, [n]):
                jobs.append((x, "m", n))
        jobs += [(n, "s", n) for n in self.adm_cfg["series"]]

        def clean(name):
            name = _re.sub(r"\b((?:[A-Za-z]\.){2,}[A-Za-z]?)", lambda m: m.group(1).replace(".", ""), name)  # O.U.I.J.A -> OUIJA
            return name

        def variants(name):
            y = _re.search(r"\((\d{4})\)", name)
            base = clean(_re.sub(r"\s*\(\d{4}\)", "", name).strip())
            out = [base]
            par = _re.search(r"\(([^)]+)\)", base)
            if par:
                out.append(_re.sub(r"\s*\([^)]*\)", "", base).strip())
                out.append(par.group(1).strip())
            for sep in (" - ", ": "):
                if sep in base:
                    out.append(base.split(sep)[0].strip())
            out.append(_re.sub(r"\bDr\.\s*", "Doutor ", base))
            return list(dict.fromkeys(v for v in out if v)), (int(y.group(1)) if y else None)

        def similar(a, b):
            a, b = fold(a).replace(" ", ""), fold(b).replace(" ", "")
            return a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.6

        def base_name(n):
            n = fold(n)
            for w in ("colecao", "collection", "saga", "trilogia", "franquia", "filmes"):
                n = n.replace(w, " ")
            words = [w for w in n.split() if w not in ("o", "a", "os", "as", "the")]
            return "".join(words)

        def one(job):
            name, kind, orig = job
            vs, year = variants(name)
            r = None
            for k, v in enumerate(vs):
                r = self.tm.find_title(v, kind, year, cache_key="adm:%s:%s:%d" % (kind, fold(name), k), names=vs)
                if r and (r.get("certeza") == "alta" or k == len(vs) - 1):
                    break
            if not r:
                return orig, name, kind, [], None
            t = kind + str(r["id"])
            if kind == "m" and name == orig:
                d = self.tm.details(t, self.rules["dias_cache_detalhes"]) or {}
                col = d.get("colecao")
                if r.get("certeza") != "alta" and d and not similar(vs[0], d.get("nome", "")) and not similar(vs[0], d.get("orig", "")):
                    return orig, name, kind, [], "diferente:" + d.get("nome", "")
                if col and base_name(vs[0]) and base_name(vs[0]) == base_name(col[1]):
                    cname, parts = self.tm.collection(col[0])
                    if len(parts) > 1:
                        return orig, name, kind, ["m%d" % i for i in parts], "franquia:" + cname
            return orig, name, kind, [t], r.get("certeza")

        self.adm_f, self.adm_s, low, miss, fran = [], [], [], [], []
        with ThreadPoolExecutor(6) as ex:
            for orig, name, kind, ts, cert in ex.map(one, jobs):
                if not ts:
                    miss.append(name + (" (achou outro titulo: %s)" % cert[10:] if cert and cert.startswith("diferente:") else ""))
                    continue
                for t in ts:
                    self.quick.setdefault(t, {"data": "", "votos": 0, "generos": [], "lingua": ""})
                    (self.adm_f if kind == "m" else self.adm_s).append(t)
                if cert and cert.startswith("franquia:"):
                    fran.append("%s -> %s (%d filmes)" % (name, cert[9:], len(ts)))
                elif cert != "alta" and name == orig:
                    low.append((name, ts[0]))
        self.adm_low = low
        if fran:
            self.report.append("Sugestoes do ADM que viraram franquia inteira (%d): %s" % (len(fran), "; ".join(fran)))
        if miss:
            self.report.append("Sugestoes do ADM nao achadas no TMDB (%d): %s" % (len(miss), "; ".join(miss)))

    def collect_actors(self):
        names = self.atores_cfg["atores"]

        def one(name):
            pid = self.tm.person_id(name)
            if not pid:
                return name, None
            d = self.tm.get("/person/%d/combined_credits" % pid, language=LANG) or {}
            return name, d.get("cast") or []

        self.actor_cands = []
        miss = []
        with ThreadPoolExecutor(6) as ex:
            for name, cast in ex.map(one, names):
                if cast is None:
                    miss.append(name)
                    continue
                cands = []
                for c in cast:
                    mt = c.get("media_type")
                    gen = c.get("genre_ids") or []
                    ch = (c.get("character") or "").lower()
                    if any(w in ch for w in ("self", "himself", "herself", "narrator", "voice", "(voz)", "narração")):
                        continue
                    if mt == "movie":
                        if c.get("vote_count", 0) < 300 or any(g in gen for g in (99, 10770)):
                            continue
                        kind = "m"
                    elif mt == "tv":
                        if c.get("vote_count", 0) < 100 or (c.get("episode_count") or 0) < 4 or \
                                any(g in gen for g in (99, 10763, 10764, 10766, 10767)):
                            continue
                        kind = "s"
                    else:
                        continue
                    t = self.remember(c, kind)
                    q = self.quick[t]
                    if not self.old_ok(q["data"], q["votos"], q["generos"]):
                        continue
                    if t not in [x[0] for x in cands]:
                        cands.append((t, c.get("vote_count") or 0))
                cands.sort(key=lambda x: -x[1])
                self.actor_cands.append((name, [t for t, _ in cands[:25]]))
        if miss:
            self.report.append("Atores nao achados no TMDB: " + ", ".join(miss))

    def collect_cinema(self):
        now = self.tm.pages("/movie/now_playing", 2, language=LANG, region="BR")
        self.cine_now = [self.remember(r, "m") for r in now]
        up = self.tm.pages("/movie/upcoming", 3, language=LANG, region="BR")
        self.cine_up = [self.remember(r, "m") for r in up]

    def fetch_details(self):
        wanted = set(self.quick)
        max_age = self.rules["dias_cache_detalhes"]
        todo = sorted(wanted)

        def one(t):
            return t, self.tm.details(t, max_age)

        t0 = time.time()
        with ThreadPoolExecutor(8) as ex:
            for t, d in ex.map(one, todo):
                if d:
                    self.det[t] = d
        self.log("Detalhes: %d titulos em %.0fs" % (len(self.det), time.time() - t0))

    # ---------------- montagem ----------------

    def tipo(self, t):
        d = self.det[t]
        anim = 16 in d["generos"]
        jp = d["lingua"] == "ja" or "JP" in (d["paises"] or [])
        if t[0] == "m":
            return "anime" if (anim and jp) else "filme"
        if anim:
            return "anime" if jp else "desenho"
        return "serie"

    def genero(self, t):
        d = self.det[t]
        table = G_FILME if t[0] == "m" else G_SERIE
        for g in d["generos"]:
            if g in table:
                return table[g]
        return "Drama"

    def subgenero(self, t, gen):
        valid = SUBGENEROS.get(gen, [])
        for th in self.theme_of.get(t, []):
            for s in SUB_POR_TEMA.get(th, []):
                if s in valid:
                    return s
        gs = self.det[t]["generos"]
        for g, s in SUB_POR_GENERO:
            if g in gs and s in valid:
                return s
        return ""

    def usable(self, t, exempt_old=False, need_br=False):
        d = self.det.get(t)
        if not d or not d["nome"] or not d["capa"] or not d["sinopse"]:
            return False
        if need_br and not d["br"]:
            return False
        return self.old_ok(d["data"], d["votos"], d["generos"], exempt_old)

    def take(self, cands, n, **kw):
        out = []
        for t in cands:
            if t not in out and self.usable(t, **kw):
                out.append(t)
                if len(out) >= n:
                    break
        return out

    def recent_cinema(self, t, days=120):
        c = self.det.get(t, {}).get("cinema_br") or ""
        if not c:
            return False
        try:
            dt = datetime.date.fromisoformat(c)
        except ValueError:
            return False
        return 0 <= (self.today - dt).days <= days

    def build(self):
        R = self.rules
        used = set()
        hero = set()  # titulos que tambem levam a imagem larga (destaques)

        def mark(lst, big=False):
            used.update(lst)
            if big:
                hero.update(lst)
            return lst

        def by_rating(lst):
            return sorted(lst, key=lambda t: (-self.det[t]["nota"], -self.det[t]["votos"]))

        # rankings
        alta_f = [t for t in self.jw_alta_f if self.usable(t)]
        alta_f += [t for t in self.trend_f if t not in alta_f and self.usable(t) and (self.det[t]["br"] or self.recent_cinema(t))]
        alta_f = mark(alta_f[:R["em_alta"]], True)
        alta_s = [t for t in self.jw_alta_s if self.usable(t)]
        alta_s += [t for t in self.trend_s if t not in alta_s and self.usable(t, need_br=True) and self.tipo(t) == "serie"]
        alta_s = mark(alta_s[:R["em_alta"]], True)
        anim = mark(self.take([t for t in self.anim if t in self.det and self.tipo(t) in ("anime", "desenho")],
                              R["rankings"], exempt_old=True, need_br=True), True)
        ended = [t for t in self.old_cartoons if t in self.det and self.det[t].get("status") in ("Ended", "Canceled")]
        old = mark(self.take(ended, R["rankings"], exempt_old=True))

        def best(jw_list, tmdb_list, kind):
            min_votes = 2000 if kind == "m" else 800
            bad = (99, 10402, 10770) if kind == "m" else (99, 10764, 10767, 10763, 10766)
            ok = [t for t in jw_list if t in self.det and self.det[t]["votos"] >= min_votes
                  and 0 < year_of(self.det[t]["data"]) <= self.today.year - 2
                  and not any(g in bad for g in self.det[t]["generos"]) and self.usable(t)
                  and (kind == "m" or self.tipo(t) == "serie")]
            ok += [t for t in tmdb_list if t not in ok and self.usable(t, need_br=True)
                   and 0 < year_of(self.det[t]["data"]) <= self.today.year - 2
                   and not any(g in bad for g in self.det[t]["generos"])
                   and (kind == "m" or self.tipo(t) == "serie")]
            return ok[:R["rankings"]]

        best_f = mark(best(self.jw_best_f, self.best_f_tmdb, "m"))
        best_s = mark(best(self.jw_best_s, self.best_s_tmdb, "s"))
        rankings = [
            {"nome": "Filmes em alta", "numerado": True, "itens": alta_f},
            {"nome": "Séries em alta", "numerado": True, "itens": alta_s},
            {"nome": "Top animes e desenhos", "numerado": False, "itens": anim},
            {"nome": "Top desenhos animados antigos", "numerado": False, "itens": old},
            {"nome": "Melhores de todos os tempos · Filmes", "numerado": False, "itens": best_f},
            {"nome": "Melhores de todos os tempos · Séries", "numerado": False, "itens": best_s},
        ]
        selos = {t: "Anos %d" % (year_of(self.det[t]["data"]) % 100 // 10 * 10) for t in old if year_of(self.det[t]["data"])}
        for t in list(selos):
            if selos[t] == "Anos 0":
                selos[t] = "Anos 2000"

        # temas
        temas = []
        thin = []
        for g in self.theme_lists:
            tl = []
            for th in g["temas"]:
                allow_anime = th["nome"] in ("Animação", "Baseados em games")
                fl = [t for t in th["filmes"] if allow_anime or (t in self.det and self.tipo(t) != "anime")]
                sl = [t for t in th["series"] if allow_anime or (t in self.det and self.tipo(t) != "anime")]
                f = by_rating(self.take(fl, th["nf"], need_br=False))
                s = by_rating(self.take(sl, th["ns"]))
                mark(f)
                mark(s)
                if len(f) < min(20, th["nf"]):
                    thin.append("%s (%d filmes)" % (th["nome"], len(f)))
                tl.append({"nome": th["nome"], "filmes": f, "series": s})
            temas.append({"grupo": g["grupo"], "cor": g["cor"], "temas": tl})
        if thin:
            self.report.append("Temas com poucos filmes: " + "; ".join(thin))

        # Sugestoes do ADM (livres da regra de 1980 e do filtro de streaming)
        adm_f = mark(by_rating([t for t in dict.fromkeys(self.adm_f) if self.usable(t, exempt_old=True)]))
        adm_s = mark(by_rating([t for t in dict.fromkeys(self.adm_s) if self.usable(t, exempt_old=True)]))
        adm_set = set(adm_f) | set(adm_s)

        # atores
        atores = []
        for name, cands in self.actor_cands:
            avail = [t for t in cands if self.usable(t, need_br=True)]
            n = R["titulos_por_ator"]
            pick = avail[:n]
            if len(pick) < 8:
                pick += [t for t in cands if t not in pick and self.usable(t)][:8 - len(pick)]
            if len(pick) < 3:
                self.report.append("Ator com poucos titulos (fica de fora): %s" % name)
                continue
            atores.append({"nome": name, "titulos": mark(by_rating(pick))})

        # cinema
        now = [t for t in self.cine_now if self.usable(t, exempt_old=True) and self.recent_cinema(t, 100)]
        now.sort(key=lambda t: -self.det[t]["pop"])
        em_cartaz = mark(now[:R["cinema_em_cartaz"]], True)
        destaque = next((t for t in em_cartaz if self.det[t]["fundo"]), em_cartaz[0] if em_cartaz else None)
        ests = []
        for t in self.cine_up:
            d = self.det.get(t)
            if not d or not d["capa"] or not d["sinopse"] or not d.get("cinema_br"):
                continue
            try:
                dt = datetime.date.fromisoformat(d["cinema_br"])
            except ValueError:
                continue
            if dt > self.today and t not in [e["id"] for e in ests]:
                ests.append({"id": t, "data": d["cinema_br"], "pop": d["pop"]})
        ests.sort(key=lambda e: -e["pop"])
        ests = sorted(({"id": e["id"], "data": e["data"]} for e in ests[:R["cinema_estreias"]]), key=lambda e: e["data"])
        mark([e["id"] for e in ests], True)

        sem = sum(1 for t in self.quick if t in self.det and self.det[t]["capa"] and not self.det[t]["sinopse"])
        if sem:
            self.report.append("Titulos deixados de fora por nao ter sinopse em portugues: %d" % sem)

        # titulos usados
        titulos = {}
        for t in sorted(used):
            d = self.det[t]
            gen = self.genero(t)
            rec = {"nome": d["nome"], "tipo": self.tipo(t), "ano": year_of(d["data"]), "nota": d["nota"],
                   "genero": gen, "subgenero": self.subgenero(t, gen), "sinopse": d["sinopse"],
                   "capa": IMG + "w342" + d["capa"], "cor": CORES.get(gen, "#3B2F5C")}
            if t[0] == "m":
                if d.get("duracao"):
                    rec["duracao"] = d["duracao"]
            else:
                if d.get("temporadas"):
                    rec["temporadas"] = d["temporadas"]
                if d.get("episodios"):
                    rec["episodios"] = d["episodios"]
            if d["trailer"]:
                rec["trailer"] = d["trailer"]
            if t in hero and d["fundo"]:
                rec["fundo"] = IMG + "w1280" + d["fundo"]
            if t in selos:
                rec["selo"] = selos[t]
            if t in adm_set:
                rec["adm"] = True
            if not rec["ano"]:
                del rec["ano"]
            titulos[t] = rec

        # tema e ator do dia (mudam todo dia, sempre 2)
        day = self.today.toordinal()
        names = [th["nome"] for g in temas for th in g["temas"] if len(th["filmes"]) >= 10]
        tema_dia = [names[(day * 2) % len(names)], names[(day * 2 + 1) % len(names)]] if len(names) >= 2 else names
        anames = [a["nome"] for a in atores if len(a["titulos"]) >= 8]
        ator_dia = [anames[(day * 2) % len(anames)], anames[(day * 2 + 1) % len(anames)]] if len(anames) >= 2 else anames

        out = {"versao": 1, "exemplo": False, "gerado": self.today.isoformat(),
               "fonte": "Este produto usa a API do TMDB, mas não é endossado nem certificado pelo TMDB.",
               "titulos": titulos, "rankings": rankings, "temas": temas,
               "adm": {"filmes": adm_f, "series": adm_s}, "atores": atores,
               "cinema": {"destaque": destaque, "emCartaz": em_cartaz, "estreias": ests},
               "jogos": [], "temaDoDia": tema_dia, "atorDoDia": ator_dia}
        self.stats = {"titulos": len(titulos), "temas": sum(len(g["temas"]) for g in temas), "atores": len(atores),
                      "adm": (len(adm_f), len(adm_s)), "rankings": [(r["nome"], len(r["itens"])) for r in rankings],
                      "em_cartaz": len(em_cartaz), "estreias": len(ests)}
        return out

    # ---------------- tudo ----------------

    def run(self, limit_themes=None, rapido=False):
        if rapido:  # teste rapido: poucos atores e poucas sugestoes do ADM
            self.atores_cfg["atores"] = self.atores_cfg["atores"][:5]
            self.adm_cfg["filmes"] = self.adm_cfg["filmes"][:15]
            self.adm_cfg["series"] = self.adm_cfg["series"][:5]
        t0 = time.time()
        self.log("Rankings...")
        self.collect_rankings()
        self.log("Temas...")
        self.collect_themes(limit_themes)
        self.log("Sugestoes do ADM...")
        self.collect_adm()
        self.log("Atores...")
        self.collect_actors()
        self.log("Cinema...")
        self.collect_cinema()
        self.log("Detalhes de %d titulos..." % len(self.quick))
        self.fetch_details()
        self.tm.save()
        out = self.build()
        os.makedirs(self.out_dir, exist_ok=True)
        path = os.path.join(self.out_dir, "conteudo.json")
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(path + ".tmp", path)
        size = os.path.getsize(path)
        lines = ["Arquivo do dia gerado em %s" % datetime.datetime.now().strftime("%d/%m/%Y %H:%M"),
                 "Tamanho: %.0f KB | Titulos: %d | Temas: %d | Atores: %d | ADM: %d filmes e %d series" %
                 (size / 1024, self.stats["titulos"], self.stats["temas"], self.stats["atores"], *self.stats["adm"]),
                 "Cinema: %d em cartaz, %d estreias" % (self.stats["em_cartaz"], self.stats["estreias"]),
                 "Rankings: " + "; ".join("%s (%d)" % r for r in self.stats["rankings"]),
                 "Pedidos ao TMDB: %d (erros: %d) | Tempo: %.0fs" % (self.tm.calls, self.tm.errors, time.time() - t0), ""]
        if self.adm_low:
            lines.append("Sugestoes do ADM com nome parecido, mas nao identico (conferir): " +
                         "; ".join("%s -> %s" % (n, self.det[t]["nome"] if t in self.det else t) for n, t in self.adm_low))
        lines += self.report
        with open(os.path.join(self.out_dir, "relatorio.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self.log("\n".join(lines[:6]))
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--saida", default=os.path.join(HERE, "site"))
    ap.add_argument("--temas", type=int, default=0, help="so os N primeiros temas (teste rapido)")
    ap.add_argument("--rapido", action="store_true", help="teste rapido: poucos atores e sugestoes do ADM")
    a = ap.parse_args()
    token = os.environ.get("TMDB_TOKEN", "").strip()
    if not token:
        print("Falta a variavel TMDB_TOKEN.", file=sys.stderr)
        sys.exit(2)
    Robo(token, a.saida, lambda m: print(m, flush=True)).run(a.temas or None, a.rapido)


if __name__ == "__main__":
    main()
