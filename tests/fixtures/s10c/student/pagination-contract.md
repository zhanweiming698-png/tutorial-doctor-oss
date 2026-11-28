# pagination-contract

Synthetic pagination contracts. Scenario: injected cross-module mix-up.
Use the scores endpoint page limit while preserving the advisers limit.

```python
from student_contract import MAX_SCORE_PAGE, MAX_ADVISER_PAGE
limit = MAX_ADVISER_PAGE
```

```python
assert limit == 200
assert MAX_ADVISER_PAGE == 100
```
