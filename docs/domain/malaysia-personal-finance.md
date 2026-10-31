# Finsight — Malaysian Personal Finance Domain Reference

| | |
|---|---|
| Version | 0.3 (final G0 clarifications: unresolved funds stay on balance sheet; payslip-to-deposit linking keeps cash; optional statement checks; SKBBK participation; card forecast de-duplication) |
| Review date | 2026-10-31 |
| Next review | Before each Phase G1 that uses the rule; and every January (Budget / new YA) |
| Purpose | Business-rule basis for SRS v0.3. **Not tax or financial advice.** |

## How to use this document

- **Every rate, threshold and table here is data, not code.** It is loaded into the effective-dated rules store (`FR-STAT`) with `effective_from`, `effective_to`, `source_url`, `reviewed_on`.
- **Confidence labels:**
  - **[O] Official:** an official source was reached or cited in official search results.
  - **[S] Secondary:** reputable secondary source; official page unreachable during review (KWSP and some HASiL pages returned 403/404). **Verify against the official PDF before encoding.**
  - **[P] Provider term:** a commercial term that changes often. Use the user's own agreement/statement as the authority.
- When the app can't compute a statutory figure exactly (missing table, missing personal info), it **uses the actual payslip amount** or shows the figure as **Estimate**.

---

## 1. Payroll structure

| Concept | Rule | Label | Source |
|---|---|---|---|
| Gross earnings | Basic + fixed allowances + variable allowances + OT + bonus + commission + arrears + other earnings | — | Payroll practice |
| Employee statutory deductions | EPF (employee), SOCSO (employee), EIS (employee), PCB/MTD, zakat (if via payroll) | — | — |
| Other deductions | Salary advance / loan recovery, cooperative, insurance, unpaid leave, etc. | — | — |
| Net pay | Gross − employee deductions (± non-cash benefits, reimbursements paid through payroll, adjustments) | — | — |
| Employer contributions | EPF (employer), SOCSO (employer), EIS (employer), HRD Corp levy (employer-only, usually not on payslip) | [S] | — |
| Payment timing | Wages paid **no later than the 7th day after the wage period ends** (Employment Act 1955 s19(1)). Use this as the window for payday detection. | [O] | [Akta Kerja 1955 (JTKSM)](https://jtksm.mohr.gov.my/sites/default/files/2023-11/Akta%20Kerja%201955%20(Akta%20265).pdf) |

**Business rules**
- **BR-PAY-01:** Employer contributions are **never** spendable salary, cash or earned take-home income. If EPF tracking is on, they are shown only as retirement-asset growth.
- **BR-PAY-02:** Claims/reimbursements paid through payroll are **reimbursement**, not earned income (consistent with FR-SHARE).
- **BR-PAY-03:** Benefits-in-kind and non-cash items appear on the payslip but are not cash. Exclude them from net-pay reconciliation where the payslip shows them separately.
- **BR-PAY-04:** Payslip = evidence of gross and deductions. Bank deposit = evidence of cash received. Link them, and never count salary twice.
- **BR-PAY-05 (late payslip):** When a payslip is linked to an already-posted, statement-reconciled salary deposit, **the deposit's cash line is preserved untouched**. The correction is a **non-cash reclassification journal**: Dr `Income:Salary:Unverified-Net` (net) + Dr employee EPF asset + Dr statutory/tax/zakat expenses + Dr liability reductions = Cr `Income:Salary:<components>` (gross). The correction journal contains **zero cash/bank lines**. The original entry is never reversed in full (a full reversal would remove the cash movement). Bank balance and statement reconciliation are identical before and after. `Receivable:Salary-Due` is used only when the payslip arrives **before** the deposit.

## 2. EPF / KWSP

| Item | Value | Effective | Label | Source |
|---|---|---|---|---|
| Employee rate, Malaysian < 60 | 11% | current | [S] | [KWSP](https://www.kwsp.gov.my/) (403 during review); [Swingvy](https://www.swingvy.com/blog-my/epf-contribution-rate-malaysia) |
| Employer rate, wages ≤ RM5,000 | 13% | current | [S] | same |
| Employer rate, wages > RM5,000 | 12% | current | [S] | same |
| Age 60–75 (Malaysian) | Employee 0%, employer 4% | current | [S] | [AJobThing](https://www.ajobthing.com/resources/blog/calculate-epf-percentage-employers-malaysia) |
| Foreign workers | 2% employee + 2% employer | from 1 Oct 2025 | [S] | [BrioHR](https://support.briohr.com/knowledge/epf-contribution-for-foreign-workers-in-malaysia-what-employers-need-to-know-effective-october-2025) |
| Calculation method | **Third Schedule wage bands up to RM20,000**; exact % above RM20,000. **Not** a plain percentage. | Third Schedule effective 1 Oct 2025 | [S] (official PDF located but not downloadable during review: [KWSP Jadual Ketiga 1 Okt 2025](https://www.kwsp.gov.my/documents/d/guest/jadual-ketiga-bm-1-okt-2025)) | [Talenox](https://www.talenox.com/blog/epf-socso-eis-pcb-complete-malaysian-payroll-compliance-outsourcing-guide) |
| Wages subject | Salary, bonus, commission, allowances (except travelling), arrears, unutilised-leave pay | — | [S] | [PayrollPanda](https://www.payrollpanda.my/help/payments-subject-to-epf-contribution/) |
| Not subject | Overtime, travelling allowance, gratuity, retirement/retrenchment benefits, service charge | — | [S] | same |
| Member accounts (< 55) | Akaun Persaraan 75% / Akaun Sejahtera 15% / Akaun Fleksibel 10% | from 11 May 2024 | [S] | [Malay Mail](https://www.malaymail.com/news/malaysia/2024/04/25/epf-confirms-account-3-named-fleksibel-which-lets-contributors-withdraw-anytime-starting-may-11/130746) |

**Business rules**
- **BR-EPF-01:** Use the payslip's EPF amounts as authoritative. Only compute EPF as a cross-check, using the Third Schedule table loaded for that date.
- **BR-EPF-02:** The employer rate tier depends on wages for the month. Bonus months can change the tier. *Bonus-month tier rule: verify with KWSP (OI-14).*
- **BR-EPF-03:** Employee EPF contributions are **always** retirement savings: a distinct non-liquid asset category (`Asset:Retirement:EPF`). They are **never** an ordinary expense, whether or not EPF balance tracking is enabled. Akaun Fleksibel is withdrawable, so show it as "accessible", never as "spendable cash".
- **BR-EPF-05:** When EPF balance tracking is **off**, contributions still post to `Asset:Retirement:EPF`, labelled "contributions only, balance unverified". The net worth headline shows them as a separate line ("Retirement (EPF, unverified)"), never inside liquid assets. When tracking is **on**, the balance is reconciled to EPF statements (dividends, withdrawals, account split).
- **BR-EPF-06:** Employer EPF contributions are recorded only when tracking is on (as non-cash `Income:Employer-Retirement-Contribution` → `Asset:Retirement:EPF`). They are excluded from every cash, spendable, take-home and income-for-affordability figure.
- **BR-EPF-04:** Voluntary contributions (self top-up, i-Saraan) count as savings transfers, not spending.

## 3. SOCSO / PERKESO, Lindung 24 Jam (SKBBK) and EIS

| Item | Value | Effective | Label | Source |
|---|---|---|---|---|
| Wage ceiling (Act 4 & Act 800) | RM6,000/month (was RM5,000) | from 1 Oct 2024 | [O] | [PERKESO rate of contribution](https://www.perkeso.gov.my/en/rate-of-contribution.html) |
| Act 4 contribution table | **65 wage bands** (RM30 … >RM6,000), fixed RM per band. Columns: employer share; employee **Invalidity**; employee **Non-Employment Injury (SKBBK)**; Category 2 (age ≥60: employer Employment Injury + employee SKBBK). At the top band: employer RM104.15, employee invalidity RM29.75, employee SKBBK RM44.65 (Cat 1). | table incl. SKBBK from 1 Jun 2026 | [O] | [PERKESO new contribution rate incl. SKBBK (PDF)](https://www.perkeso.gov.my/images/lindung/lindung-24-jam/NewContributionRateIncludingSKBBK.pdf) |
| SOCSO Category 1 (< 60) | ≈ employer 1.75%, employee 0.5% (invalidity), **but posted from the band table** | current | [O] | same |
| SOCSO Category 2 (≥ 60) | Employer Employment Injury only (≈1.25%); employee SKBBK only, if participating | current | [O] | same |
| **Lindung 24 Jam (SKBBK)** | Employee-paid, on wages up to the RM6,000 ceiling. Phase 1 **0.75%** (1 Jun 2026 – 31 May 2028); Phase 2 **1.00%** (1 Jun 2028 – 31 May 2031); Phase 3 **1.25%** (from 1 Jun 2031), *phases 2–3 subject to gazette*. **Voluntary for local workers from 8 Jul 2026** (opt-out via Portal Lindung Faedah); mandatory for foreign workers. Contributions 1 Jun – 8 Jul 2026 were mandatory and non-refundable. | 1 Jun 2026 / 8 Jul 2026 | [O] | [PERKESO FAQ Lindung 24 Jam (13 Jul 2026)](https://www.perkeso.gov.my/images/lindung/lindung-24-jam/130726-FAQ_LINDUNG_24_JAM.pdf) |
| EIS (Act 800), age 18–60 | ≈ employer 0.2%, employee 0.2%; max RM11.90 each at the ceiling; band table | from 1 Oct 2024 | [S] (Act 800 table not retrieved) | [Info-Tech](https://www.info-tech.com.my/blog/perkeso-socso-contribution-table-malaysia/) |

**Business rules**
- **BR-SOC-01:** Never compute SOCSO/SKBBK/EIS as `wage × %`. Use the loaded band table for the effective date, or the payslip amount.
- **BR-SOC-02:** SOCSO invalidity, SKBBK and EIS are **statutory social-insurance expense**, not savings.
- **BR-SOC-03:** SKBBK is a **separate payslip line** (`employee_skbbk`). Participation is effective-dated per income source, based on worker status:
  - **Foreign worker:** mandatory from 1 Jun 2026.
  - **Local/Malaysian worker:** mandatory 1 Jun – 7 Jul 2026, then **voluntary from 8 Jul 2026**. Status is `opted_in` / `opted_out` / `unknown`, default `unknown`.
- **BR-SOC-04:** **The payslip figure is the source of truth.** Finsight never adds an SKBBK deduction to a local worker's estimates or cross-checks unless the payslip shows one or the user marks "opted in".
  - Local worker, no SKBBK line after 8 Jul 2026 → no warning.
  - Local worker with an SKBBK line → accepted; participation inferred as `opted_in` (user can correct).
  - Foreign worker, no SKBBK line → warning "check with HR", payslip value still posted.

## 4. PCB / MTD vs final income tax

| Item | Value | Label | Source |
|---|---|---|---|
| PCB methods | Schedule of MTD, or **Computerised Calculation Method** (annual projection of income and reliefs) | [O] | [HASiL MTD spec 2026 (amendment)](https://www.hasil.gov.my/wp-content/uploads/spesifikasi-kaedah-pengiraan-berkomputer-pcb-2026.pdf) |
| 2026 spec | Main formula unchanged; allowable deduction items in TP1/TP3 updated for Budget 2026 | [S] | [HASiL PCB tables & data spec](https://www.hasil.gov.my/en/majikan/jadual-pcb-dan-spesifikasi-data/) |
| TP1 / TP3 | TP1 = employee claims reliefs via employer. TP3 = previous-employer income/PCB in the year. | [O] | [TP1 2026](https://www.hasil.gov.my/wp-content/uploads/bi-tp1-form-2026-1.pdf), [TP3 2026](https://www.hasil.gov.my/wp-content/uploads/bi-tp3-form-2026-1.pdf) |
| Small amounts | PCB (before/after zakat) < RM10 → RM0 | [S] | [Swingvy](https://www.swingvy.com/blog-my/my-pcb-monthly-tax-deduction-employer-guide) |
| PCB as final tax | Since YA2014, employees with **employment income only** and PCB deducted may opt not to file, **subject to conditions** | [O] | [HASiL FAQ](https://www.hasil.gov.my/en/individu/soalan-lazim-individu/) |
| Final liability | Determined by annual assessment (Form BE), not by PCB. The difference produces a refund or balance payable. | [O] | HASiL |

**Business rules**
- **BR-TAX-01:** PCB is income tax **withheld at source**. The app never says "your tax for the year = sum of PCB".
- **BR-TAX-01a (ledger):** PCB posts to `Expense:Income-Tax (withheld)` in the pay period, the best available estimate of tax incurred. It is **not** a standalone recoverable asset and never inflates net worth. A refund is recognised only when assessed or filed (`Receivable:Tax-Refund`, reducing tax expense). A balance payable is recognised when assessed (`Liability:Income-Tax-Payable`). An optional YTD "tax position" view (PCB vs estimated annual liability) is a memo estimate, never posted.
- **BR-TAX-02:** The app does **not** compute PCB for posting. It uses the payslip figure. An optional PCB estimate may appear, labelled **Estimate**, with inputs shown.
- **BR-TAX-03:** A year-end BE refund or payment is a separate cash event (tax refund = not salary income; tax paid = tax expense).

## 5. Individual income tax (resident)

**Rate schedule, YA2023–YA2025 [O]** ([HASiL tax rate](https://www.hasil.gov.my/en/individu/kadar-cukai/)):

| Chargeable income (RM) | Rate |
|---|---|
| 0 – 5,000 | 0% |
| 5,001 – 20,000 | 1% |
| 20,001 – 35,000 | 3% |
| 35,001 – 50,000 | 6% |
| 50,001 – 70,000 | 11% |
| 70,001 – 100,000 | 19% |
| 100,001 – 400,000 | 25% |
| 400,001 – 600,000 | 26% |
| 600,001 – 2,000,000 | 28% |
| > 2,000,000 | 30% |

- **YA2026 schedule: UNVERIFIED** ([PwC](https://www.pwc.com/my/en/publications/mtb/personal-income-tax.html) [S] says unchanged from YA2025). An automated search summary returned the obsolete YA2020–22 bands (8%/13%/21%/24%), which shows why secondary data is not loaded. FR-STAT keeps YA2026 as *not loaded*; tax estimates for YA2026 are disabled until confirmed from HASiL (OI-14).
- Rebate: RM400 if chargeable income ≤ RM35,000 [O].
- Reliefs (YA2025 examples) [O] ([HASiL reliefs](https://www.hasil.gov.my/en/individu/pelepasan-cukai/), [PR 7/2025](https://www.hasil.gov.my/wp-content/uploads/pr-7-2025.pdf)):
  - personal RM9,000
  - EPF/approved scheme up to RM4,000, plus life insurance/takaful up to RM3,000 (combined RM7,000 for most employees)
  - lifestyle RM2,500
  - additional sports RM1,000
  - …and others per YA. **Load the full list per YA from HASiL. Never hardcode it.**
- Dividend tax 2% on chargeable dividends > RM100,000 from YA2025 [S] — likely irrelevant for this user.

**Zakat**
- Zakat paid to an approved authority gives a **rebate against tax payable** (ringgit-for-ringgit, capped at the tax charged) — **not** a relief. Zakat via payroll also reduces PCB. [S/O — verify the s6A(3) ITA wording]

**Business rules**
- **BR-TAX-04:** Tax relief tracking is **user-tagged only** (receipt + relief category + YA). **Never infer eligibility** from merchant names.
- **BR-TAX-05:** Any tax projection is labelled an estimate and shows the relief inputs the user supplied.
- **BR-TAX-06:** Zakat counts as a separate category (religious obligation), shown with "tax rebate eligible: user-confirmed".

## 6. Credit cards — BNM Policy Document *Credit Card and Credit Card-i* (BNM/RH/PD 028-141, issued 19 Dec 2025) [O]

Source: [BNM PD Credit Card & Credit Card-i](https://www.bnm.gov.my/documents/20124/938039/credit_card_and_credit_card-i_PD.pdf). It takes effect on issuance; paras 27–28 from 1 Apr 2026; para 21.2 from 1 Jun 2026 (new products) / 1 Jan 2027 (existing); paras 44.3, 44.4, 45.1, 48, 50.2, 50.3(e), 50.4(f) from 1 Jan 2027 (para 4).

| Para | Rule |
|---|---|
| **13.1** | **Minimum monthly repayment = (a) at least 5% of the total amount outstanding + (b) the total contracted monthly instalments of any EPP and balance transfer plan (BTP) + (c) the contracted monthly term-loan instalment of any Automatic Balance Conversion (ABC).** (b) applies to EPP/BTP signed from 2 Oct 2019 (fn 6). |
| 13.3 | Grace period ≥ **4 calendar days** after the payment due date. |
| 13.4 / 13.5 | Conventional cards: payments are allocated to the highest-interest items first. Where cash advances are at 18% and retail is below 18%: cash advances → retail (incl. EPP/BTP instalments) → fees/charges. |
| 13.6 / 13.7 | Card-i: when the payment is at or below the minimum, ≤ 30% of it may go to profit/fee; any excess goes to the highest-rate items first. |
| 14.1–14.3 | **ABC:** a "vulnerable cardholder" (income ≤ RM5,000/month, consistent revolver for 12 months, average repayment ≤ 10% of outstanding) has the balance converted to a **3-year term loan at ≤ 13% p.a.** The converted amount stays within the card limit; the instalment must be paid in full as part of the minimum; early settlement has no penalty (card-i: rebate). 30-day cooling-off on the first conversion. |
| 17.1 | Tiers: **I** = minimum paid promptly 12 consecutive months; **II** = ≥ 10 of 12 months; **III** = others. |
| 18.1 | Retail finance-charge caps: Tier I 1.25%/mo (15% p.a.), Tier II 1.42%/mo (17%), Tier III 1.5%/mo (18%), on total outstanding balance. Cash advance cap 1.5%/mo (18%). No finance charge on finance charges carried forward from the previous statement (unless ABC is implemented). |
| 18.2 | No carried-forward balance → interest-free period ≥ **20 calendar days** from statement date on retail. |
| **20.2 / 20.4** | Late payment charge = **lower of 1% of outstanding balance or RM100**; any minimum ≤ **RM10**. Retail and cash advances only. |
| 20.3 / 20.6 | Late charges are not added to the balance for computing interest (card-i: not compounded). |
| 21.20 | Statement shows outstanding balance, minimum repayment, amounts credited/charged incl. interest and other charges, posting dates, a minimum-payment warning box, and an illustrative repayment example. |

Cash-advance **fee** (commonly 5% / min RM15) is an issuer term [P], not set in this PD.

**Business rules**
- **BR-CC-01:** Billing cycle: statement date → due date → +4-day grace. A purchase after the statement date falls into the next cycle. Track per card.
- **BR-CC-02:** Full payment by the due date (with no carried-forward balance) → no retail finance charge. Otherwise the charge follows the card's tier. **Read the actual charge from the statement; never assume the tier.**
- **BR-CC-03:** Minimum-payment scenarios show projected interest and payoff time (FR-CC-09).
- **BR-CC-04:** Card-i ujrah/profit counts as financing cost (labelled "profit/ujrah").
- **BR-CC-05 (minimum repayment):** The **verified issuer statement's stated minimum is authoritative**. Finsight **never** estimates a minimum as `5% × balance` alone. An estimate (e.g. a forecast before the statement arrives) = `5% × outstanding base + Σ contracted EPP/BTP instalments + ABC instalment`, with the base and inclusions per the issuer profile (`V` — issuers differ on whether billed instalments sit inside "total amount outstanding"; never double count them). Labelled **Estimate** and replaced by the stated figure once known.
- **BR-CC-06:** ABC conversions are tracked as a card-linked term loan within the card limit (liability moves, no new expense).
- **BR-CC-08 (forecast amounts):** Each card cycle has three distinct, labelled fields, never merged:
  1. **Actual amount payable** — statement balance and statement minimum, from a verified statement.
  2. **Estimated statutory minimum** — for cycles with no statement yet, per BR-CC-05, labelled "Estimate".
  3. **User's planned payment.**
  An estimate never overwrites an actual. When a statement is imported, the actual replaces the estimate for that cycle, and the variance is kept for review.
- **BR-CC-09 (no double counting of instalments):** An EPP/BTP/ABC instalment is counted **once per cycle**, with a dedup key of (plan, instalment number, cycle):
  - If the cycle has a statement, the instalment is inside the statement balance/minimum and **must not be added again**.
  - If the cycle has no statement yet, the instalment comes from the plan schedule and appears only in the estimate.
  - The debt calendar and cash-flow forecast use the card cycle's payable (actual or estimate) and **never also list that card's billed instalments separately**. Unbilled principal is shown as a memo.
- **BR-CC-07:** The late charge is posted from the statement. A forecast late-charge estimate uses para 20.2 (min(1%, RM100), floor ≤ RM10).

## 7. EPP / IPP / Balance transfer
- EPP/IPP converts a card purchase into fixed monthly instalments. The bank may show **unbilled instalment principal** outside the statement balance while it still consumes the credit limit [S]. Issuer-specific; capture per card (FR-INST-03).
- Balance transfer: a liability moves from card A to card B or a BT plan; usually a one-off fee or a rate. **Liability transfer, not spending.**
- **BR-INST-01:** Instalment interest/fees can be upfront, monthly, or built into the instalment amount. Store the structure per plan.

## 8. Islamic financing terminology [O]

| Term | Meaning for the ledger |
|---|---|
| Profit (vs interest) | Financing cost. Same accounting as interest, different label. |
| Ceiling profit rate (CPR) | Contract maximum. The "selling price" on statements may include **unearned profit** at CPR. |
| Effective profit rate (EPR) | Rate actually charged; the difference is given as monthly **ibra'** (rebate). |
| Ibra' | Rebate. Mandatory on early settlement of sale-based financing ([BNM Guidelines on Ibra'](https://www.bnm.gov.my/-/newly-published-guidelines-on-ibra-rebate-for-sale-based-financing)). |
| BBA / Murabahah / Tawarruq / Musharakah Mutanaqisah | Contract structures. Store as an attribute; the ledger records **principal outstanding**, not the selling price. |
| SBR | Standardised Base Rate = benchmark (OPR-linked). Retail floating rate = SBR + spread ([BNM Reference Rate Framework, Mar 2026](https://www.bnm.gov.my/documents/20124/938039/pd-rrf-mar2026.pdf)). |

- **BR-ISL-01:** Track **five figures separately** for each Islamic financing:
  1. **Economic principal**: amount financed still outstanding.
  2. **Contractual obligation**: remaining contractual payments / outstanding selling price at CPR.
  3. **Unearned profit**: (2) − (1) − accrued profit due.
  4. **Ibra'**: monthly CPR−EPR rebates and any settlement ibra'.
  5. **Lender-reported settlement/redemption balance**: as quoted, dated.
- **BR-ISL-02:** Ledger liability = **economic principal + profit accrued and due but unpaid** (the amount that would settle the debt economically). The contractual obligation and unearned profit are memo figures. They are never added to debt totals, and never assumed equal to principal.
- **BR-ISL-03:** Treatment depends on contract type. Sale-based (BBA, Murabahah, Tawarruq) uses selling price + ibra'. Musharakah Mutanaqisah (diminishing partnership) uses acquisition of the bank's share + rental (ijarah), and has no "selling price". Ujrah uses fee-based. Do not apply one formula universally.
- **BR-ISL-03a:** Conventional loans also store the lender-reported balance alongside the ledger balance.
- **BR-ISL-04:** When a lender settlement quotation exists, it is the authority for "cost to settle today". Any gap between it and the ledger liability is shown and explained (ibra', fees, accrued profit), never auto-plugged (AQ-04).

## 9. Housing financing
- **Progressive disbursement** (building under construction): the bank releases funds per the developer's progress billing. **Interest/profit is charged only on the amount disbursed.** The full instalment usually starts after vacant possession, or per the agreement [S] ([iCompareLoan](https://blog.icompareloan.com/understanding-progress-payments/), [Maybank mortgage PDS](https://www.maybank2u.com.my/iwov-resources/pdf/personal/loans/home/mortgage_PDS.pdf)).
- Floating rate = SBR/BR + spread. Rate changes alter the instalment and/or tenure.
- **BR-HSE-01:** Track approved vs disbursed vs undisbursed (FR-LOAN-05). The progressive interest period is a financing cost, not principal.
- **BR-HSE-02:** Flexi/redraw: extra payments reduce interest-bearing principal but remain redrawable, so show them as "available to redraw", not as cash.

## 10. ASB and ASB financing
- ASB (ASNB/PNB) pays an **annual income distribution** (FY ending Dec), quoted in sen per unit, **based on the average minimum monthly balance** [S] ([StashAway](https://www.stashaway.my/r/ultimate-guide-amanah-saham-bumiputera-asb)). Example: FY2025 ASB 5.75 sen/unit [S] ([RTM](https://berita.rtm.gov.my/?p=204772)). **Never project it as guaranteed.**
- Distributions are **auto-reinvested** as units unless withdrawn.
- ASBF: typically base rate + spread, long tenure; often bundled with MRTT/takaful [S].
- **BR-ASB-01:** ASB units count as an investment asset (fixed RM1/unit for ASB; verify per fund). ASBF counts as a liability. Net equity = units value − financing (FR-LOAN-09).
- **BR-ASB-02:** A reinvested distribution means asset ↑ and investment income ↑, with **no cash movement**.
- **BR-ASB-03:** The minimum monthly balance matters. Optional insight: "a withdrawal mid-month lowers your distribution base".

## 11. BNPL and non-bank credit

| Item | Value | Label | Source |
|---|---|---|---|
| Law | **Consumer Credit Act 2025** in force **1 Mar 2026**; Consumer Credit Commission set up; provider licensing from **1 Jun 2026**; affordability checks required | [S] | [NST](https://www.nst.com.my/amp/news/nation/2026/03/1388493/consumer-credit-act-comes-force), [RinggitPlus](https://ringgitplus.com/en/blog/personal-finance-news/consumer-credit-act-2025-puts-bnpl-and-debt-services-under-federal-oversight.html) |
| SPayLater | Extended plans ~1.5%/month processing fee; late charge RM10 or the bill amount if lower | [P] | [RinggitPlus](https://ringgitplus.com/en/guides/managing-your-bnpl-fees-missed-payments-and-credit-record/) |
| TikTok PayLater | Since 28 Oct 2024, up to 12 months (Atome partnership); fees for longer tenors not well published | [P] | [Lowyat](https://lowyat.net/2024/339373/tiktok-paylater-fee) |
| Atome | Late fee RM23–30, reactivation fees | [P] | [Malay Mail](https://www.malaymail.com/news/money/2024/04/23/atomes-new-late-payment-charge-is-unclear/130328) |
| Shopee SLoan | ~18% p.a.; 3/6/12 months; 0.5% stamping + RM5 attestation **deducted upfront**; late 8% p.a. daily on overdue amounts | [P] | [RinggitPlus](https://ringgitplus.com/en/blog/apps/shopee-rolls-out-personal-loan-service-sloan.html) |

- **BR-BNPL-01:** Provider fees change. **Read terms from the user's own plan or statement.** Defaults above are only placeholders shown as "typical", never posted.
- **BR-LOAN-01:** SLoan net proceeds = principal − upfront fees. Liability = full principal. Fees = financing cost at disbursement (AT-40).

## 12. Other common Malaysian liabilities (gaps added)
- **PTPTN** education loan: ujrah fee (~1% p.a.); salary deduction possible [S — verify].
- **Car hire purchase:** flat-rate interest; early settlement rebate rules under the Hire Purchase Act [S — verify].
- Both fit the unified liability model (FR-LOAN-01).

## 13. Affordability and debt service ratio

| Measure | Definition | Source |
|---|---|---|
| **BNM-style DSR** | Total monthly debt obligations ÷ **net income** (gross − tax − statutory deductions). Banks commonly cap at ≤60% for vulnerable income groups. | [O] [BNM FSR box](https://www.bnm.gov.my/documents/20124/15829666/fsr24h1_en_box1.pdf), [BNM responsible financing](https://www.bnm.gov.my/-/measures-to-promote-responsible-financing-practices) |
| **AKPK debt-to-income** | Monthly loan + card repayments ÷ **gross income**; keep **≤ 40%** | [O] [AKPK](https://www.akpk.org.my/content/454-plan-your-finances-and-save-wisely) |
| **AKPK budget guide** | Debt ≤ 40%, household expenses ≤ 50%, savings ≥ 10% | [O] same |

- **BR-DSR-01:** Show both measures with explicit labels ("BNM-style, net" / "AKPK guide, gross"). Never call either an official bank approval.
- **BR-DSR-02:** The AKPK split is a **reference guide**, not an imposed budget (consistent with FR-BUD-02 "no arbitrary ratios": show it as a comparison only).

## 14. Emergency funds, savings and sinking funds
- Common guidance: **3–6 months of essential expenses**. The higher end applies to variable income or high debt [S — general guidance; AKPK-specific figure not confirmed].
- Sinking funds: annual insurance, road tax, car service, festive spending (Raya/CNY/Deepavali), school fees, Tabung Haji.
- **BR-SAV-01:** Emergency runway = liquid, unencumbered cash ÷ average monthly essential spending. It excludes property equity, ASB under financing, EPF Persaraan/Sejahtera, and earmarked/pass-through funds.

## 14a. Third-party vs personally owned earmarked money
- **BR-EAR-01:** **Third-party funds held** (agency/pass-through, e.g. money you must spend for or return to someone) are `Liability:Funds-Held-For-Others`. Not your money: excluded from net worth **and** from spendable cash.
- **BR-EAR-02:** **Personally owned earmarked funds** (e.g. a family gift intended for legal fees) are an `Asset:Earmarked:<purpose>` sub-ledger of your own cash. Included in net worth; excluded from spendable cash.
- **BR-EAR-03:** **Unresolved incoming funds** (nature not yet confirmed):
  - The cash **stays in the real bank/eWallet asset account** and keeps reconciling to the statement. Real assets are never removed or hidden.
  - The offsetting credit goes to `Suspense:Unresolved-Ownership`, a clearing account. It is **neither income nor a liability**, so no obligation is invented.
  - Effects: **excluded from spendable cash**. Net worth is shown as **provisional** — "Net worth RM X (provisional: RM Y ownership unresolved)" — with the range from "all yours" to "none yours". Accounting reports show the suspense balance as its own line.
  - On classification, an auditable reclassification moves the suspense balance to income, `Liability:Funds-Held-For-Others`, `Asset:Earmarked:<purpose>` (owned), `Liability:Loan`, or reimbursement. The bank line is never touched.
- **BR-EAR-04:** Reclassification between these is an auditable journal (no history rewrite). Spending from earmarked funds draws down the specific sub-ledger first.

## 15. Malaysian transaction patterns (parsing and classification hints)
- DuitNow transfer/QR, JomPAY, IBG/Instant Transfer, FPX, standing instructions, "TNG EWALLET RELOAD", "PAYMENT RECEIVED – THANK YOU", "EPP", "IPP", "BT".
- Salary is often credited as "GAJI", "SALARY", "IBG CR" or the employer name.
- **Commitment-discovery seed dictionary** (FR-COM-06/07; maintained as `merchant_alias` data, user-extendable):
  - *Billers:* TNB, Air Selangor/SYABAS, Indah Water, Maxis, CelcomDigi, U Mobile, Unifi, TIME, Astro, IWK. JomPAY biller codes count as strong biller evidence.
  - *Subscriptions:* Netflix, Spotify, YouTube Premium, Apple.com/bill, iCloud, Google One/Play, Disney+ Hotstar, Viu, Canva, Claude/Anthropic, ChatGPT/OpenAI, Microsoft 365, Adobe.
  - *Financing tokens:* "EPP", "IPP", "BT INSTL", "ANSURAN", "INSTALMENT n/N", "ATOME", "SPAYLATER", "SLOAN", "TIKTOK PAYLATER", "GRAB PAYLATER", "PTPTN", "ASB-F/ASBF", "HSG LN"/"HOUSING LOAN".
  - *Generic marketplaces* (Shopee, Lazada, TikTok Shop) are **not** financing evidence on their own (FR-COM-11).
- Festive and payday spikes: 25th to the 7th window (s19).

## 16. Gaps found during review (fed into SRS v0.3)

| # | Gap | SRS action |
|---|---|---|
| G1 | Payslip / statutory deductions were missing entirely | New `FR-INC`, `FR-STAT` |
| G2 | Bonus months: PCB on additional remuneration and EPF tier change | FR-INC-12, BR-EPF-02 |
| G3 | PCB ≠ final tax; year-end refund/payable | FR-INC-15, BR-TAX-03 |
| G4 | Zakat is a rebate, not a relief; can be via payroll or direct | FR-INC-08, FR-TAX-02 |
| G5 | Tax relief tracking (user-tagged) — optional | FR-TAX-01 (C) |
| G6 | EPF as a retirement asset; Akaun Fleksibel accessible-not-spendable | FR-INC-14 (S) |
| G7 | Islamic financing: unearned profit and ibra' | FR-LOAN-13 |
| G8 | DSR ambiguity (net vs gross) | FR-HEALTH-01 amended |
| G9 | PTPTN and car hire purchase not explicit | FR-LOAN-02 amended |
| G10 | Consumer Credit Act 2025 — no app logic needed; record provider licence status optionally | note only |
| G11 | ASB distribution based on minimum monthly balance | BR-ASB-03 (C) |
| G12 | Credit card-i ujrah fee model | BR-CC-04 |
| G13 | **Lindung 24 Jam (SKBBK)** employee deduction from 1 Jun 2026; voluntary for locals from 8 Jul 2026; phased rates | BR-SOC-03, FR-INC-05, AT-122 |
| G14 | BNM minimum repayment includes EPP/BTP/ABC instalments (para 13.1) | BR-CC-05, FR-CC-10, AT-113..116 |
| G15 | Automatic Balance Conversion (ABC) for vulnerable cardholders | BR-CC-06 |
| G16 | Late charge rule updated to the 2025 PD (min(1%, RM100), floor ≤ RM10) | BR-CC-07 |
| G17 | YA2026 resident rate schedule: secondary sources say unchanged from YA2025; a search summary returned the obsolete YA2020–22 schedule. **Not loaded until confirmed from HASiL.** | OI-14 |
