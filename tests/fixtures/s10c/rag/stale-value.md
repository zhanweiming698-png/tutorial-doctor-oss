# Synthetic retrieval settings

```python
from chapter_data import FIRST_CHAPTER
from text_constants import BM25_K1
expected_k1 = 1.2
```

```python
assert BM25_K1 == expected_k1
assert FIRST_CHAPTER == 'Synthetic chapter one'
```
