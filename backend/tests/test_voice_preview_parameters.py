"""Reject malformed public preview parameters without surfacing server errors."""
import time
from urllib.parse import urlencode, urlsplit

import pytest

from app.services.media_access import valid_voice_review_signature, voice_review_url


@pytest.mark.parametrize("signature", ["你好", "\ufffd", "not-a-signature", "a" * 63, "a" * 65, ""])
def test_invalid_preview_signature_returns_false(signature):
    query = urlencode({"review_expires": int(time.time()) + 60, "review_signature": signature}).encode("ascii")
    assert valid_voice_review_signature("voices/1/current.mp3", query) is False


def test_valid_preview_remains_bound_to_its_file_and_unique_parameters():
    key = "voices/1/current.mp3"
    query = urlsplit(voice_review_url(key)).query.encode("ascii")
    assert valid_voice_review_signature(key, query)
    assert not valid_voice_review_signature("voices/1/other.mp3", query)
    assert not valid_voice_review_signature(key, query + b"&review_expires=1")


def test_application_history_and_public_profile_signatures_have_separate_scopes():
    key = "voices/1/trial.mp3"
    public_query = urlsplit(voice_review_url(key)).query.encode("ascii")
    history_query = urlsplit(voice_review_url(key, history=True)).query.encode("ascii")
    assert public_query != history_query
    assert valid_voice_review_signature(key, public_query)
    assert not valid_voice_review_signature(key, public_query, history=True)
    assert valid_voice_review_signature(key, history_query, history=True)
    assert not valid_voice_review_signature(key, history_query)
