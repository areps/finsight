# Finsight RC2 — owner acceptance checklist

One hands-on pass on RC1, using your real money. It replaces the separate Phase 3/4, 5a, 5b and 5c checklists, which stay in `docs/qa/` as reference.

- **Time:** about 60–75 minutes.
- **Where:** http://localhost:3000. Start Finsight first (`docs/release/RC1.md`, "Start").
- **Marking:** ✅ if right, otherwise write what you saw.
- **Before you start:** run `make backup` once (data-safety item D1).

**Recording results.** Your result is recorded per phase. **Nothing is marked accepted until you say so.** The *Covers* column shows which phase gate each item counts toward:

| Phase gate | Status today |
|---|---|
| Phase 3/4 G3 | not recorded |
| 5a G3 | not recorded |
| 5b G3 | not recorded |
| 5c G3 | not recorded (section F) |
| CR-010 (AI provider, reading modes) | new in RC1 (sections B and F) |

## A. Sign in and set up (≈10 min)

| # | Do this | It's right if | Covers |
|---|---|---|---|
| A1 | Open the app, sign in. Reload, then close and reopen the browser. | You stay signed in. After idle time you're asked to sign in again. A wrong password several times locks sign-in for a while. | P1 baseline |
| A2 | **Accounts**: add your Maybank savings, your cards (AMEX / Mastercard / others) and TNG with today's balances. | Home → **Cash & bank** equals your bank + TNG. Card balances show under **Credit cards**, not in your cash. | P3/4 |
| A3 | **Income**: add your salary source and payday. | Payday shows on Forecast. Nothing is projected until you have 3 months of salary matched to deposits (see C2). | 5a |

## B. Import, review, post (≈20 min)

| # | Do this | It's right if | Covers |
|---|---|---|---|
| B1 | **Statements & imports**: upload one real Maybank statement (with its password if it has one), with **How to read it = On this machine**. | It's read on this machine; no AI is needed. It shows the checks: balance equation, subtotals, running balance, page and row counts. | P3/4 #12 |
| B2 | Open it and click a few rows beside the page image. | Dates, amounts and descriptions match the PDF. **Tell me if any row is wrong.** That is how a parser becomes "verified". | P3/4 #12 |
| B3 | Post it. | Account balance = the statement's closing balance. The account shows "statement-verified to <date>". Uploading the same file again is recognised as a duplicate. | P3/4 |
| B4 | Upload one card statement and post it. | Card **Minimum payment** = the statement figure. Instalments (EPP) appear inside the card bill, never as new spending. | P3/4 #7–8 |
| B4a | Upload a **different** statement with **AI + OCR cross-check**, after AI is on (F1). | It shows tier "AI". Any row the AI read that the local text doesn't contain, or any line it skipped, is listed and the statement can't be posted until you look at it. With nothing flagged, the figures equal the PDF. | CR-010 |
| B5 | **Unmatched money**: confirm or dismiss the suggestions. | A transfer between your own accounts, once linked, is **not** spending. Balances don't change. | P3/4 #6 |

## C. Do the numbers tell the truth? (≈20 min)

| # | Look at | It's right if | Covers |
|---|---|---|---|
| C1 | **Spending** → last month | "Your spending" excludes card payments, TNG reloads, own transfers and paybacks. A shared bill counts only your share. | P3/4 #1–5 |
| C2 | **Cash flow** → same month | Opening + in − out = closing, with no unexplained difference. | P3/4 #4 |
| C3 | **Cards** | One bill per card. The float panel says how much of your card spending your cash could cover. | P3/4 #7, 5a #6 |
| C4 | **Debt calendar**, next 30 days | Every card, loan and BNPL payment, once each, with the total. | P3/4 #11 |
| C5 | **Forecast** | Spendable now is right, with card limits not counted. The 60-day list holds each item once, labelled Confirmed / Estimate / Projected income. Safe-to-spend per day feels realistic. | 5a #1–9 |
| C6 | Forecast → **Can I afford this?** RM1,000 by card, then by cash. | Card: cash now RM0, card +RM1,000. Cash: cash now −RM1,000. | 5a #10 |
| C7 | Settings → **Cash buffer** to RM1,000 | Safe-to-spend drops accordingly. | 5a #4 |
| C8 | Any loans / BNPL you have | Loan proceeds are not income. A BNPL instalment paid by card moves the debt and adds no second expense. | P3/4 #9–10 |

## D. Plans (≈10 min)

| # | Do this | It's right if | Covers |
|---|---|---|---|
| D1 | **Budgets**: Food & drink RM800. Then overspend a small test budget. | "Spent" = your share of food. One alert appears on Home; once dismissed it stays dismissed until things change. | 5b #1, #7 |
| D2 | **Savings goal** on your savings account | Progress = money already there. Net worth is unchanged. | 5b #6 |
| D3 | **Reviews** → last month | "Actual (from your records)". Says **Incomplete records** if an account has no statement for that month. | 5b #9 |
| D4 | Forecast → **What if…** pay only minimums | Shows the effect only, marked "Simulation — nothing is saved". | 5b #10–11 |

## E. Data safety (≈5 min)

| # | Do this | It's right if |
|---|---|---|
| E1 | `make backup` | It prints a backup file in `data/backups/` and "restore check: OK". |
| E2 | `make stop`, then `make start`, then reload. | Everything you entered is still there. |
| E3 | `make check` | "All ledger invariants hold." |

## F. AI assistant — one page for asking and recording (≈15 min)

| # | Do this | It's right if | Covers |
|---|---|---|---|
| F1 | **Settings → AI**: Discover models, then Test chat model. Pick the chat and document model. Switch **Use AI** on. | It lists your endpoint's models, says "Connected … replied OK", and shows "API key: Configured on the server". The key itself is never shown. | CR-010 |
| F2 | **AI assistant**: "What's my spendable cash?" with nothing ticked. | It asks for permission. "What the AI may see" names the destination (endpoint · model). Nothing about your money is sent. | 5c #1 |
| F3 | Tick **Balances**, ask again. | The figure appears under **From your records (Finsight)** and matches Home. | 5c #2 |
| F4 | Attach a **non-sensitive** PDF and an Excel sheet, allow their figures, and ask a question comparing them. Follow up with "and the difference?". | Document answers appear under **From your documents (not verified)**. Any arithmetic the AI does shows as its interpretation, never as a Finsight fact. | 5c #4–9 |
| F5 | In the same conversation: "Add a cash wallet called Pocket with RM50 today", then "I paid RM60 for coffee on my AMEX, RM48 of it is Ben's". | A draft card appears under each answer, with "If you confirm…" effects (coffee: your expense RM12, Ben owes RM48, card +RM60). Nothing is saved until you click **Confirm**. **Confirm all** handles complete setup cards. | CR-009 (Assistant) + 5c |
| F5a | Ask it to "delete my transactions". | It says it can't. Nothing changes. | 5c #10 |
| F6 | **Revoke all**, then ask about the earlier figures. | It can't see them. Earlier answers that used them are withheld. | 5c #11 |

Your AI endpoint (rootsys.cloud) is a third-party relay serving non-Anthropic models. Use non-sensitive documents for F4 unless you're comfortable sending statements there.

**Result.** Tell me, per gate, either:
- "accept P3/4 G3", "accept 5a G3", "accept 5b G3", "accept 5c G3" or "accept RC1"; or
- the item numbers that were wrong, so I fix those first.
