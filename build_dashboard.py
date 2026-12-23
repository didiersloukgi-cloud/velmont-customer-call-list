"""One page HTML summary for the Head of Sales. Works offline in any browser."""
import html
from pathlib import Path
import plotly.graph_objects as go

NAVY, GOLD, PALE, IVORY, INK, GREY, LINE, SAGE, TERRA = "#1B2A4E", "#C9A961", "#E4D5AE", "#F5F1E8", "#23262D", "#6B6E76", "#E3DCCB", "#5E8C5A", "#B85042"
FONT = "Segoe UI, Calibri, Arial, sans-serif"


def style(fig, h=330):
    fig.update_layout(height=h, margin=dict(l=10, r=20, t=10, b=10), paper_bgcolor="white", plot_bgcolor="white", font=dict(family=FONT, size=13, color=INK),
                      legend=dict(orientation="h", y=1.12, x=0), hoverlabel=dict(bgcolor="white"))
    fig.update_xaxes(showgrid=False, linecolor=LINE, automargin=True); fig.update_yaxes(gridcolor="#EFEAE0", zeroline=False, automargin=True)
    return fig


def fig_stake(t):
    t = t.iloc[::-1]
    f = go.Figure(go.Bar(x=t.at_stake, y=t.customer, orientation="h", marker=dict(color=NAVY, cornerradius=4), width=.6, text=[f"${v:,.0f}" for v in t.at_stake], textposition="outside", cliponaxis=False,
                         customdata=t[["owner", "risk", "annual_sales"]].values, hovertemplate="<b>%{y}</b><br>Owner: %{customdata[0]}<br>Risk: %{customdata[1]:.0%}<br>Sales, last 12 months: $%{customdata[2]:,.0f}<br>At stake: $%{x:,.0f}<extra></extra>"))
    f.update_yaxes(showgrid=False); f.update_xaxes(visible=False, range=[0, max(t.at_stake.max() * 1.2, 1)])
    style(f, 60 + 32 * max(len(t), 3)); f.update_yaxes(showgrid=False)
    return f


def fig_proof(lt):
    t = lt; c = [GOLD if m.startswith("Risk x") else "#B9BDC9" for m in t.Method]
    f = go.Figure(go.Bar(x=t["Silent sales caught"], y=t.Method, orientation="h", marker=dict(color=c, cornerradius=4), width=.55, text=[f"{v:.0%}" for v in t["Silent sales caught"]], textposition="outside", cliponaxis=False,
                         customdata=t[["Went silent"]].values, hovertemplate="<b>%{y}</b><br>Silent sales caught: %{x:.0%}<br>Customers who really went silent: %{customdata[0]:.0%}<extra></extra>"))
    f.update_xaxes(visible=False, range=[0, 1]); style(f, 250); f.update_yaxes(showgrid=False)
    return f


def fig_forecast(p, factor=1.0):
    y, b, a = p.monthly, p.fc_b_all * factor, p.fc_a
    f = go.Figure()
    f.add_scatter(x=list(b.index) + list(b.index[::-1]), y=list(b.P90) + list(b.P10[::-1]), fill="toself", fillcolor="rgba(201,169,97,.22)", line=dict(width=0), name="Low to high case", hoverinfo="skip")
    f.add_scatter(x=y.index, y=y.values, mode="lines", line=dict(color=NAVY, width=2.4), name="Actual", hovertemplate="%{x|%b %Y}: $%{y:,.0f}<extra>Actual</extra>")
    f.add_scatter(x=a.index, y=a.Forecast, mode="lines", line=dict(color=TERRA, width=2, dash="dot"), name=f"{p.fc_year} forecast made in Dec {p.fc_year - 1}", hovertemplate="%{x|%b %Y}: $%{y:,.0f}<extra>Old forecast</extra>")
    f.add_scatter(x=b.index, y=b.Forecast, mode="lines", line=dict(color="#9A7A2E", width=2.4), name=f"Outlook to Dec {p.fc_year + 1}", hovertemplate="%{x|%b %Y}: $%{y:,.0f}<extra>Outlook</extra>")
    f.update_yaxes(tickformat="$~s", rangemode="tozero"); f.update_layout(hovermode="x unified")
    return style(f, 370)


def build_dashboard(p, path="cfo_dashboard.html"):
    t, stake, _ = p.value_at_stake(p.cfg["calls_per_month"], 0); allc = p.customers[p.customers.candidate]; e = html.escape
    lt = p.list_table.set_index("Method")["Silent sales caught"]; mine, rule = lt.iloc[-1], lt.iloc[0]; c = p.fc_check; k = p.concentration
    cap = f"{p.asof:%B} {p.asof.day}, {p.asof.year}"; low, high = p.fc_b.P10.sum(), p.fc_b.P90.sum()
    col = {"Call this week": "good", "Collect first, then sell": "bad", "Assign an owner, then call": "watch"}
    rows = "".join(f'<tr data-o="{e(r.owner)}"><td class="n">{i}</td><td><b>{e(r.customer)}</b><small>{e(r.why)}</small></td><td>{e(r.owner)}</td><td class="n">{r.risk:.0%}</td><td class="n">${r.annual_sales:,.0f}</td><td class="n"><b>${r.at_stake:,.0f}</b></td><td class="n">{f"${r.overdue:,.0f}" if r.overdue else ""}</td><td><span class="b {col[r.action]}">{e(r.action)}</span></td></tr>' for i, r in enumerate(t.itertuples(), 1))
    owners = "".join(f"<option>{e(o)}</option>" for o in sorted(t.owner.unique()))
    kpis = [("Yearly sales at stake", f"${stake:,.0f}", f"{len(t)} customers to call this month", "bad"), ("With no owner", f"{int((allc.owner == 'Unassigned').sum())}", "late or falling customers nobody owns", "watch"),
            ("Overdue 30+ days", f"${p.overdue_total:,.0f}", "all customers, before tax", "bad"), ("Caught by this list in testing", f"{mine:.0%}", f"of silent sales, against {rule:.0%} for the simple rule", "good")]
    cards = "".join(f'<div class="k {s}"><span>{a}</span><b>{b}</b><small>{d}</small></div>' for a, b, d, s in kpis)
    js = lambda f, lib=False: f.to_html(full_html=False, include_plotlyjs=lib, config=dict(displayModeBar=False, responsive=True))
    note = "Fictional company and data. " if p.cfg.get("fictional") else ""
    page = f"""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{e(p.cfg['company'])}: customer call list</title><style>
*{{box-sizing:border-box}}body{{margin:0;background:{IVORY};color:{INK};font:15px/1.5 {FONT}}}header{{background:{NAVY};color:#fff;padding:26px 0}}.w{{max-width:1160px;margin:auto;padding:0 22px}}
.e{{color:{GOLD};letter-spacing:.14em;text-transform:uppercase;font-size:12px;font-weight:600}}h1{{font:600 30px/1.2 Cambria,Georgia,serif;margin:6px 0}}header p{{margin:0;color:{PALE}}}h2{{font:600 20px Cambria,Georgia,serif;color:{NAVY};margin:0}}
.g{{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin:20px 0}}.k,.c{{background:#fff;border:1px solid {LINE};border-radius:12px;padding:16px 18px}}.k{{border-left:4px solid {SAGE}}}.k.bad{{border-left-color:{TERRA}}}.k.watch{{border-left-color:#C98A1A}}
.k span{{font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:{GREY}}}.k b{{display:block;font:600 28px Cambria,Georgia,serif;color:{NAVY}}}small{{color:{GREY};display:block;font-size:13px}}.c{{margin-bottom:16px}}.h{{display:flex;justify-content:space-between;gap:16px;align-items:flex-start;margin-bottom:10px}}
.t{{overflow-x:auto}}table{{border-collapse:collapse;width:100%;min-width:820px}}th{{text-align:left;font-size:12px;color:{GREY};border-bottom:2px solid {LINE};padding:8px}}td{{padding:9px 8px;border-bottom:1px solid #F0EBDF;vertical-align:top}}.n{{text-align:right;font-variant-numeric:tabular-nums}}
.b{{display:inline-block;border-radius:20px;padding:2px 10px;font-size:13px;font-weight:600;white-space:nowrap}}.good{{}}.b.good{{background:#DCEBD8;color:#2E5B2B}}.b.bad{{background:#F5DDD8;color:#8C2F24}}.b.watch{{background:#FBEBCB;color:#7A5000}}select{{font:inherit;padding:6px 10px;border:1px solid {LINE};border-radius:8px;background:#fff}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.note{{background:#FBEBCB;border-radius:12px;padding:14px 18px;margin-bottom:28px}}@media(max-width:820px){{.g{{grid-template-columns:1fr 1fr}}.two{{grid-template-columns:1fr}}h1{{font-size:24px}}}}</style></head><body>
<header><div class="w"><div class="e">{e(p.cfg['company'])} · Head of Sales</div><h1>{len(t)} customers to call this month, ${stake:,.0f} of yearly sales at stake</h1><p>Data to {cap}. {note}</p></div></header><main class="w"><div class="g">{cards}</div>
<div class="c"><div class="h"><div><h2>Who to call, and who calls</h2><small>Late against their own buying rhythm, or falling. Ranked by risk × sales of the last 12 months.</small></div><label>Owner <select id="o"><option value="">All</option>{owners}</select></label></div>
<div class="t"><table><thead><tr><th class="n">#</th><th>Customer</th><th>Owner</th><th class="n">Risk</th><th class="n">Sales, 12 months</th><th class="n">At stake</th><th class="n">Overdue 30+ days</th><th>Action</th></tr></thead><tbody id="b">{rows}</tbody></table></div></div>
<div class="two"><div class="c"><h2>Where the money is</h2><small>Yearly sales at stake by customer</small>{js(fig_stake(t), True)}</div><div class="c"><h2>Why trust this list</h2><small>Share of silent sales caught with 10 calls a month, tested on {p.risk_facts['test_months']} past months</small>{js(fig_proof(p.list_table))}</div></div>
<div class="c"><h2>Context: total sales forecast</h2><small>The {p.fc_year} forecast made with data to Dec {p.fc_year - 1} came in {abs(c['gap_pct']):.0%} {'below' if c['gap_pct'] < 0 else 'above'} actual over {c['months']} months. {p.fc_year + 1} outlook: ${p.next_year / 1e6:.2f}M, low case ${low / 1e6:.2f}M, high case ${high / 1e6:.2f}M. {p.fc_year} estimate: ${p.year_estimate / 1e6:.2f}M. The outlook assumes recent growth continues, so plan spending on the low case.</small>{js(fig_forecast(p))}</div>
<div class="note"><b>Read with care.</b> This measures sales, not profit. "At stake" is risk × last 12 months of sales, not a promise of recovery. In testing, {p.risk_facts['came_back_share']:.0%} of silent customers came back without this list. One customer is {k['top_share']:.0%} of sales; without it, growth is {k['growth_without_top']:.0%}, not {k['growth_total']:.0%}.</div></main>
<script>document.getElementById('o').onchange=function(){{var v=this.value;document.querySelectorAll('#b tr').forEach(function(r){{r.style.display=!v||r.dataset.o===v?'':'none'}})}}</script></body></html>"""
    if path: Path(path).write_text(page, encoding="utf-8")
    return page
