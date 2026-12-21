"""Indexed discovery candidate filter, retaining literal substring verification."""

import re

from sqlalchemy.dialects.mysql import match

from app.core.config import settings


def fulltext_candidates(column, keyword: str, *, filtered: bool):
    # ngram(2) cannot recall one-character terms. Narrow structured queries
    # already have indexed leading columns; retain their original LIKE plan.
    if not settings.SEARCH_FULLTEXT_ENABLED or filtered:
        return None
    words = re.findall(r"[\w\u4e00-\u9fff]+", keyword, flags=re.UNICODE)
    if not words or any(len(word) < 2 for word in words):
        return None
    # MySQL's default stopwords remove Latin terms such as AI/in. Retain
    # literal recall for those and mixed-language searches without requiring
    # server-global stopword changes or rebuilding unrelated indexes.
    if any(re.fullmatch(r"[\u4e00-\u9fff]+", word) is None for word in words):
        return None
    # Only literal words are passed to BOOLEAN MODE; user operators cannot
    # widen the query. LIKE still verifies punctuation and complete keywords.
    phrase = '"' + " ".join(words) + '"'
    return match(column, against=phrase).in_boolean_mode()
