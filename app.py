"""Customer Call List: interactive app.  Run:  streamlit run app.py"""
import io, tempfile
from pathlib import Path
import pandas as pd, streamlit as st
from build_dashboard import build_dashboard, fig_forecast, fig_proof, fig_stake
from cockpit_pipeline import SalesPipeline

HERE = Path(__file__).parent
st.set_page_config(page_title="Customer Call List", page_icon="📞", layout="wide")
st.markdown("""<style>.block-container{padding-top:2.6rem;max-width:1240px}h1,h2,h3{font-family:Cambria,Georgia,serif!important;color:#1B2A4E}
[data-testid=stMetric]{background:#fff;border:1px solid #E3DCCB;border-left:4px solid #C9A961;border-radius:12px;padding:14px 16px}[data-testid=stMetricValue]{font-family:Cambria,Georgia,serif;color:#1B2A4E}</style>""", unsafe_allow_html=True)


@st.cache_resource(show_spinner="Reading, cleaning and testing. About 15 seconds.")
def load(data: bytes | None):
    if data is None: return SalesPipeline(str(HERE / "client_config.json")).run(str(HERE / "data" / "velmont_erp_export.xlsx"))
    with tempfile.NamedTemporaryFile(suffix=".xlsx") as f:
        f.write(data); f.flush()
        return SalesPipeline(str(HERE / "client_config.json"), as_of=None, fictional=False, company="Uploaded file").run(f.name)


with st.sidebar:
    st.header("Assumptions")
    calls = st.slider("Calls per month", 3, 30, 10)
    win = st.slider("Customers won back (assumption)", 0, 100, 25, 5, format="%d%%", help="Nobody knows this rate until a pilot measures it.") / 100
    floor = st.slider("Smallest customer to call: sales in the last 12 months", 0, 50000, 0, 1000, format="$%d")
    st.header("What if")
    growth = st.slider("Sales against the outlook", -30, 30, 0, 5, format="%d%%") / 100
    lose = st.checkbox("We lose the largest customer")
    st.header("New month")
    up = st.file_uploader("ERP export (.xlsx)", type="xlsx", help="Same layout as the sample file.")
    st.caption("Public demo with fictional data. Do not upload real client data here: run the app on your own computer instead.")

try: p = load(up.getvalue() if up else None)
except Exception as err:
    st.error(f"This file could not be read. {err}"); st.stop()

t, stake, won = p.value_at_stake(calls, win, floor)
st.caption(f"{p.cfg['company']} · data to {p.asof:%b} {p.asof.day}, {p.asof.year}" + (" · fictional data" if p.cfg.get("fictional") else ""))
st.title(f"{len(t)} customers to call, \\${stake:,.0f} of yearly sales at stake")
a, b, c, d = st.columns(4)
a.metric("Yearly sales at stake", f"${stake:,.0f}"); b.metric(f"Kept if {win:.0%} are won back", f"${won:,.0f}")
c.metric("On the list with no owner", int((t.owner == "Unassigned").sum())); d.metric("Overdue 30+ days", f"${p.overdue_total:,.0f}")

t1, t2, t3, t4 = st.tabs(["Who to call", "Why trust it", "Sales forecast", "Data quality"])
with t1:
    owners = st.multiselect("Owner", sorted(t.owner.unique()), placeholder="All owners"); v = t[t.owner.isin(owners)] if owners else t
    st.dataframe(v[["customer", "owner", "action", "risk", "annual_sales", "at_stake", "overdue", "why"]].round({"risk": 2, "annual_sales": 0, "at_stake": 0, "overdue": 0}), hide_index=True, width="stretch", column_config={
        "customer": "Customer", "owner": "Owner", "action": "Action", "risk": st.column_config.ProgressColumn("Risk", format="percent", min_value=0, max_value=1), "annual_sales": st.column_config.NumberColumn("Sales, 12 months ($)", format="localized"),
        "at_stake": st.column_config.NumberColumn("At stake ($)", format="localized"), "overdue": st.column_config.NumberColumn("Overdue 30+ days ($)", format="localized"), "why": st.column_config.TextColumn("Why", width="large")})
    if len(v): st.plotly_chart(fig_stake(v), width="stretch", config=dict(displayModeBar=False))
    x, y = st.columns(2)
    x.download_button("Download this list (CSV)", v.drop(columns=["last", "first"]).to_csv(index=False).encode("utf-8-sig"), "call_list.csv", width="stretch")
    y.download_button("Download the one page dashboard", build_dashboard(p, None), "cfo_dashboard.html", "text/html", width="stretch")
with t2:
    f = p.risk_facts; st.subheader(f"Tested on {f['test_months']} past months, each time without seeing the future")
    st.write(f"In an average month, {f['silent_per_month']:.0f} of {f['customers_scored']:.0f} active customers bought nothing in the next {f['horizon_days']} days. The question: with 10 calls, how much of those sales do we reach?")
    st.plotly_chart(fig_proof(p.list_table), width="stretch", config=dict(displayModeBar=False))
    x, y = st.columns(2)
    x.markdown(f"**Model choice: {p.model_name}**"); x.dataframe(p.model_table, hide_index=True, width="stretch"); x.caption("AUC: 0.5 is chance, 1.0 is perfect. XGBoost is used only if it catches at least 5 points more silent sales, because a salesman must be able to understand the reason for a call.")
    y.markdown("**Does a 60% risk mean 6 out of 10?**"); y.dataframe(p.calibration, hide_index=True, width="stretch"); y.caption(f"{f['came_back_share']:.0%} of silent customers came back without this list. They are false alarms.")
with t3:
    base = p.fc_b.Forecast.sum(); k = (1 + growth) * (1 - (p.concentration["top_share"] if lose else 0))
    x, y, z = st.columns(3); x.metric(f"{p.fc_year} estimate", f"${p.year_estimate / 1e6:.2f}M"); y.metric(f"{p.fc_year + 1}, your scenario", f"${base * k / 1e6:.2f}M", f"{k - 1:+.0%} vs outlook" if abs(k - 1) > .001 else None); z.metric("Low case", f"${p.fc_b.P10.sum() * k / 1e6:.2f}M")
    st.plotly_chart(fig_forecast(p, k), width="stretch", config=dict(displayModeBar=False)); g = p.fc_check
    st.info(f"Honesty check: the {p.fc_year} forecast made with data to Dec {p.fc_year - 1} was {abs(g['gap_pct']):.0%} {'below' if g['gap_pct'] < 0 else 'above'} actual over {g['months']} months. Largest customer: {p.concentration['top_share']:.0%} of sales.")
with t4:
    s = p.clean_stats; st.subheader(f"{s['raw_rows']:,} raw rows, {s['clean_rows']:,} clean documents")
    st.dataframe(p.diagnosis, hide_index=True, width="stretch", height=495)
    if p.tie is not None:
        n = p.tie.Status.value_counts(); st.markdown(f"**Tie-out to the general ledger:** {n.get('OK', 0)} of {len(p.tie)} months match. {n.get('Explained by quarantine', 0)} have a gap explained by documents whose amount could not be recovered. {n.get('CHECK', 0)} unexplained.")
        st.dataframe(p.tie[p.tie.Status != "OK"].rename_axis("Month").reset_index().astype({"Month": str}), hide_index=True, width="stretch")
    if p.unknown_customers: st.warning(f"{len(p.unknown_customers)} customers are not in the customer list: {', '.join(p.unknown_customers[:8])}")
