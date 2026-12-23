"""Customer Call List pipeline: raw ERP export in, monthly decision out.

    from cockpit_pipeline import SalesPipeline
    p = SalesPipeline("client_config.json").run("data/velmont_erp_export.xlsx")
    p.call_list            # who to call this month, who calls, how much is at stake

New month: drop in the new export and run the same line. New client: copy client_config.json and change the values.
"""
from __future__ import annotations
import json, re, sys, time, unicodedata, warnings
from pathlib import Path
import numpy as np, pandas as pd

warnings.filterwarnings("ignore")

# Every header seen in client exports, mapped to one standard name. Add synonyms here for a new ERP.
SYNONYMS = {
    "doc": ["doc no", "document number", "no document", "invoice number", "document no"],
    "kind": ["type", "transaction type"],
    "date": ["date", "trans. date", "transaction date", "invoice date"],
    "period": ["period", "posting period", "periode"],
    "customer": ["customer", "customer name", "client"],
    "salesman": ["sales rep", "salesperson", "representant", "salesman"],
    "net": ["net amount", "amount (net)", "montant net"],
    "gross": ["amount incl. tax", "amount (gross)", "montant avec taxes"],
    "due": ["due date", "due", "echeance"],
    "closed": ["date closed", "closed", "date de fermeture"],
}
MONTHS = {m: i for i, ms in enumerate([("jan", "janv"), ("feb", "fevr"), ("mar", "mars"), ("apr", "avr"), ("may", "mai"), ("jun", "juin"),
          ("jul", "juil"), ("aug", "aout"), ("sep", "sept"), ("oct",), ("nov",), ("dec",)], 1) for m in ms}
FEATURES = ["days_since", "late_ratio", "n_invoices", "usual_gap", "n_recent", "log_recent", "log_before", "tenure"]


def plain(s) -> str:
    """Lower case, no accents, single spaces."""
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", s).strip().lower()


def parse_amount(v):
    """'$1,234.50', '1 234,50 $', '(12.00)', 'CAD 500' -> float. Anything else, such as 'ERROR', -> NaN."""
    if v is None or isinstance(v, (int, float, np.number)):
        return float(v) if v is not None else np.nan
    s = str(v).replace("\u00a0", "").replace(" ", "")
    neg = s.startswith("(") or "-" in s
    s = re.sub(r"[^0-9.,]", "", s)
    if not re.search(r"\d", s): return np.nan
    s = s.replace(".", "").replace(",", ".") if re.search(r",\d{2}$", s) else s.replace(",", "")
    try: x = float(s)
    except ValueError: return np.nan
    return -x if neg else x


def date_options(v) -> dict:
    """Every plausible reading of a raw date, by style. '03/05/2024' gives two: March 5 (us) and 3 May (eu)."""
    if v is None or (isinstance(v, float) and np.isnan(v)) or v is pd.NaT: return {}
    if isinstance(v, (int, float, np.number)):
        return {"serial": pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(v))} if 20000 < v < 80000 else {}
    if hasattr(v, "year"): return {"date": pd.Timestamp(v).normalize()}
    s = plain(v); out = {}
    def put(k, y, m, d):
        try: out[k] = pd.Timestamp(int(y), int(m), int(d))
        except ValueError: pass
    if m := re.fullmatch(r"(\d{4})-(\d\d)-(\d\d).*", s): put("iso", *m.groups())
    elif m := re.fullmatch(r"(\d\d?)/(\d\d?)/(\d{4})", s): put("us", m[3], m[1], m[2]); put("eu", m[3], m[2], m[1])
    elif (m := re.fullmatch(r"([a-z]+)\.? (\d\d?),? (\d{4})", s)) and m[1] in MONTHS: put("text", m[3], MONTHS[m[1]], m[2])
    elif (m := re.fullmatch(r"(\d\d?) ([a-z]+)\.? (\d{4})", s)) and m[2] in MONTHS: put("text", m[3], MONTHS[m[2]], m[1])
    elif re.fullmatch(r"\d{5}(\.0)?", s): return date_options(float(s))
    return out


class SalesPipeline:
    def __init__(self, config="client_config.json", **overrides):
        self.cfg = {**(json.loads(Path(config).read_text(encoding="utf-8")) if isinstance(config, (str, Path)) else config), **overrides}
        self.log, self.timing = [], {}

    # ------------------------------------------------------------------ 1. load
    def load(self, path):
        """Reads every tab, finds the header row, maps the headers and stacks the tabs. Changes no value."""
        book = pd.read_excel(path, sheet_name=None, header=None, dtype=object)
        parts, self.sheets = [], {}
        for name, raw in book.items():
            if name in (self.cfg["customer_sheet"], self.cfg["control_sheet"]): continue
            look = {plain(s): k for k, v in SYNONYMS.items() for s in v}
            hits = raw.head(15).apply(lambda r: sum(plain(x) in look for x in r if pd.notna(x)), axis=1)
            if hits.max() < 6: raise ValueError(f"Tab '{name}': header row not found. Add its headers to SYNONYMS.")
            h = int(hits.idxmax()); d = raw.iloc[h + 1:].copy()
            d.columns = [look.get(plain(x), f"extra_{i}") for i, x in enumerate(raw.iloc[h])]
            missing = [k for k in SYNONYMS if k not in d.columns]
            if missing: raise ValueError(f"Tab '{name}': missing columns {missing}")
            d = d[list(SYNONYMS)]; d.insert(0, "tab", name); self.sheets[name] = dict(header_row=h + 1, rows=len(d)); parts.append(d)
        self.raw = pd.concat(parts, ignore_index=True)
        c = pd.read_excel(path, sheet_name=self.cfg["customer_sheet"]) if self.cfg["customer_sheet"] in book else pd.DataFrame(columns=["Customer", "Account Owner", "Customer Type", "Terms (days)"])
        c.columns = ["customer", "owner", "type", "terms"]; self.master = c
        g = pd.read_excel(path, sheet_name=self.cfg["control_sheet"]) if self.cfg["control_sheet"] in book else None
        self.control = None if g is None else pd.Series(g.iloc[:, 1].values, index=pd.PeriodIndex(pd.to_datetime(g.iloc[:, 0], format="%b %Y"), freq="M"))
        return self

    def _key(self, s): return re.sub(r"[ ,]+(inc|ltd|llc|ltee)\.?$", "", plain(s))

    # ------------------------------------------------------------------ 2. diagnose, before touching anything
    def diagnose(self):
        r = self.raw; body = r[r.doc.notna() & r.date.notna()]
        opts = body.date.map(date_options); names = body.customer.dropna().astype(str)
        amb = opts.map(lambda o: len({*o.values()}) > 1)
        style = lambda o: "/".join(sorted(o)) or "unreadable"
        txt = body.net.map(lambda v: isinstance(v, str)); err = body.net.map(parse_amount).isna()
        test = names[names.str.contains("test customer", case=False)]
        dup = body.duplicated("doc", keep="first") & ~body.customer.astype(str).str.contains("test customer", case=False)
        canon = names.map(self._key)
        rows = [
            ("Structure", "Tabs with different headers, in two languages, with title rows on top", len(self.sheets), "Find the header row, map headers to one standard list"),
            ("Structure", "Fiscal year starts in September, so one calendar year sits in two tabs", len(self.sheets), "Stack all tabs, then use calendar dates; keep the fiscal year as a label"),
            ("Structure", "Subtotal and blank rows inside the data", int(len(r) - len(body)), "Remove: no document number and date"),
            ("Structure", "Test records left in production", len(test), "Remove: customer is marked TEST"),
            ("Structure", "Same document exported twice, often in two fiscal tabs", int(dup.sum()), "Keep one per document number"),
            ("Dates", f"{opts.map(style).nunique()} date formats mixed", len(body), "Read every plausible format"),
            ("Dates", "Dates that can be read two ways (03/05: March 5 or 3 May)", int(amb.sum()), "Keep the reading that matches the posting period"),
            ("Dates", "Invoices with no due date", int((body.due.isna() & body.kind.map(plain).eq("invoice")).sum()), "Invoice date + customer terms"),
            ("Amounts", "Amounts stored as text ($, CAD, French format, brackets)", int((txt & ~err).sum()), "Convert, keep the sign"),
            ("Amounts", "Net amount is 'ERROR'", int(err.sum()), "Rebuild from the amount with tax; quarantine if both are missing. Never fill with an average"),
            ("Text", "Customer name written in several ways", int(names.nunique() - canon.nunique()), "Match on a cleaned name"),
            ("Ownership", "Documents with no salesman", int(body.salesman.isna().sum()), "Invoice name, then customer record, then Unassigned"),
        ]
        self.diagnosis = pd.DataFrame(rows, columns=["Area", "What is wrong", "Rows or items", "Rule applied"])
        return self

    # ------------------------------------------------------------------ 3. clean
    def clean(self):
        d = self.raw[self.raw.doc.notna() & self.raw.date.notna()].copy()
        d = d[~d.customer.astype(str).str.contains("test customer", case=False)]
        d["kind"] = d.kind.map(plain).map(lambda k: "Credit note" if "credit" in k else "Invoice")
        d["period"] = pd.PeriodIndex(pd.to_datetime(d.period, format="%b %Y"), freq="M")
        # dates: the posting period decides between two readings, and the winning style is reused for due and closed dates of that row
        opts = d.date.map(date_options)
        fit = [{k: t for k, t in o.items() if t.to_period("M") == p} for o, p in zip(opts, d.period)]
        d["date"] = [next(iter(f.values()), next(iter(o.values()), pd.NaT)) for f, o in zip(fit, opts)]
        d["date_ok"] = [bool(f) for f in fit]
        style = pd.Series([next(iter(f)) if len(f) == 1 else None for f in fit], index=d.index)
        style = style.fillna(d.tab.map(style.groupby(d.tab).agg(lambda s: s.mode().iat[0] if s.notna().any() else "iso")))
        for c in ("due", "closed"):
            d[c] = pd.to_datetime([o.get(s, next(iter(o.values()), pd.NaT)) for o, s in zip(d[c].map(date_options), style)])
        # amounts
        net, gross = d.net.map(parse_amount), d.gross.map(parse_amount)
        rebuilt = net.isna() & gross.notna()
        d["net"] = net.where(~rebuilt, (gross / self.cfg["tax_multiplier"]).round(2)); d["gross"] = gross
        # customers: the master name wins, else the most frequent spelling
        d["ckey"] = d.customer.map(self._key); m = self.master.assign(ckey=self.master.customer.map(self._key)).drop_duplicates("ckey").set_index("ckey")
        common = d.assign(n=d.customer.astype(str).str.split().str.join(" ")).groupby("ckey").n.agg(lambda s: s.mode().iat[0])
        d["customer"] = d.ckey.map(m.customer).fillna(d.ckey.map(common))
        self.unknown_customers = sorted(set(d[~d.ckey.isin(m.index)].customer))
        n0 = len(d); d = d.sort_values("date").drop_duplicates(["doc", "kind"], keep="first"); dups = n0 - len(d)
        self.quarantine = d[d.net.isna() | d.date.isna()][["doc", "tab", "period", "customer"]].copy()
        d = d[d.net.notna() & d.date.notna()]
        # due and closed dates
        d["due_estimated"] = d.due.isna(); terms = d.ckey.map(m.terms).fillna(30)
        d["due"] = d.due.fillna(d.date + pd.to_timedelta(terms, "D"))
        bad = d.closed.notna() & (d.closed < d.date); d["closed_flag"] = bad
        d.loc[bad, "closed"] = d.loc[bad, "date"]                      # settled, but the day is unknown: treated as closed on the invoice date
        # ownership
        d["account_owner"] = d.ckey.map(m.owner); d["ctype"] = d.ckey.map(m.type).fillna("Unknown")
        d["owner_source"] = np.where(d.salesman.notna(), "Invoice", np.where(d.account_owner.notna(), "Customer record", "Unassigned"))
        d["salesman"] = d.salesman.fillna(d.account_owner).fillna("Unassigned")
        fm = self.cfg["fiscal_year_first_month"]; d["fiscal_year"] = d.date.dt.year + ((d.date.dt.month >= fm) & (fm > 1)).astype(int)
        self.diagnosis = self.diagnosis[self.diagnosis.Area != "Payments"]
        self.diagnosis.loc[len(self.diagnosis)] = ["Payments", "Invoices closed before their own date", int(bad.sum()), "Flag; treat as closed on the invoice date"]
        self.asof = pd.Timestamp(self.cfg.get("as_of") or d.date.max())
        self.data = d[d.date <= self.asof].drop(columns=["ckey"]).reset_index(drop=True)
        self.clean_stats = dict(raw_rows=len(self.raw), clean_rows=len(self.data), duplicates_removed=dups, amounts_rebuilt=int(rebuilt[d.index].sum()),
                                quarantined=len(self.quarantine), closed_before_invoice=int(bad.sum()), due_estimated=int(d.due_estimated.sum()),
                                dates_not_matching_period=int((~d.date_ok).sum()), owner_source={k: int(v) for k, v in d.owner_source.value_counts().items()},
                                customers=int(d.customer.nunique()))
        return self

    def tie_out(self):
        """Clean sales against the general ledger, month by month. A gap must be explained by the quarantine list."""
        m = self.data.groupby("period").net.sum()
        if self.control is None: self.tie = None; return self
        t = pd.DataFrame({"GL": self.control, "Clean data": m}).fillna(0.0); t["Gap"] = (t["Clean data"] - t.GL).round(2)
        t["Quarantined docs"] = self.quarantine.groupby("period").size().reindex(t.index).fillna(0).astype(int)
        t["Status"] = np.where(t.Gap.abs() < 1, "OK", np.where(t["Quarantined docs"] > 0, "Explained by quarantine", "CHECK"))
        t.loc[~t.index.isin(self.control.index), "Status"] = "No ledger total yet"
        self.tie = t
        return self

    # ------------------------------------------------------------------ 4. customer risk
    def features(self, day):
        """One row per active repeat customer, using only what was known before `day`."""
        c, day = self.cfg, pd.Timestamp(day)
        x = self._inv[self._inv.date < day]; H = pd.Timedelta(days=1)
        u = x.drop_duplicates(["customer", "date"]).sort_values(["customer", "date"])
        gap = u.groupby("customer").date.diff().dt.days.groupby(u.customer).median()
        g = x.groupby("customer"); f = pd.DataFrame({"n_invoices": u.groupby("customer").size(), "last": g.date.max(), "first": g.date.min(), "usual_gap": gap})
        f = f[(f.n_invoices >= c["min_invoices"]) & (f["last"] >= day - c["active_days"] * H)]
        half = c["active_days"] / 2; rec = x[x.date >= day - half * H]; bef = x[(x.date < day - half * H) & (x.date >= day - c["active_days"] * H)]
        f["days_since"] = (day - f["last"]).dt.days; f["late_ratio"] = f.days_since / f.usual_gap.clip(lower=3)
        f["n_recent"] = rec.groupby("customer").size().reindex(f.index).fillna(0)
        f["recent"] = rec.groupby("customer").net.sum().reindex(f.index).fillna(0); f["before"] = bef.groupby("customer").net.sum().reindex(f.index).fillna(0)
        f["log_recent"], f["log_before"] = np.log1p(f.recent), np.log1p(f.before); f["tenure"] = (day - f["first"]).dt.days
        f["annual_sales"] = x[x.date >= day - 365 * H].groupby("customer").net.sum().reindex(f.index).fillna(0)     # value = invoices of the last 12 months, easy to audit
        return f

    @staticmethod
    def _models():
        from sklearn.linear_model import LogisticRegression
        from sklearn.pipeline import make_pipeline
        from sklearn.preprocessing import StandardScaler
        from xgboost import XGBClassifier
        return {"Logistic regression": lambda: make_pipeline(StandardScaler(), LogisticRegression(C=.3, max_iter=1000)),
                "XGBoost": lambda: XGBClassifier(n_estimators=120, max_depth=3, learning_rate=.05, subsample=.8, colsample_bytree=.8, min_child_weight=5, random_state=7, n_jobs=2)}

    def _candidates(self, f):
        """Business rule: only customers who are late against their own rhythm, or whose sales dropped, can be on the list."""
        return (f.late_ratio >= self.cfg["late_ratio"]) | (f.recent <= f.before * (1 - self.cfg["drop_trigger"]))

    def risk(self):
        from sklearn.metrics import roc_auc_score
        c = self.cfg; H = pd.Timedelta(days=c["horizon_days"])
        self._inv = self.data[(self.data.kind == "Invoice") & (self.data.net > 0) & ~self.data.ctype.isin(c["exclude_types"])][["customer", "date", "net"]]
        first = (self._inv.date.min() + pd.Timedelta(days=c["active_days"])).to_period("M").to_timestamp() + pd.offsets.MonthBegin(1)
        rows = []
        for s in pd.date_range(first, self.asof + pd.Timedelta(days=1) - H, freq="MS"):
            f = self.features(s); w = self._inv[(self._inv.date >= s) & (self._inv.date < s + H)].customer.unique()
            later = self._inv[self._inv.date >= s + H].customer.unique()
            rows.append(f.assign(snapshot=s, silent=(~f.index.isin(w)).astype(int), came_back=f.index.isin(later)))
        S = pd.concat(rows).rename_axis("customer").reset_index(); self.panel = S
        test_days = sorted(S.snapshot.unique())[-c["backtest_snapshots"]:]; out = []
        for s in test_days:                                            # walk forward: train only on outcomes already known on that day
            tr, te = S[S.snapshot + H <= s], S[S.snapshot == s].copy()
            if tr.silent.nunique() < 2: continue
            for n, mk in self._models().items(): te[n] = mk().fit(tr[FEATURES], tr.silent).predict_proba(te[FEATURES])[:, 1]
            te["Days since last invoice (rule)"] = te.days_since; out.append(te)
        B = pd.concat(out); self.backtest = B
        k = c["calls_per_month"]; lost = B[B.silent == 1]; B["ok"] = self._candidates(B)
        top = lambda s: B.assign(_s=s).sort_values("_s", ascending=False).groupby("snapshot").head(k)
        caught = lambda T: T[T.silent == 1].annual_sales.sum() / lost.annual_sales.sum()
        both = lambda n: top(np.where(B.ok, B[n] * B.annual_sales, -1.0))
        names = list(self._models())
        self.model_table = pd.DataFrame([dict(Model=n, AUC=round(roc_auc_score(B.silent, B[n]), 3), **{"Silent sales caught by the list": round(caught(both(n)), 3) if n in names else np.nan})
                                         for n in ["Days since last invoice (rule)"] + names])
        # business rule for the choice: the explainable model stays unless XGBoost catches at least 5 points more silent sales
        m = self.model_table.set_index("Model")["Silent sales caught by the list"]
        self.model_name = "XGBoost" if m["XGBoost"] - m["Logistic regression"] >= .05 else "Logistic regression"
        B["p"] = B[self.model_name]; B["score"] = np.where(B.ok, B.p * B.annual_sales, -1.0)
        rank = {"Longest since last invoice": "days_since", "Biggest customers": "annual_sales", "Model risk only": "p", "Risk x value, late or falling customers": "score"}
        self.list_table = pd.DataFrame([dict(Method=n, **{"Went silent": T.silent.mean(), "Silent sales caught": caught(T)}) for n, col in rank.items() for T in [top(B[col])]])
        self.risk_facts = dict(test_months=int(B.snapshot.nunique()), customers_scored=round(len(B) / B.snapshot.nunique(), 1), silent_per_month=round(len(lost) / B.snapshot.nunique(), 1),
                               silent_annual_sales=round(lost.annual_sales.sum() / B.snapshot.nunique()), base_rate=round(float(B.silent.mean()), 3),
                               came_back_share=round(float(lost[lost.snapshot < lost.snapshot.max() - pd.Timedelta(days=120)].came_back.mean()), 3), horizon_days=c["horizon_days"])
        # calibration: does a 60% risk really mean 6 out of 10?
        B["band"] = pd.cut(B.p, [0, .2, .4, .6, .8, 1.0], include_lowest=True).astype(str)
        self.calibration = B.groupby("band").agg(customers=("p", "size"), predicted=("p", "mean"), actual=("silent", "mean")).round(2).reset_index()
        self.model = self._models()[self.model_name]().fit(S[FEATURES], S.silent)
        if self.model_name == "Logistic regression":
            self.drivers = pd.Series(self.model[-1].coef_[0], FEATURES).sort_values(key=abs, ascending=False).round(2)
        else: self.drivers = pd.Series(self.model.feature_importances_, FEATURES).sort_values(ascending=False).round(2)
        return self

    def score(self):
        """Today's list: every active repeat customer with risk, value, owner, overdue invoices and one action."""
        c, day = self.cfg, self.asof + pd.Timedelta(days=1); f = self.features(day)
        f["risk"] = self.model.predict_proba(f[FEATURES])[:, 1]
        info = self.data.sort_values("date").groupby("customer").agg(owner=("account_owner", "last"), type=("ctype", "last"))
        f = f.join(info); f["owner"] = f.owner.fillna("Unassigned")
        o = self.data[(self.data.kind == "Invoice") & (self.data.closed.isna() | (self.data.closed > self.asof))].assign(days_late=lambda x: (self.asof - x.due).dt.days)
        self.open_invoices = o
        f["open"] = o.groupby("customer").net.sum().reindex(f.index).fillna(0)
        f["overdue"] = o[o.days_late > c["overdue_grace_days"]].groupby("customer").net.sum().reindex(f.index).fillna(0)
        self.overdue_total = float(o[o.days_late > c["overdue_grace_days"]].net.sum())
        f["stage"] = np.where(f.days_since >= c["horizon_days"], "Silent", "Slipping")
        f["candidate"] = self._candidates(f); f["at_stake"] = f.risk * f.annual_sales
        f["action"] = np.where(f.owner == "Unassigned", "Assign an owner, then call", np.where(f.overdue >= c["overdue_min_amount"], "Collect first, then sell", "Call this week"))
        f["why"] = [f"{int(a)} days since last invoice, usual gap {g:.0f} days" + (f"; sales down {1 - r / b:.0%}" if b > 0 and b * .02 < r < b * .7 else "") for a, g, r, b in zip(f.days_since, f.usual_gap, f.recent, f.before)]
        self.customers = f.sort_values("at_stake", ascending=False).rename_axis("customer").reset_index()
        self.call_list = self.customers[self.customers.candidate].head(c["calls_per_month"]).reset_index(drop=True)
        return self

    # ------------------------------------------------------------------ 5. forecast
    @staticmethod
    def _fc_models():
        from statsmodels.tsa.holtwinters import ExponentialSmoothing
        from statsmodels.tsa.statespace.sarimax import SARIMAX
        def naive(y, h): return np.array([y.iloc[-12 + i % 12] for i in range(h)])
        def grow(y, h):
            g = y.iloc[-12:].sum() / y.iloc[-24:-12].sum(); return naive(y, h) * np.array([g ** (1 + i // 12) for i in range(h)])
        def hw(y, h):
            with warnings.catch_warnings(): warnings.simplefilter("ignore"); return _hw(y, h)
        def _hw(y, h): return ExponentialSmoothing(y, trend="add", damped_trend=True, seasonal="mul", seasonal_periods=12, initialization_method="estimated").fit().forecast(h).values
        def sarima(y, h):
            with warnings.catch_warnings(): warnings.simplefilter("ignore"); return _sarima(y, h)
        def _sarima(y, h): return np.exp(SARIMAX(np.log(y), order=(0, 1, 1), seasonal_order=(0, 1, 1, 12)).fit(disp=False).forecast(h).values)
        return {"Same month last year": naive, "Last year x growth": grow, "Holt-Winters": hw, "SARIMA": sarima}

    def _forecast(self, y, h):
        """Picks the model with the lowest walk-forward error on `y` only, then forecasts h months with a P10 to P90 range."""
        warnings.simplefilter("ignore"); rec = []
        if len(y) < 15: raise ValueError(f"{len(y)} closed months of history. The forecast needs at least 15.")
        need = {"Same month last year": 12}; start = 24 if len(y) >= 36 else 12        # every other model needs 24 months to learn a season
        tests = range(start, len(y) - 2)
        for k in tests:
            n = min(12, len(y) - k)
            for name, fn in self._fc_models().items():
                if k < need.get(name, 24) or sum(t >= need.get(name, 24) for t in tests) * 2 < len(tests): continue
                try: v = fn(y.iloc[:k], n)
                except Exception as err: self.log.append(f"{name} skipped at month {k}: {err}"); continue
                rec += [dict(model=name, origin=k, h=i + 1, f=a_, a=b_) for i, (a_, b_) in enumerate(zip(v, y.iloc[k:k + n]))]
        r = pd.DataFrame(rec); full = r.groupby("model").origin.nunique(); r = r[r.model.isin(full[full == full.max()].index)] if len(y) >= 36 else r    # compare on the same tests
        r = r.reset_index(drop=True); board = r.groupby("model").apply(lambda g: pd.Series({"Monthly error": (g.f - g.a).abs().sum() / g.a.sum(), "Bias": (g.f - g.a).sum() / g.a.sum()})).sort_values("Monthly error")
        best = board.index[0]; q = (r[r.model == best].a / r[r.model == best].f).quantile([.1, .9]).values
        f = self._fc_models()[best](y, h); idx = pd.date_range(y.index[-1] + pd.offsets.MonthBegin(1), periods=h, freq="MS")
        return best, board, pd.DataFrame({"Forecast": f, "P10": f * q[0], "P90": f * q[1]}, index=idx)

    def forecast(self):
        y = self.data.set_index("date").net.resample("MS").sum(); self.monthly = y
        last = self.asof.to_period("M").to_timestamp()
        if (last + pd.offsets.MonthEnd(0) - self.asof).days > 3: last -= pd.offsets.MonthBegin(1)      # month in progress: left out of the forecast
        y = y[:last]; self.monthly = y; yr = last.year
        self.fc_year = yr; past = y[: f"{yr - 1}-12"]
        self.best_a, self.board_a, self.fc_a = self._forecast(past, 12)                        # the year asked for, as seen from last December
        act = y[f"{yr}-01":]; f = self.fc_a.Forecast[act.index]
        self.fc_check = dict(months=len(act), actual=round(act.sum()), forecast=round(f.sum()), gap_pct=round(float(f.sum() / act.sum() - 1), 4), monthly_error=round(float((f - act).abs().sum() / act.sum()), 4), full_year_forecast=round(self.fc_a.Forecast.sum()))
        h = 12 + (12 - last.month); self.best_b, self.board_b, b = self._forecast(y, h)         # the year ahead, with everything known today
        self.fc_b_all, self.fc_b = b, b[f"{yr + 1}-01":]
        self.year_estimate = round(act.sum() + b[: f"{yr}-12"].Forecast.sum()); self.next_year = round(self.fc_b.Forecast.sum())
        inv = self.data; a, b0 = self.asof - pd.DateOffset(months=12), self.asof - pd.DateOffset(months=24)
        now, was = [inv[(inv.date > lo) & (inv.date <= hi)].groupby("customer").net.sum() for lo, hi in ((a, self.asof), (b0, a))]
        top = now.idxmax(); self.concentration = dict(top_customer=top, top_share=round(float(now[top] / now.sum()), 3), growth_total=round(float(now.sum() / was.sum() - 1), 3),
                                                      growth_without_top=round(float((now.sum() - now[top]) / (was.sum() - was.get(top, 0)) - 1), 3))
        return self

    # ------------------------------------------------------------------ 6. outputs
    def value_at_stake(self, calls, win_back, min_value=0):
        """What the app sliders change. win_back is an ASSUMPTION until a pilot measures it."""
        t = self.customers[self.customers.candidate & (self.customers.annual_sales >= min_value)].head(int(calls))
        return t, float(t.at_stake.sum()), float(t.at_stake.sum() * win_back)

    def masked(self):
        """What may be sent to an AI model: codes instead of names, rounded amounts. The key stays on the user's side."""
        code = {n: f"C{i:03d}" for i, n in enumerate(sorted(self.data.customer.unique()), 1)}
        sm = {n: f"S{i:02d}" for i, n in enumerate(sorted(set(self.customers.owner) - {"Unassigned"}), 1)} | {"Unassigned": "Unassigned"}
        t = self.call_list; self.code_key = pd.DataFrame([(v, k) for k, v in {**code, **{k: v for k, v in sm.items() if k != v}}.items()], columns=["Code", "Name"])
        return dict(company="Client A", as_of=str(self.asof.date()), goals=self.cfg.get("goals", ""), currency=self.cfg["currency"],
                    call_list=[dict(rank=i + 1, customer=code[r.customer], owner=sm[r.owner], risk=round(r.risk, 2), sales_12m=int(round(r.annual_sales, -1)), at_stake=int(round(r.at_stake, -1)),
                                    overdue=int(round(r.overdue, -1)), action=r.action, why=r.why) for i, r in enumerate(t.itertuples())],
                    risk_facts=self.risk_facts, model=self.model_name, model_table=self.model_table.astype(object).where(self.model_table.notna(), None).to_dict("records"), list_test=self.list_table.round(3).to_dict("records"), calibration=self.calibration.to_dict("records"),
                    forecast_check=self.fc_check, year_estimate=self.year_estimate, next_year=self.next_year, forecast_model=self.best_b, forecast_error=round(float(self.board_b["Monthly error"].iloc[0]), 3), next_year_range=[int(round(self.fc_b.P10.sum(), -3)), int(round(self.fc_b.P90.sum(), -3))],
                    concentration={**self.concentration, "top_customer": code[self.concentration["top_customer"]]}, overdue_total=int(round(self.overdue_total, -2)), candidates=int(self.customers.candidate.sum()),
                    data_quality={k: v for k, v in self.clean_stats.items()}, tie_out=None if self.tie is None else self.tie.Status.value_counts().to_dict())

    def export(self, folder="output"):
        o = Path(folder); o.mkdir(exist_ok=True, parents=True); yr = self.fc_year
        hist = self.monthly[: f"{yr - 1}-12"]
        one = pd.concat([pd.DataFrame({"Date": hist.index, "Type": "Actual", "Amount": hist.values.round(2)}), pd.DataFrame({"Date": self.fc_a.index, "Type": "Forecast", "Amount": self.fc_a.Forecast.values.round(2)})])
        chk = self.fc_a.join(self.monthly.rename("Actual")).rename_axis("Date").reset_index().round(0)
        with pd.ExcelWriter(o / f"forecast_results_{yr}.xlsx", datetime_format="yyyy-mm-dd") as xw:
            one.to_excel(xw, sheet_name="Forecast table", index=False); chk.to_excel(xw, sheet_name=f"{yr} forecast vs actual", index=False)
            self.fc_b_all.rename_axis("Date").reset_index().round(0).to_excel(xw, sheet_name=f"Outlook {yr + 1}", index=False)
            self.board_a.join(self.board_b, lsuffix=f" (to Dec {yr - 1})", rsuffix=" (to today)").round(3).reset_index().to_excel(xw, sheet_name="Model comparison", index=False)
        cols = {"customer": "Customer", "owner": "Owner", "stage": "Stage", "action": "Action", "risk": "Risk of silence", "annual_sales": "Sales, last 12 months", "at_stake": "Yearly sales at stake", "overdue": "Overdue 30+ days", "why": "Why"}
        self.masked()
        with pd.ExcelWriter(o / "monthly_call_list.xlsx") as xw:
            self.call_list[list(cols)].rename(columns=cols).round(2).to_excel(xw, sheet_name="Call list", index=False)
            self.customers[list(cols)].rename(columns=cols).round(2).to_excel(xw, sheet_name="All active customers", index=False)
            self.diagnosis.to_excel(xw, sheet_name="Data diagnosis", index=False); self.quarantine.astype(str).to_excel(xw, sheet_name="Quarantine", index=False)
            if self.tie is not None: self.tie.rename_axis("Month").reset_index().astype({"Month": str}).to_excel(xw, sheet_name="GL tie-out", index=False)
        for s in o.glob("*.xlsx"):
            from openpyxl import load_workbook
            from openpyxl.styles import Font, PatternFill
            wb = load_workbook(s)
            for ws in wb:
                ws.freeze_panes = "A2"
                for cell in ws[1]: cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1B2A4E")
                for col in ws.columns:
                    ws.column_dimensions[col[0].column_letter].width = min(60, max(len(str(x.value)[:60]) if x.value is not None else 0 for x in col[:60]) + 3)
                    head = str(col[0].value)
                    for x in col[1:]:
                        if isinstance(x.value, float): x.number_format = "0%" if head.startswith(("Risk", "Monthly error", "Bias")) else "#,##0"
            wb.save(s)
        (o / "agent_input_masked.json").write_text(json.dumps(self.masked(), indent=1, default=str), encoding="utf-8")
        self.data.to_csv(o / "clean_sales.csv", index=False)
        return self

    def run(self, path):
        for name, fn in [("load", lambda: self.load(path)), ("diagnose", self.diagnose), ("clean", self.clean), ("tie_out", self.tie_out), ("risk", self.risk), ("score", self.score), ("forecast", self.forecast)]:
            t = time.perf_counter(); fn(); self.timing[name] = round(time.perf_counter() - t, 2)
        return self


if __name__ == "__main__":
    src = sys.argv[1] if len(sys.argv) > 1 else "data/velmont_erp_export.xlsx"
    p = SalesPipeline(sys.argv[2] if len(sys.argv) > 2 else "client_config.json").run(src).export()
    print(p.call_list[["customer", "owner", "action", "risk", "at_stake"]].round(2).to_string()); print("Seconds:", p.timing)
