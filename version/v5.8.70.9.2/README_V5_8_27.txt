V5.8.27 – Missing regex import fix

PAPER only. No live orders.

Fixes V5.8.26 runtime error:
NameError: name 're' is not defined

The JSON response cleanup/parser uses Python's re module. Added the missing
standard-library import. No strategy, AI prompt, token limit, entry filter,
position management, or database behavior changed.
