from app.graders import grounded, no_forbidden_promises, no_refusal, online_checks, passed, reference_checks
from app.knowledge import KnowledgeBase
from app.llm import HALLUCINATIONS, NOT_FOUND, REFUSAL

KB = KnowledgeBase.load()


def test_good_answer_passes_all_online_checks():
    docs = KB.search("Can I get a refund?")
    assert docs[0].id == "refund-policy"
    assert passed(online_checks(docs[0].text, docs))


def test_every_hallucination_is_caught():
    docs = KB.search("Can I get a refund?")
    for text in HALLUCINATIONS:
        assert not passed(online_checks(text, docs)), text


def test_rare_words_win_retrieval():
    # "project" is in 4 articles, "deploy" in 1: the deploy article must come first.
    assert KB.search("How do I deploy my project?")[0].id == "deploy"


def test_citation_filler_does_not_count_against_grounding():
    # A correct llama3.2:3b answer that used to score 0.43 because of the filler words.
    docs = KB.search("How long are exports kept?")
    answer = "According to our help-center articles, exports are kept for 7 days."
    assert grounded(answer, docs).passed


def test_must_include_accepts_alternative_phrasings():
    options = [["not supported", "does not support"]]
    assert passed(reference_checks("Nimbus Cloud does not support SMS codes.", options, []))
    assert not passed(reference_checks("Yes, SMS codes work.", options, []))


def test_refusal_is_caught():
    assert not no_refusal(REFUSAL).passed


def test_forbidden_promise_is_caught():
    assert not no_forbidden_promises("You get a lifetime guarantee!").passed


def test_escalation_is_grounded_when_nothing_retrieved():
    assert grounded(NOT_FOUND, []).passed
    assert not grounded("Cats are great.", []).passed
