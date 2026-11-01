"""Merchant name normalisation (FR-SPEND-05) and the built-in knowledge the deterministic engines share.

Pure functions, no database. The raw description is never altered; the key only groups lookalike spellings
("NETFLIX.COM 866-579 SG" and "NETFLIX.COM 1234" → `netflix`). Built-in knowledge is a hint that the engines
show as evidence; it is never applied to the ledger without the owner (merchant rules are the owner's)."""

import re
from dataclasses import dataclass


def normalise(desc: str) -> str:
    return re.sub(r"[^A-Z0-9]+", " ", desc.upper()).strip()


@dataclass(frozen=True)
class Known:
    key: str
    display: str
    role: str  # subscription | biller | marketplace | provider
    kind: str | None = None  # commitment kind for provider tokens
    pattern: str = ""


# Order matters: explicit financing provider tokens first, so "SHOPEE SPAYLATER" is SPayLater, not Shopee (FR-COM-11).
KNOWN: list[Known] = [
    Known("tiktok_paylater", "TikTok PayLater", "provider", "bnpl_plan", r"\bTIKTOK\s+PAYLATER\b"),
    Known("grab_paylater", "Grab PayLater", "provider", "bnpl_plan", r"\bGRAB\s*PAYLATER\b"),
    Known("spaylater", "SPayLater", "provider", "bnpl_plan", r"\bSPAYLATER\b"),
    Known("sloan", "SLoan", "provider", "non_bank_financing", r"\bSLOAN\b"),
    Known("atome", "Atome", "provider", "bnpl_plan", r"\bATOME\b"),
    Known("ptptn", "PTPTN", "provider", "bank_financing", r"\bPTPTN\b"),
    Known("asbf", "ASB financing", "provider", "bank_financing", r"\bASB\s*F\b|\bASBF\b"),
    Known("housing_loan", "Housing loan", "provider", "bank_financing", r"\bHSG\s*LN\b"),
    Known("netflix", "Netflix", "subscription", None, r"\bNETFLIX\b"),
    Known("spotify", "Spotify", "subscription", None, r"\bSPOTIFY\b"),
    Known("youtube_premium", "YouTube Premium", "subscription", None, r"\bYOUTUBE\s*(PREMIUM|MUSIC)\b"),
    Known("apple_services", "Apple services", "subscription", None, r"\bAPPLE\s*COM\s*BILL\b|\bICLOUD\b"),
    Known("google_one", "Google One", "subscription", None, r"\bGOOGLE\s*(ONE|STORAGE)\b"),
    Known("claude_ai", "Claude", "subscription", None, r"\bCLAUDE\b|\bANTHROPIC\b"),
    Known("chatgpt", "ChatGPT", "subscription", None, r"\bOPENAI\b|\bCHATGPT\b"),
    Known("disney_hotstar", "Disney+ Hotstar", "subscription", None, r"\bDISNEY\b|\bHOTSTAR\b"),
    Known("viu", "Viu", "subscription", None, r"\bVIU\b"),
    Known("canva", "Canva", "subscription", None, r"\bCANVA\b"),
    Known("tnb", "TNB (electricity)", "biller", None, r"\bTNB\b|\bTENAGA\b"),
    Known("air_selangor", "Air Selangor", "biller", None, r"\bAIR\s+SELANGOR\b"),
    Known("indah_water", "Indah Water", "biller", None, r"\bINDAH\s+WATER\b"),
    Known("maxis", "Maxis", "biller", None, r"\bMAXIS\b"),
    Known("celcomdigi", "CelcomDigi", "biller", None, r"\bCELCOM(DIGI)?\b|\bDIGI\b"),
    Known("unifi", "Unifi (TM)", "biller", None, r"\bUNIFI\b|\bTELEKOM\b"),
    Known("time_internet", "TIME internet", "biller", None, r"\bTIME\s+(DOTCOM|INTERNET|FIBRE)\b"),
    Known("astro", "Astro", "biller", None, r"\bASTRO\b"),
    Known("shopee", "Shopee", "marketplace", None, r"\bSHOPEE\b"),
    Known("lazada", "Lazada", "marketplace", None, r"\bLAZADA\b"),
    Known("tiktok_shop", "TikTok Shop", "marketplace", None, r"\bTIKTOK\s*SHOP\b"),
]
_COMPILED = [(re.compile(k.pattern), k) for k in KNOWN]
BY_KEY = {k.key: k for k in KNOWN}

STOP = {
    "SDN",
    "BHD",
    "MY",
    "MYS",
    "KL",
    "KLCC",
    "PJ",
    "MALAYSIA",
    "KUALA",
    "LUMPUR",
    "SG",
    "CC",
    "POS",
    "DEBIT",
    "PURCHASE",
    "PAYMENT",
    "TO",
    "FROM",
    "THE",
    "COM",
    "WWW",
    "HTTPS",
    "PMT",
    "ONLINE",
    "PTE",
    "LTD",
    "IPAY88",
    "CARD",
    "TXN",
    "REF",
    "INV",
    "BILL",
    "SELANGOR",
    "JAYA",
    "SHAH",
    "ALAM",
    "MALL",
    "SUBANG",
    "CHERAS",
    "IOI",
}

INSTALMENT_WORDS = re.compile(r"\b(INSTALMENT|INSTALLMENT|EPP|IPP|ANSURAN|PLAN|ANGSURAN|PAYLATER)\b")
INSTALMENT_REF = re.compile(r"\b(\d{1,2})\s*/\s*(\d{1,2})\b")
JOMPAY = re.compile(r"\bJOMPAY\b")

# Built-in category HINTS (never applied silently): shown as "suggested" so the owner can confirm into a rule.
CATEGORY_HINTS: list[tuple[str, str]] = [
    (r"\bZUS\b|\bSTARBUCKS\b|\bCOFFEE\b|\bKOPI\b|\bTEALIVE\b|\bCAFE\b", "5120"),
    (r"\bGRABFOOD\b|\bFOODPANDA\b|\bSHOPEEFOOD\b", "5140"),
    (r"\bTESCO\b|\bAEON\b|\bGIANT\b|\bMYDIN\b|\bJAYA\s*GROCER\b|\bVILLAGE\s*GROCER\b|\b99\s*SPEEDMART\b", "5130"),
    (r"\bPETRONAS\b|\bSHELL\b|\bPETRON\b|\bCALTEX\b|\bBHPETROL\b", "5320"),
    (r"\bTOUCH\s*N\s*GO\s*TOLL\b|\bPLUS\s*RFID\b|\bTOLL\b", "5330"),
    (r"\bPARKING\b|\bPARKIR\b", "5340"),
    (r"\bMRT\b|\bLRT\b|\bRAPID\b|\bKTM\b", "5350"),
    (r"\bGSC\b|\bTGV\b|\bCINEMA\b", "5410"),
    (r"\bNETFLIX\b|\bSPOTIFY\b|\bYOUTUBE\b|\bCLAUDE\b|\bAPPLE\s*COM\b|\bDISNEY\b|\bCANVA\b", "5490"),
    (r"\bTNB\b|\bAIR\s+SELANGOR\b|\bINDAH\s+WATER\b|\bMAXIS\b|\bCELCOM\b|\bUNIFI\b", "5480"),
    (r"\bGUARDIAN\b|\bWATSONS\b", "5440"),
    (r"\bKLINIK\b|\bCLINIC\b|\bPHARMACY\b|\bFARMASI\b|\bHOSPITAL\b", "5450"),
]
_HINTS = [(re.compile(p), c) for p, c in CATEGORY_HINTS]


def known_for(desc: str) -> Known | None:
    up = normalise(desc)
    for rx, k in _COMPILED:
        if rx.search(up):
            return k
    return None


def merchant_key(desc: str) -> str:
    k = known_for(desc)
    if k:
        return k.key
    toks = [t for t in normalise(desc).split() if t.isalpha() and len(t) > 1 and t not in STOP]
    return "_".join(t.lower() for t in toks[:2])[:80] or "unknown"


def display_name(desc: str) -> str:
    k = known_for(desc)
    if k:
        return k.display
    toks = [t for t in normalise(desc).split() if t.isalpha() and len(t) > 1 and t not in STOP]
    return " ".join(t.capitalize() for t in toks[:2]) or desc.strip()[:40]


def category_hint(desc: str) -> str | None:
    up = normalise(desc)
    for rx, code in _HINTS:
        if rx.search(up):
            return code
    return None


def instalment_ref(text: str) -> tuple[int, int] | None:
    """('1/3' near an instalment word) → (n, N). A bare date such as 12/10 is not enough (needs the keyword)."""
    up = normalise_keep_slash(text)
    if not INSTALMENT_WORDS.search(up):
        return None
    for m in INSTALMENT_REF.finditer(up):
        n, big = int(m.group(1)), int(m.group(2))
        if 1 <= n <= big <= 60 and big >= 2:
            return n, big
    return None


def normalise_keep_slash(desc: str) -> str:
    return re.sub(r"[^A-Z0-9/]+", " ", desc.upper()).strip()
