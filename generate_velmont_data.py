"""Creates data/velmont_erp_export.xlsx: a FICTIONAL, deliberately messy ERP export for Velmont Supply (Jan 2023 to Nov 2026).

Sep to Nov 2025 and Sep to Nov 2026 are anchored to the existing fictional Velmont sales cockpit (velmont_anchor.json).
Everything else is simulated. The defects are planted on purpose. No real company, customer or person is in this file.
"""
import json, os
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
rng = np.random.default_rng(2026)
A = json.load(open(os.path.join(HERE, "data", "velmont_anchor.json")))
ASOF, TAX = pd.Timestamp("2026-11-30"), 1.14975
SEAS = dict(zip(range(1, 13), [.80, .82, .92, 1.0, 1.08, 1.10, 1.02, 1.0, 1.04, 1.03, 1.02, .84]))
docs, seq = [], [10000]

def add(cust, rep, day, amt, term=30, closed=None, no=None, kind="Invoice"):
    if no is None:
        seq[0] += 1; no = f"INV-{seq[0]}" if kind == "Invoice" else f"CN-{seq[0]}"
    docs.append(dict(no=no, kind=kind, date=pd.Timestamp(day), cust=cust, rep=rep, net=round(float(amt), 2),
                     due=pd.Timestamp(day) + pd.Timedelta(days=term), closed=closed))

def pay(day, slow, latest):
    d = pd.Timestamp(day) + pd.Timedelta(days=int(np.clip(rng.lognormal(np.log(32 * slow), .35), 2, 200)))
    return min(d, latest) if latest > pd.Timestamp(day) else pd.Timestamp(day)

def split_month(total, avg, m0, first=None, last=None):
    """Splits a monthly total into invoices that add up to the cent."""
    n = max(1, int(round(total / max(avg, 50))))
    a, b = max(m0, first or m0), min(m0 + pd.offsets.MonthEnd(0), last or ASOF)
    if b < a or total <= 0: return []
    parts = np.round(total * rng.dirichlet(np.full(n, 6.0)), 2)
    parts[-1] = round(total - parts[:-1].sum(), 2)
    return [(a + pd.Timedelta(days=int(d)), p) for d, p in zip(sorted(rng.integers(0, (b - a).days + 1, n)), parts)]

# ---------- customers of the existing cockpit ----------
known = pd.DataFrame(A["docs"], columns=["no", "kind", "date", "cust", "rep", "net", "closed"])
known["date"], known["closed"] = pd.to_datetime(known.date), pd.to_datetime(known.closed)
master = []
for c in A["customers"]:
    n, k = c["name"], known[known.cust == c["name"]]
    slow = float(rng.choice([.8, 1, 1.2, 1.9], p=[.25, .4, .25, .1])) if n != "Granite Ridge Construction" else 2.2
    inv = k[(k.kind == "Invoice") & (k.net > 0)].net
    f25, f26 = np.mean(c["m25"]), np.mean(c["m26"])
    avg = inv.mean() if len(inv) else max(f25 / max(30 / (c["freq"] or 10), 1), 60)
    master.append(dict(customer=n, owner=c["owner"], type=c["type"], terms=30))
    rep = c["rep"]
    for r in k.itertuples():
        add(n, r.rep, r.date, r.net, closed=r.closed if pd.notna(r.closed) else None, no=r.no, kind=r.kind)
    for i, v in enumerate(c["m25"]):                                   # Sep to Nov 2025, exact
        for d, p in split_month(v, avg, pd.Timestamp(2025, 9 + i, 1)): add(n, rep, d, p, closed=pay(d, slow, pd.Timestamp("2026-08-31")))
    last = pd.Timestamp(c["last"])
    if f25 > 0: start = pd.Timestamp("2025-12-01")
    else: start = min(pd.Timestamp("2025-12-01") + pd.Timedelta(days=int(rng.integers(20, 240))), k.date.min())
    fade = rng.random() < .5
    quiet, small = 0, max(f25, f26) < 8000                             # smaller customers sometimes pause 1 to 3 months, then come back
    for m0 in pd.date_range("2025-12-01", "2026-08-01", freq="MS"):    # bridge between the two anchored autumns
        if small and quiet <= 0 and rng.random() < .07: quiet = int(rng.integers(1, 4))
        quiet -= 1
        if quiet >= 0: continue
        if m0 + pd.offsets.MonthEnd(0) < start or m0 > last: continue
        w = ((m0.year - 2025) * 12 + m0.month - 10) / 12
        lvl = f25 if f26 == 0 else f26 if f25 == 0 else f25 ** (1 - w) * f26 ** w
        if f26 == 0 and fade and (last - m0).days < 90: lvl *= .5
        tgt = lvl * SEAS[m0.month] / 1.03 * rng.lognormal(0, .12)
        have = k[(k.date >= m0) & (k.date <= m0 + pd.offsets.MonthEnd(0))].net.sum()
        if tgt - have > avg * .5:
            for d, p in split_month(tgt - have, avg, m0, start, last): add(n, rep, d, p, closed=pay(d, slow, pd.Timestamp("2026-08-31")))
    if f25 > 0:                                                        # history before Sep 2025
        s0 = pd.Timestamp("2023-01-01") if rng.random() < .6 else pd.Timestamp("2023-01-01") + pd.Timedelta(days=int(rng.integers(60, 850)))
        quiet = 0
        for m0 in pd.date_range("2023-01-01", "2025-08-01", freq="MS"):
            if small and quiet <= 0 and rng.random() < .07: quiet = int(rng.integers(1, 4))
            quiet -= 1
            if quiet >= 0: continue
            if m0 + pd.offsets.MonthEnd(0) < s0: continue
            yrs = (2025.8 - (m0.year + m0.month / 12))
            tgt = f25 * 1.07 ** -yrs * SEAS[m0.month] / 1.03 * rng.lognormal(0, .12)
            for d, p in split_month(tgt, avg, m0, s0): add(n, rep, d, p, closed=pay(d, slow, ASOF))

# ---------- smaller accounts that came and went, never active in the two anchored autumns ----------
W1 = "Alpine Borealis Cartier Dominion Elmwood Frontenac Glacier Horizon Island Jardin Kodiak Lachine Mistral Nordet Outaouais Papineau Quartz Rosemont Stanstead Tremblant Ungava Verdun Wakefield Yamaska".split()
W2 = ["Contracting", "Electric", "Plumbing", "Property Services", "Mechanical", "Roofing", "Interiors", "Garage", "Snow Services"]
names = [f"{a} {b}" for a in W1 for b in W2[:-1]]; rng.shuffle(names)
reps = A["reps"]; seniors = [r for r in reps if r != "Lucas Moreau"]
def renew(n, owner, a, b, gap, size, slow):
    d = a + pd.Timedelta(days=int(rng.integers(0, max(int(gap), 1)))); fade = rng.random() < .5
    while d <= b:
        add(n, owner, d, size * rng.lognormal(0, .5) * SEAS[d.month], closed=pay(d, slow, pd.Timestamp("2026-08-31")))
        g = gap * (2 if fade and (b - d).days < 90 else 1)
        d += pd.Timedelta(days=max(1, int(rng.gamma(1.5, g / 1.5)))) + pd.Timedelta(days=int(rng.uniform(40, 120)) if rng.random() < .08 else 0)
for i in range(110):
    n = names[i]; owner = rng.choice(seniors) if rng.random() < .85 else None
    if i < 85:
        a = pd.Timestamp("2023-01-01") if rng.random() < .55 else pd.Timestamp("2023-01-01") + pd.Timedelta(days=int(rng.integers(0, 700)))
        b = a + pd.Timedelta(days=int(rng.integers(120, max(121, (pd.Timestamp("2025-08-31") - a).days + 1))))
        b = min(b, pd.Timestamp("2025-08-31"))
    else:
        a = pd.Timestamp("2025-12-01") + pd.Timedelta(days=int(rng.integers(0, 90))); b = a + pd.Timedelta(days=int(rng.integers(90, 180)))
        b = min(b, pd.Timestamp("2026-08-28"))
    master.append(dict(customer=n, owner=owner, type="Contractor", terms=30))
    renew(n, owner, a, b, rng.uniform(8, 50), rng.lognormal(np.log(420), .6), float(rng.choice([.8, 1, 1.3, 2], p=[.2, .45, .25, .1])))
for a_ in W1[:12]:                                                     # winter accounts: silent every summer, back every December
    n = f"{a_} Snow Services"; owner = rng.choice(seniors); g, s = rng.uniform(8, 20), rng.lognormal(np.log(600), .4)
    master.append(dict(customer=n, owner=owner, type="Seasonal", terms=30))
    for y in (2022, 2023, 2024, 2025): renew(n, owner, max(pd.Timestamp(y, 12, 1), pd.Timestamp("2023-01-01")), pd.Timestamp(y + 1, 4, 20), g, s, 1.0)

T = pd.DataFrame(docs).sort_values(["date", "no"]).reset_index(drop=True)
M = pd.DataFrame(master)
assert T.no.is_unique and T.date.max() <= ASOF
T["fy"] = T.date.dt.year + (T.date.dt.month >= 9)
truth = T.groupby(T.date.dt.to_period("M")).net.sum().round(2)

# ---------- plant the defects ----------
ix = lambda q, frac=None, n=None: rng.choice(T.index[q], n or int(q.sum() * frac), replace=False)
early = T.date < "2025-09-01"
T.loc[ix(early & T.rep.notna(), .10), "rep"] = None
bad_close = ix((T.date < "2026-06-01") & T.closed.notna(), n=70)
T.loc[bad_close, "closed"] = [T.date[i] - pd.Timedelta(days=int(rng.integers(3, 120))) for i in bad_close]
T.loc[ix(T.kind == "Invoice", .04), "due"] = pd.NaT
T["gross"] = (T.net * TAX).round(2)
err = ix(T.kind == "Invoice", n=45); T["err"] = False; T.loc[err, "err"] = True
lost = ix(early & T.err, n=4); T["lost"] = False; T.loc[lost, "lost"] = True

def name_noise(n):
    r = rng.random()
    return n.upper() if r < .03 else "  " + n + " " if r < .06 else n + " Inc." if r < .08 else n.replace(" ", "  ", 1) if r < .10 else n
FR = "janv févr mars avr mai juin juil août sept oct nov déc".split()
def fdate(d, style):
    if pd.isna(d): return None
    return {"us": d.strftime("%m/%d/%Y"), "eu": d.strftime("%d/%m/%Y"), "iso": d.strftime("%Y-%m-%d"), "txt": f"{d:%b} {d.day}, {d.year}",
            "fr": f"{d.day} {FR[d.month-1]} {d.year}", "serial": (d - pd.Timestamp("1899-12-30")).days, "dt": d.to_pydatetime()}[style]
def famt(v, style):
    s = f"{abs(v):,.2f}"
    if style == "num": return v
    if style == "usd": return f"(${s})" if v < 0 else f"${s}"
    if style == "fr": return ("-" if v < 0 else "") + s.replace(",", "\u00a0").replace(".", ",") + " $"
    return ("-" if v < 0 else "") + "CAD " + s
HEAD = {2023: ["Doc No", "Type", "Date", "Period", "Customer", "Sales Rep", "Net Amount", "Amount incl. tax", "Due Date", "Date Closed"],
        2024: ["Document Number", "Transaction Type", "Trans. Date", "Posting Period", "Customer Name", "Salesperson", "Amount (Net)", "Amount (Gross)", "Due", "Closed"],
        2025: ["No document", "Type", "Date", "Période", "Client", "Représentant", "Montant net", "Montant avec taxes", "Échéance", "Date de fermeture"],
        2026: ["Document Number", "Type", "Date", "Period", "Customer", "Sales Rep", "Amount (Net)", "Amount (Gross)", "Due Date", "Date Closed"],
        2027: ["Document Number", "Type", "Date", "Period", "Customer", "Sales Rep", "Amount (Net)", "Amount (Gross)", "Due Date", "Date Closed"]}
DS = {2023: ("us", "eu"), 2024: ("eu", "us"), 2025: ("iso", "fr"), 2026: ("dt", "serial"), 2027: ("txt", "iso")}
AS = {2023: ("usd", "num"), 2024: ("num", "cad"), 2025: ("fr", "num"), 2026: ("num", "usd"), 2027: ("num", "cad")}
out = os.path.join(HERE, "data", "velmont_erp_export.xlsx")
with pd.ExcelWriter(out, engine="openpyxl") as xw:
    prev = None
    for y in sorted(HEAD):
        g = T[T.fy == y]; rows = []
        dup = pd.concat([g.sample(25, random_state=y), prev.tail(15)]) if prev is not None else g.sample(25, random_state=y)
        for t in pd.concat([g, dup]).itertuples():
            ds, am = (DS[y][int(rng.random() < .12)] for _ in "a").__next__(), AS[y][int(rng.random() < .15)]
            net = "ERROR" if t.err else famt(t.net, am)
            gross = None if t.lost else famt(t.gross, am)
            rows.append([t.no, t.kind if rng.random() > .02 else t.kind.lower(), fdate(t.date, ds), f"{t.date:%b %Y}", name_noise(t.cust), t.rep, net, gross, fdate(t.due, ds), fdate(t.closed, ds)])
        for j in range(3):
            rows.insert(int(rng.integers(5, len(rows))), [f"TEST-{y}{j}", "Invoice", fdate(g.date.iloc[0], DS[y][0]), f"{g.date.iloc[0]:%b %Y}", "TEST CUSTOMER do not use", None, 9999, 9999, None, None])
        rows.insert(len(rows) // 2, [None] * 10)
        rows.append(["Total", None, None, None, None, None, round(g.net.sum(), 2), round(g.gross.sum(), 2), None, None])
        title = [[f"Velmont Supply: sales register FY{y-1}-{str(y)[2:]} (fictional data)"] + [None] * 9, [None] * 10]
        pd.DataFrame(title + [HEAD[y]] + rows).to_excel(xw, sheet_name=f"FY{y-1}-{str(y)[2:]}", index=False, header=False)
        prev = g
    M.rename(columns={"customer": "Customer", "owner": "Account Owner", "type": "Customer Type", "terms": "Terms (days)"}).to_excel(xw, sheet_name="Customers", index=False)
    pd.DataFrame({"Period": [f"{p.to_timestamp():%b %Y}" for p in truth.index], "GL Net Sales": truth.values}).to_excel(xw, sheet_name="GL Control", index=False)
print("documents", len(T), "| customers", T.cust.nunique(), "| net", round(T.net.sum(), 2))
print("Sep-Nov 2025", round(truth["2025-09":"2025-11"].sum(), 2), "| Sep-Nov 2026", round(truth["2026-09":"2026-11"].sum(), 2))
print(truth.groupby(truth.index.year).sum().round(0).to_dict()); print(truth["2025-06":].round(0).to_dict())
