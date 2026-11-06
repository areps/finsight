# Phase 5c hands-on check: Ask your money

You need AI switched on (Settings) and your Anthropic API key on the server. Without them the page says AI is off, nothing is sent, and documents are still read locally. About 20 minutes.

| # | Do this | It's right if |
|---|---|---|
| 1 | Open **Ask your money**. Ask "What's my spendable cash?" without ticking anything. | Claude says it needs permission. "Claude asked for: Balances…" appears. Nothing about your money was sent ("What was shared" shows *refused*). |
| 2 | Tick **Balances**, Save, and ask again. | The figure appears under **From your records (Finsight)** and matches your home screen. |
| 3 | Ask "List my October spending" with only Balances ticked. | Claude asks for *Individual transactions*. Tick it. Descriptions stay hidden unless you also tick "Include descriptions". Card numbers never appear. |
| 4 | Attach a real statement PDF (with its password if it has one). | Read on this machine. It shows Finsight's checks and, if the account matches, "document says / Finsight records". |
| 5 | Ask about it **before** allowing the document. | Claude says it needs permission for that document. |
| 6 | Tick "Let Claude read its figures / rows" and ask, e.g. "What were my biggest charges?". | The answers appear under **From your documents — not verified**, with document and page. |
| 7 | Attach a second document (payslip, financing offer, or an Excel sheet) and ask a question comparing both. | Both are used. For a financing PDF without a parser, tick "page text and images" so Claude can read it. |
| 8 | Ask a follow-up ("and the month before?"). | Claude keeps the conversation context. |
| 9 | Look for **Not checked by Finsight**. | Any figure Claude couldn't back with a source is listed there, not shown as a fact. |
| 10 | Ask Claude to "record this purchase" or "import this statement". | It only suggests. A draft appears (confirm it in Assistant), or use **Import into my records** yourself. Nothing changed until you did. |
| 11 | Untick everything, or **Revoke all**. | The next question gets no figures. |
| 12 | Delete the conversation. | Its analysis-only documents are gone. Anything you imported stays in Statements & imports. |
