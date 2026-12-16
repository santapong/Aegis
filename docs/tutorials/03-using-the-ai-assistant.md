# Use the web AI agent

The Ubuntu desktop edition keeps records offline and does not include an
AI connection. Use [money views](04-money-views.md) or local reports there.
On the web, the agent is optional. You can keep using the ledger without it.

## Choose a provider

Open **Settings → Preferences** and check the provider, model and destination
before making a request. Available adapters are OpenAI, Anthropic, Gemini,
OpenRouter, Groq, Typhoon, Ollama and Custom. A listed adapter still needs a
working configuration. A model may lack tool support.

Only the configured URL for a provider can receive its credential.
Additional approved Ollama and Custom URLs use no saved or server keys.
They can still receive financial context. If an old saved URL is rejected,
clear it or choose a destination approved by the operator. Never paste a
key into a message. See [operator settings](../design/020-money-view-and-agent-safeguards.md#provider-configuration).

## Ask a question and verify it

1. Open **AI Agent** and select **Agent**. Start with a bounded request,
   such as “Show this month's Food spending, including refunds, in THB.”
2. Read the tool summaries and compare the dates and category with your
   report. A 150.25 expense less a 20.25 refund is 130.00 of net spending.
3. Use **Insights** for recommendations and **Forecast** for estimates.
   A historical average can overlap with future scheduled amounts. Check
   proposed savings or repayment amounts against your actual balance.

## Approve a proposed change

The agent can propose a view, budget, savings goal or plan. Read the whole
card. Check the amount, currency, dates, existing savings and whether a
view would become the default. Use **Approve & Apply** only for a change
you intend to save. Dismiss a wrong proposal and ask for a corrected one.

An unused approval expires after 30 minutes. Changing the owner, action
or signed fields invalidates it. If a response is interrupted, check for
the saved item first. Retrying the same accepted proposal returns the
existing result. A newly generated proposal is a separate action.
An existing view ID cannot be replaced by a create action.

## Data sharing and cost

A request can share your question, recent conversation, records returned
by tools and relevant context with the selected provider. If a model
explicitly lacks tools, a fallback may include a 90-day summary and saved
view information. Use fictional data when testing. An approved keyless
endpoint still receives the data needed for a request.

A chat can involve multiple calls. Settings reports token use and an
estimated cost. A model without a price is omitted from the estimate.
Confirm actual charges in the provider account. If a provider fails, check
the chosen model, credentials, availability and quota before trying again.
