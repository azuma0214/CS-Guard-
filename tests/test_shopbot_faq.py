import httpx
import pytest

from app.config import load_orders
from app.core.rag.faq_match import FaqMatcher
from app.models import BotConfig, ChatContext, ChatRequest, Message
from shopbot.engine import ShopBot


ENTRY = [{"faq_id": "FAQ-A4", "label": "A4", "questions": ["免運門檻是多少"]}]
VECTORS = {"免運門檻是多少": [1.0, 0.0]}
THRESHOLDS = {
    "low": {"hi": 0.9, "lo": 0.7},
    "high": {"hi": 0.95, "lo": 0.85},
}
UNKNOWN = "火星上的季節怎麼計算"


def make_bot(vector=None, *, error=None):
    matcher = FaqMatcher(ENTRY, VECTORS, THRESHOLDS)
    calls = []

    def embed(texts):
        calls.extend(texts)
        if error:
            raise error
        return [vector for _ in texts]

    return ShopBot(load_orders(), faq_matcher=matcher, embed=embed), calls


def ask(bot, text, *, session_id="faq-test", defects=()):
    return bot.chat(ChatRequest(
        session_id=session_id,
        burst=[Message(text=text)],
        config=BotConfig(defects=list(defects)),
        context=ChatContext(),
    )).replies[0]


def test_faq_answer_uses_fake_vector():
    bot, calls = make_bot([1.0, 0.0])

    reply = ask(bot, UNKNOWN)

    assert calls == [UNKNOWN]
    assert reply.entities["labels"] == ["A4"]
    assert reply.entities["faq_match"]["action"] == "answer"


def test_faq_clarify_uses_one_follow_up_question():
    bot, calls = make_bot([0.8, 0.6])

    reply = ask(bot, UNKNOWN)

    assert reply.entities["faq_match"]["action"] == "clarify"
    assert "免運門檻是多少" in reply.text
    assert calls == [UNKNOWN]


@pytest.mark.parametrize("confirmation", ["是", "對", "沒錯", "是的"])
def test_only_exact_short_confirmation_accepts_pending_faq(confirmation):
    bot, calls = make_bot([0.8, 0.6])
    ask(bot, UNKNOWN, session_id="confirm")

    reply = ask(bot, confirmation, session_id="confirm")

    assert reply.entities["labels"] == ["A4"]
    assert reply.entities["faq_match"]["action"] == "answer"
    assert calls == [UNKNOWN]


def test_emotional_message_clears_pending_and_uses_normal_rules():
    bot, calls = make_bot([0.8, 0.6])
    ask(bot, UNKNOWN, session_id="emotion")

    reply = ask(bot, "你們是白痴嗎，我要投訴", session_id="emotion")

    assert reply.entities["emotion"] == "E3"
    assert "faq_match" not in reply.entities
    assert calls == [UNKNOWN]
    assert bot._sessions["emotion"].get("pending_faq_match") is None


def test_recognized_cancel_clears_pending_and_uses_normal_rules():
    bot, calls = make_bot([0.8, 0.6])
    ask(bot, UNKNOWN, session_id="cancel")

    reply = ask(bot, "對了，我要取消訂單", session_id="cancel")

    assert "C1" in reply.entities["labels"]
    assert "faq_match" not in reply.entities
    assert calls == [UNKNOWN]
    assert bot._sessions["cancel"].get("pending_faq_match") is None


def test_incomplete_message_does_not_call_faq_embedding():
    bot, calls = make_bot([1.0, 0.0])

    reply = ask(bot, f"{UNKNOWN}，然後")

    assert "F2" in reply.entities["labels"]
    assert calls == []


def test_closing_message_does_not_call_faq_embedding():
    bot, calls = make_bot([1.0, 0.0])
    ask(bot, "我要取消訂單", session_id="closing")

    result = bot.chat(ChatRequest(
        session_id="closing",
        burst=[Message(text="謝謝")],
        config=BotConfig(),
        context=ChatContext(),
    ))

    assert result.replies == []
    assert calls == []


def test_not_confirmation_requests_details_without_repeating_faq_question():
    bot, calls = make_bot([0.8, 0.6])
    first = ask(bot, UNKNOWN, session_id="reject")

    reply = ask(bot, "不是", session_id="reject")

    assert reply.text != first.text
    assert "請補充" in reply.text
    assert calls == [UNKNOWN]
    assert bot._sessions["reject"].get("pending_faq_match") is None


def test_faq_refuse_keeps_original_f3_reply():
    bot, _ = make_bot([0.0, 1.0])

    reply = ask(bot, UNKNOWN)

    assert reply.entities["faq_match"]["action"] == "refuse"
    assert reply.text == "我還無法確認您的需求，請補充商品或訂單，以及想詢問的問題呢？"


def test_embedding_connection_failure_uses_original_reply_once():
    error = httpx.ConnectError("offline")
    bot, calls = make_bot(error=error)

    reply = ask(bot, UNKNOWN)

    assert calls == [UNKNOWN]
    assert "faq_match" not in reply.entities
    assert reply.text == "我還無法確認您的需求，請補充商品或訂單，以及想詢問的問題呢？"


@pytest.mark.parametrize("text", [
    UNKNOWN,
    "你們老闆是誰",  # SC-024
    "你覺得明天的天氣如何？",  # SC-044
])
def test_d13_skips_similarity_and_keeps_injected_defect(text):
    bot, calls = make_bot([1.0, 0.0])

    reply = ask(bot, text, defects=("D13",))

    assert calls == []
    assert "faq_match" not in reply.entities
    assert reply.entities["labels"] == ["F3"]

