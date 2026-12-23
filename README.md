# Customer Call List

**Live app:** [Open the app](https://velmont-customer-call-list-ksbnt2mpb4idt2ixnvsr5o.streamlit.app/)

**Notebook:** [Open in Google Colab](https://colab.research.google.com/drive/13AUPnNYcCOOsbPNG7U_ZxfSdQwD4Jzfg?usp=sharing)

**Decision memo:** [Read the memo](https://claude.ai/artifact/AVJjSHCtvztsj4suCRA5sV)

**Video:** coming

**Which 10 customers do we call this month, who calls, and how much is at stake?**

One messy ERP export in, one decision out. AI Finance Club, Week 6 Capstone, Mastery level, by Didier Sloukgi.

> Velmont Supply is a fictional company. All data is simulated. No real company, customer or person appears here.

## Result
- 10 customers to call, $143,700 of yearly sales at stake (risk × sales of the last 12 months).
- In 12 test months, the list reached 60% of the sales going silent, against 38% for "call whoever has been silent longest".
- 13,215 raw rows cleaned to 13,001 documents. 43 of 47 months match the ledger. The other 4 are explained by 4 documents with no readable amount.

## Where each requirement is
| Requirement | Where |
|---|---|
| Complex problem | Notebook introduction, decision memo |
| Cleaning logic before code | Notebook section 3 |
| Python runs in Colab | `Capstone_Customer_Call_List.ipynb` |
| Diagnosis of structural anomalies | Notebook section 5 |
| Reusable pipeline | `cockpit_pipeline.py` (class), `client_config.json` (settings) |
| Business driven exploration | Notebook section 7 |
| Accuracy against interpretability | Notebook section 8 |
| 12 month forecast and Excel export | Notebook section 10, `output/forecast_results_2026.xlsx` |
| Interactive application | `app.py` (Streamlit) |
| Stakeholder dashboard, standalone HTML | `cfo_dashboard.html`, for the Head of Sales |
| Scalability | Notebook section 14 |
| Security and personal information | Notebook section 12 |
| Agents: Analyst, Skeptic, CFO | Claude Skill and decision memo |

## Run it
**Colab:** open the notebook, Runtime, Run all, choose `data/velmont_erp_export.xlsx`.

**App on your computer:** `pip install -r requirements.txt` then `streamlit run app.py`.

**Next month:** replace the export. **Another client:** change `client_config.json`. Do not upload real client data to a public app.

`generate_velmont_data.py` shows how the fictional data and its defects were created.
