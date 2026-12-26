"""Unit tests for the brief's account-handling rules.

The cases that must be covered before the matcher is trusted:

CHOW rule (src/matching/rules.py::needs_chow)
- revenue history AND outstanding AR > 0        -> CHOW applies
- revenue history but AR == 0                   -> direct re-parent
- no revenue history but AR > 0                 -> direct re-parent
- neither                                       -> direct re-parent

Duplicate rule
- loser gets duplicate_of_account = survivor id and status Inactive
- survivor is untouched

Re-parent plan
- CHOW plan creates the new account under the correct parent and
  sets chow_current_account on the OLD account; the old account's
  other fields are left exactly as-is

STATUS: test bodies are written together with the rules implementation.
"""
