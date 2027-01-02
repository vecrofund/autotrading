V5.8.26 – JSON output reliability fix

PAPER only. No live orders.

Fix:
- The AI output budget was only 220 tokens. That is too small for a reasoning
  response plus the expanded AI CHALLENGE JSON fields and could result in an
  empty/truncated response, which was safely converted to HOLD.
- Increased max_output_tokens to 900. This remains one API call per symbol.
- Improved response parsing to tolerate harmless markdown fences or surrounding
  text while still requiring a valid JSON object.
- Added diagnostics to the bot log: response status, incomplete reason,
  output token count, and a short output preview when JSON parsing fails.
- Empty/incomplete/invalid responses still safely become HOLD; safety is not
  disabled.
- AI CHALLENGE, V5.8.24 entry filter and market snapshots remain enabled.

This fix increases the maximum possible output-token budget, not the actual
spend on every call. Actual usage is billed by tokens generated. Monitor API
usage. Keep PAPER mode enabled.
