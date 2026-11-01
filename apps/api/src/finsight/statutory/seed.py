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
