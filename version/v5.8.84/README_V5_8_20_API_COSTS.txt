V5.8.20 – API cost accounting

- Uses actual input_tokens/output_tokens returned by the OpenAI Responses API.
- Separates cached input tokens and prices them at the cached-input rate.
- Stores reasoning token count for visibility; reasoning tokens are included in output_tokens billing.
- Uses official OpenAI Standard API token rates for gpt-6-luna, gpt-6.1-terra,
  gpt-6.2-sol and gpt-6.3-astra.
- Existing historical rows are recalculated from stored token counts. Since older
  versions did not store cached-token counts, those historical rows are priced as
  uncached input (conservative estimate).
- Dashboard label is explicitly “Boto API (įvertis)”: it is not the whole OpenAI
  Project spend. Other keys/apps in the same project can contribute to Project spend.
- Unknown model names fail closed instead of silently applying the wrong price.

No trading strategy, position management, database contents, or PAPER execution
rules are intentionally changed. Existing SQLite api_usage table is migrated in place.
