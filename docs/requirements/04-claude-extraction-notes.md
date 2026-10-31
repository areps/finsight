> Source document from ChatGPT share 6ae5bd8d. Product renamed "Financial Reality" → **Finsight** (2026-10-31); otherwise verbatim. Superseded by `docs/SRS.md` where they conflict.

I think **Claude Platform (Anthropic API) is a strong choice for the statement extraction engine** of your financial intelligence application.

In fact, I'd prefer using Claude for interpreting complex bank statements rather than relying entirely on traditional PDF parsers or OCR.

However, I'd design it so that **Claude extracts and understands the statement, while your application independently verifies the numbers.**

That's particularly important for Malaysian bank statements because different banks use different layouts, transaction descriptions, statement cycles and instalment formats.

## How I would use Claude

<box border radius="xl" padding={3} gap={2}>
  <box background="surface-secondary" radius="lg" padding={3} align="center" gap={1}>
    <icon name="file-text" size="lg"/>
    **Maybank / UOB / Alliance / TNG Statements**
    <caption>PDF statement upload</caption>
  </box>
  <row justify="center"><icon name="arrow-down" color="tertiary"/></row>
  <box border radius="lg" padding={3} align="center" gap={1}>
    <icon name="brain-circuit" size="lg"/>
    **Claude Document Intelligence**
    <caption>Identify statement metadata, balances, transactions, instalments and payment details</caption>
  </box>
  <row justify="center"><icon name="arrow-down" color="tertiary"/></row>
  <box border radius="lg" padding={3} align="center" gap={1}>
    <icon name="shield-check" size="lg"/>
    **Financial Validation Engine**
    <caption>Check totals, reconcile balances, detect duplicates and flag uncertainties</caption>
  </box>
  <row justify="center"><icon name="arrow-down" color="tertiary"/></row>
  <box background="surface-secondary" radius="lg" padding={3} align="center" gap={1}>
    <icon name="database" size="lg"/>
    **Verified Financial Ledger**
    <caption>Only accepted, traceable transactions affect financial calculations</caption>
  </box>
</box>

For example, Claude should be able to extract a Maybank statement into structured information such as the statement date, payment due date, previous balance, payments, purchases, finance charges, current balance and each transaction.

It should also recognise descriptions such as `TNG EWALLET RELOAD`, `EPP INSTALMENT`, or `PAYMENT RECEIVED`, without automatically assuming every debit is an expense.

## Which Claude model would I choose?

Based on Anthropic's published API pricing:

| Model | Input / 1M tokens | Output / 1M tokens | My use |
|---|---:|---:|---|
| Claude Haiku 5.5 | $0.10* | $0.50* | Simple extraction and classification |
| Claude Sonnet 5.5 | $2 | $10 | Primary PDF extraction |
| Claude Opus 5.5 | $4 | $20 | Difficult statements and investigation |

<caption>*Haiku rates shown are for prompts up to 100K tokens. USD prices, excluding other features. <Cite refs={["turn554225search2"]}/></caption>

**I'd start with Sonnet, not Opus.** You want to measure accuracy before optimising cost.

For example, suppose a statement requires 20,000 input tokens and 5,000 output tokens:

- Sonnet: approximately **US$0.09**
- Opus: approximately **US$0.18**
- Haiku: approximately **US$0.0045** at the lower pricing tier

These are illustrative token costs, not guaranteed per-statement prices. PDF images, document length, retries and additional calls can change the bill. Claude's native PDF processing handles both extracted text and page images. <Cite refs={["turn554225search0","turn554225search2"]}/>

## The implementation detail I would insist on

Use Claude's structured outputs to produce a consistent schema:

```json
{
  "bank": "Maybank",
  "account_type": "credit_card",
  "statement_date": "2026-10-25",
  "currency": "MYR",
  "statement_balance": "4250.00",
  "payment_due_date": "2026-11-15",
  "transactions": [
    {
      "date": "2026-10-10",
      "description": "TNG EWALLET RELOAD",
      "amount": "200.00",
      "direction": "debit",
      "suggested_type": "transfer",
      "confidence": 0.97,
      "source_page": 2
    }
  ]
}
```

The confidence score should be treated as a model estimate, not a calibrated probability.

Then independently validate that the transaction rows reconcile with the statement totals. Store the raw descriptions and source-page references.

One technical caveat: Anthropic's native document citations and strict structured outputs are currently incompatible in the same request. I'd use structured output for extraction and maintain my own source-page mapping, with a separate verification call when necessary. <Cite refs={["turn554225search1"]}/>

## Three safeguards I would make mandatory

1. **Never invent missing values.** Claude must return `null` for unreadable fields and flag incomplete pages or transactions.
2. **Never silently post uncertain transactions.** A review queue should display the source PDF alongside extracted transactions, especially for instalments, transfers and ambiguous debit/credit columns.
3. **Never send sensitive documents unnecessarily.** Redact account identifiers where practical, encrypt stored statements, and review Anthropic's API retention and data-processing terms before uploading real statements.

I'd also support password-protected Malaysian bank PDFs by decrypting them locally with a password supplied by you. Claude's PDF API expects unencrypted PDFs. <Cite refs={["turn554225search0"]}/>

## My proposed approach

Start with a small proof of concept:

**Upload 12 statements → Claude extracts → application validates → you review → verified ledger is updated.**

Use three statements each from Maybank, UOB, Alliance and TNG, ideally covering transfers, repayments, refunds and instalments.

Measure transaction completeness, exact amount accuracy, debit/credit direction accuracy, balance reconciliation, and transfer-matching accuracy. Only then start building the financial dashboard.

One question: **Do you want Claude to analyse the complete PDF directly using its vision capabilities, or do you prefer extracting text locally first and sending only that text to Claude?**

I'd lean toward direct PDF analysis for the initial prototype because it can understand statement tables and layouts, then benchmark a text-first approach for cost and privacy.