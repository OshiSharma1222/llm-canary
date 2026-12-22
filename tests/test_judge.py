from app.judge import parse_verdict


def test_parse_verdict_reads_the_last_verdict_line():
    assert parse_verdict("All claims are in the articles.\nVERDICT: PASS") is True
    assert parse_verdict("It invents a phone call.\nverdict: fail") is False
    assert parse_verdict("Hmm, VERDICT: PASS... actually no.\nVERDICT: FAIL") is False


def test_parse_verdict_returns_none_without_a_verdict():
    assert parse_verdict("PASS") is None
