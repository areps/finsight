"""Statutory rule register (FR-STAT-01..06). Source: docs/domain/malaysia-personal-finance.md.

Only items labelled [O] (official source reached) are LOADED. [S]/[P] items are listed as NOT LOADED with the
reason, so the app can say "rule not loaded" instead of guessing (OI-14). Values are never plain percentages for
EPF/SOCSO/EIS (FR-STAT-03): only band amounts from official tables are loaded. Every row carries its source and
review date; lookup is always by the pay-period / transaction date (FR-STAT-02)."""

from datetime import date

REVIEWED = date(2026, 10, 31)  # domain reference v0.3 review (G0)
PERKESO_RATE = "https://www.perkeso.gov.my/en/rate-of-contribution.html"
PERKESO_SKBBK_TABLE = "https://www.perkeso.gov.my/images/lindung/lindung-24-jam/NewContributionRateIncludingSKBBK.pdf"
PERKESO_SKBBK_FAQ = "https://www.perkeso.gov.my/images/lindung/lindung-24-jam/130726-FAQ_LINDUNG_24_JAM.pdf"
KWSP_THIRD = "https://www.kwsp.gov.my/documents/d/guest/jadual-ketiga-bm-1-okt-2025"
HASIL_RATES = "https://www.hasil.gov.my/en/individu/kadar-cukai/"
BNM_CARD_PD = "https://www.bnm.gov.my/documents/20124/938039/credit_card_and_credit_card-i_PD.pdf"
CARD_PD_FROM = date(2025, 12, 19)  # BNM/RH/PD 028-141, effective on issuance

# (code, effective_from, effective_to, value, status, confidence, source, note)
RULES = [
    (
        "socso.wage_ceiling",
        date(2024, 10, 1),
        None,
        {"amount": "6000.00"},
        "loaded",
        "O",
        PERKESO_RATE,
        "Act 4 insured-wage ceiling RM6,000/month.",
    ),
    (
        "eis.wage_ceiling",
        date(2024, 10, 1),
        None,
        {"amount": "6000.00"},
        "loaded",
        "O",
        PERKESO_RATE,
        "Act 800 insured-wage ceiling RM6,000/month.",
    ),
    (
        "socso.act4.top_band",
        date(2026, 6, 1),
        None,
        {
            "applies_above": "6000.00",
            "employer": "104.15",
            "employee_invalidity": "29.75",
            "employee_skbbk": "44.65",
            "category": 1,
        },
        "loaded",
        "O",
        PERKESO_SKBBK_TABLE,
        "Top band of the Act 4 table incl. SKBBK (Category 1, age < 60). Only the top band is loaded: used for wages "
        "above the ceiling, where every band table gives this figure.",
    ),
    (
        "socso.act4.bands",
        date(2026, 6, 1),
        None,
        {},
        "not_loaded",
        "O",
        PERKESO_SKBBK_TABLE,
        "The 65 wage bands below the ceiling are not transcribed yet; below the ceiling the payslip value is used.",
    ),
    (
        "skbbk.participation",
        date(2026, 6, 1),
        date(2026, 7, 7),
        {"local": "mandatory", "foreign": "mandatory"},
        "loaded",
        "O",
        PERKESO_SKBBK_FAQ,
        "Lindung 24 Jam (SKBBK) starts 1 Jun 2026: mandatory for all workers until 7 Jul 2026 (non-refundable).",
    ),
    (
        "skbbk.participation",
        date(2026, 7, 8),
        None,
        {"local": "voluntary", "foreign": "mandatory"},
        "loaded",
        "O",
        PERKESO_SKBBK_FAQ,
        "From 8 Jul 2026 voluntary for local workers (opt-out via Portal Lindung Faedah); mandatory for foreign.",
    ),
    (
        "eis.act800.bands",
        date(2024, 10, 1),
        None,
        {},
        "not_loaded",
        "S",
        "https://www.info-tech.com.my/blog/perkeso-socso-contribution-table-malaysia/",
        "Act 800 table not retrieved from PERKESO (OI-14). Payslip value used.",
    ),
    (
        "epf.third_schedule",
        date(2025, 10, 1),
        None,
        {},
        "not_loaded",
        "S",
        KWSP_THIRD,
        "KWSP Third Schedule (1 Oct 2025) located but not verified (OI-14). Payslip value used; never a plain %.",
    ),
    (
        "tax.resident.ya2023_2025",
        date(2023, 1, 1),
        date(2025, 12, 31),
        {
            "bands": [
                ["0", "5000", "0"],
                ["5000", "20000", "1"],
                ["20000", "35000", "3"],
                ["35000", "50000", "6"],
                ["50000", "70000", "11"],
                ["70000", "100000", "19"],
                ["100000", "400000", "25"],
                ["400000", "600000", "26"],
                ["600000", "2000000", "28"],
                ["2000000", None, "30"],
            ],
            "rebate_threshold": "35000",
            "rebate": "400",
        },
        "loaded",
        "O",
        HASIL_RATES,
        "Resident rate schedule YA2023–YA2025 (stored for reference; tax estimates are "
        "Phase 5, FR-TAX). PCB is never final tax (FR-STAT-05).",
    ),
    (
        "tax.resident.ya2026",
        date(2026, 1, 1),
        date(2026, 12, 31),
        {},
        "not_loaded",
        "S",
        "https://www.pwc.com/my/en/publications/mtb/personal-income-tax.html",
        "YA2026 schedule unverified (secondary source only, OI-14).",
    ),
]

# --- Phase 4 (FR-CC-11): BNM Credit Card & Credit Card-i Policy Document (19 Dec 2025), all [O] paragraphs.
CARD_RULES = [
    (
        "card.min_repayment",
        CARD_PD_FROM,
        None,
        {
            "pct_of_outstanding": "5.00",
            "plus_epp_btp_instalments": True,
            "plus_abc_instalment": True,
            "epp_btp_signed_from": "2019-10-02",
        },
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 13.1: minimum = at least 5% of total outstanding + contracted monthly EPP/BTP instalments + ABC "
        "term-loan instalment. The issuer's printed statement minimum always wins; this is only an Estimate.",
    ),
    (
        "card.grace_period",
        CARD_PD_FROM,
        None,
        {"days_after_due_date": 4},
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 13.3: grace period of at least 4 calendar days after the payment due date.",
    ),
    (
        "card.interest_free_period",
        CARD_PD_FROM,
        None,
        {"days_from_statement_date": 20},
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 18.2: no carried-forward balance means an interest-free period of at least 20 days on retail.",
    ),
    (
        "card.finance_charge_caps",
        CARD_PD_FROM,
        None,
        {
            "retail_monthly_pct": {"I": "1.25", "II": "1.42", "III": "1.50"},
            "retail_annual_pct": {"I": "15", "II": "17", "III": "18"},
            "cash_advance_monthly_pct": "1.50",
            "cash_advance_annual_pct": "18",
        },
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 18.1 caps on total outstanding. The statement's actual charge is read, never the tier assumed.",
    ),
    (
        "card.tier_definitions",
        CARD_PD_FROM,
        None,
        {"window_months": 12, "I": {"paid_promptly_min": 12}, "II": {"paid_promptly_min": 10}, "III": "others"},
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 17.1: Tier I = minimum paid promptly 12 consecutive months; Tier II = at least 10 of 12; "
        "Tier III = others.",
    ),
    (
        "card.late_charge",
        CARD_PD_FROM,
        None,
        {"pct_of_outstanding": "1.00", "cap": "100.00", "issuer_minimum_ceiling": "10.00"},
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 20.2/20.4: late payment charge = lower of 1% of outstanding or RM100; any issuer minimum is at "
        "most RM10. "
        "Retail and cash advances only. Used to validate a printed charge, never to post one.",
    ),
    (
        "card.payment_allocation",
        CARD_PD_FROM,
        None,
        {"conventional": "highest_interest_first", "cash_advance_rate_18_order": ["cash_advance", "retail", "fees"]},
        "loaded",
        "O",
        BNM_CARD_PD,
        "Paras 13.4/13.5: payments go to the highest-interest items first.",
    ),
    (
        "card.abc",
        CARD_PD_FROM,
        None,
        {"term_months": 36, "max_rate_pct": "13", "within_card_limit": True},
        "loaded",
        "O",
        BNM_CARD_PD,
        "Para 14: Automatic Balance Conversion = 3-year term loan at up to 13% p.a., within the card limit; "
        "instalment is part of the minimum.",
    ),
]
RULES.extend(CARD_RULES)
