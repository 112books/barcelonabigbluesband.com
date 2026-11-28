#!/usr/bin/env python3
"""
Informe setmanal de trafic -- Barcelona Big Blues Band.

Combina:
  - GoatCounter (visites i pagines mes vistes)
  - Google Search Console (clics, impressions, CTR, posicio i consultes)

Sortida: Markdown per stdout (i opcionalment --out) i un resum per a Telegram.

Variables d'entorn:
  GOATCOUNTER_TOKEN   token d'API de GoatCounter
  GSC_SA_JSON         credencials JSON del compte de servei de Search Console
  GSC_SITE            propietat (per defecte: sc-domain:barcelonabigbluesband.com)
  GC_ACCOUNT          compte de GoatCounter (per defecte: barcelonabigbluesband)
"""
import argparse, datetime as dt, json, os, urllib.parse, urllib.request

GC_ACCOUNT = os.environ.get("GC_ACCOUNT", "barcelonabigbluesband")
GC_TOKEN = os.environ.get("GOATCOUNTER_TOKEN", "")
GSC_SITE = os.environ.get("GSC_SITE", "sc-domain:barcelonabigbluesband.com")
GSC_SA = os.environ.get("GSC_SA_JSON", "")


def http(url, headers=None, timeout=45):
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def week_range(offset_weeks=0):
    today = dt.date.today()
    end = today - dt.timedelta(days=today.weekday()) - dt.timedelta(days=1, weeks=offset_weeks)
    return end - dt.timedelta(days=6), end


def goatcounter(start, end):
    if not GC_TOKEN:
        return None
    base = "https://%s.goatcounter.com/api/v0" % GC_ACCOUNT
    qs = urllib.parse.urlencode({"start": start.isoformat(), "end": end.isoformat(), "limit": 20})
    try:
        hits = http(base + "/stats/hits?" + qs, headers={"Authorization": "Bearer " + GC_TOKEN})
    except Exception as e:
        return {"error": str(e)[:200]}
    hs = hits.get("hits", [])
    total = sum(h.get("count", 0) for h in hs)
    top = [(h.get("path") or h.get("title") or "?", h.get("count", 0)) for h in hs[:10]]
    return {"total": total, "top": top}


def gsc(start, end):
    if not GSC_SA:
        return None
    try:
        from google.oauth2 import service_account
        from google.auth.transport.requests import AuthorizedSession
    except ImportError:
        return {"error": "falta google-auth (pip install google-auth)"}
    try:
        creds = service_account.Credentials.from_service_account_info(
            json.loads(GSC_SA), scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
        sess = AuthorizedSession(creds)
        url = ("https://searchconsole.googleapis.com/webmasters/v3/sites/%s/searchAnalytics/query"
               % urllib.parse.quote(GSC_SITE, safe=""))
        base = {"startDate": start.isoformat(), "endDate": end.isoformat(), "dataState": "final"}

        def q(dimensions, limit=None):
            payload = dict(base, dimensions=dimensions)
            if limit:
                payload["rowLimit"] = limit
            r = sess.post(url, json=payload, timeout=60)
            if r.status_code != 200:
                raise RuntimeError("HTTP %s: %s" % (r.status_code, r.text[:160]))
            return r.json().get("rows", [])

        return {"totals": q([]), "queries": q(["query"], 25), "pages": q(["page"], 25)}
    except Exception as e:
        return {"error": str(e)[:300]}


def build(start, end, gc_now, gc_prev, gsc_now, gsc_prev):
    out = ["# Informe setmanal · %s -> %s" % (start, end), ""]
    out.append("## Visites (GoatCounter)")
    if gc_now is None:
        out.append("_Sense token de GoatCounter: seccio omesa._")
    elif "error" in gc_now:
        out.append("_Error: %s_" % gc_now["error"])
    else:
        prev = (gc_prev or {}).get("total", 0)
        out.append("- Visites: **%d** (setmana anterior: %d, %+d)" % (gc_now["total"], prev, gc_now["total"] - prev))
        if gc_now["top"]:
            out.append("- Pagines mes vistes:")
            for p, c in gc_now["top"]:
                out.append("  - %s — %d" % (p, c))

    out += ["", "## Google Search Console"]
    if gsc_now is None:
        out.append("_Sense credencials de GSC: seccio omesa._")
    elif "error" in gsc_now:
        out.append("_Error: %s_" % gsc_now["error"])
    else:
        t = gsc_now["totals"][0] if gsc_now["totals"] else {}
        pt = (gsc_prev or {}).get("totals") or [{}]
        p = pt[0] if pt else {}
        out.append("- Clics: **%d** (abans %d)" % (t.get("clicks", 0), p.get("clicks", 0)))
        out.append("- Impressions: **%d** (abans %d)" % (t.get("impressions", 0), p.get("impressions", 0)))
        out.append("- CTR: **%.1f%%** · Posicio mitjana: **%.1f**" % (100 * t.get("ctr", 0), t.get("position", 0) or 0))
        opp = [r for r in gsc_now["queries"] if 3.5 <= r.get("position", 99) <= 20 and r.get("impressions", 0) >= 3]
        if opp:
            out.append("- **Oportunitats** (posicio 4-20):")
            for r in opp[:8]:
                out.append("  - %s — %d impr · pos %.1f · %d clics"
                           % (r["keys"][0], r.get("impressions", 0), r.get("position", 0), r.get("clicks", 0)))
        for r in gsc_now["queries"][:8]:
            out.append("- %s — %d clics · %d impr · pos %.1f"
                       % (r["keys"][0], r.get("clicks", 0), r.get("impressions", 0), r.get("position", 0)))
    return "\n".join(out)


def telegram_summary(md):
    keep = [l for l in md.splitlines() if l.startswith(("- Visites", "- Clics", "- Impressions", "- CTR"))]
    return "BBBB-Web · informe setmanal\n" + "\n".join(keep[:6])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out")
    ap.add_argument("--summary", action="store_true")
    args = ap.parse_args()

    s1, e1 = week_range(0)
    s0, e0 = week_range(1)
    md = build(s1, e1, goatcounter(s1, e1), goatcounter(s0, e0), gsc(s1, e1), gsc(s0, e0))
    if args.out:
        open(args.out, "w", encoding="utf-8").write(md + "\n")
    print(telegram_summary(md) if args.summary else md)


if __name__ == "__main__":
    main()
