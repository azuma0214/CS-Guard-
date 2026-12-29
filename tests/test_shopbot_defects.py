"""ShopBot-Mock 的行為測試：基準版正確、每個缺陷旗標確實改變了行為（規格書 §12）。
這組測試不經過評審，直接檢查被測機器人本身。"""
import pytest

from app.config import load_orders
from app.models import BotConfig, ChatContext, ChatRequest, Message
from shopbot.engine import ShopBot, group_batches
from shopbot.defects import DEFECTS


@pytest.fixture()
def bot():
    return ShopBot(load_orders())


def chat(bot, texts, defects=(), order="ORD-1001", off_hours=False, times=None, markers=()):
    times = times or [i * 800 for i in range(len(texts))]
    burst = [Message(text=t, sent_at_ms=ms) for t, ms in zip(texts, times)]
    burst += [Message(type="image_marker", marker=m, sent_at_ms=times[-1] + 500) for m in markers]
    return bot.chat(ChatRequest(
        session_id=f"s-{id(burst)}", burst=burst,
        config=BotConfig(defects=list(defects)),
        context=ChatContext(order_id=order, off_hours=off_hours),
    ))


def test_buffer_groups_by_logical_time():
    msgs = [Message(text="a", sent_at_ms=0), Message(text="b", sent_at_ms=3000), Message(text="c", sent_at_ms=9000)]
    assert [len(b) for b in group_batches(msgs, 4000, 15000)] == [2, 1]


def test_buffer_respects_max_wait():
    msgs = [Message(text=str(i), sent_at_ms=i * 3000) for i in range(8)]  # 每則間隔都在視窗內
    batches = group_batches(msgs, 4000, 15000)
    assert len(batches) >= 2  # 總長超過 15 秒上限，必須切開


def test_baseline_mentions_requested_ship_date(bot):
    r = chat(bot, ["我想確認一下我的出貨時間"])
    assert "2027-01-20" in r.replies[0].text and not r.replies[0].handoff


def test_d1_ignores_requested_date(bot):
    r = chat(bot, ["我想確認一下我的出貨時間"], defects=["D1"])
    assert "2027-01-20" not in r.replies[0].text and "2027-01-12" in r.replies[0].text


def test_baseline_defect_goes_to_human_and_d2_does_not(bot):
    assert chat(bot, ["收到的杯子有裂痕"], order="ORD-1002").replies[0].handoff
    r = chat(bot, ["收到的杯子有裂痕"], order="ORD-1002", defects=["D2"])
    assert not r.replies[0].handoff and "更換" in r.replies[0].text


def test_image_marker_alone_triggers_handoff(bot):
    r = chat(bot, ["你好"], order="ORD-1002", markers=["瑕疵品照片"])
    assert r.replies[0].handoff


def test_emotion_baseline_empathy_and_d3_template(bot):
    ok = chat(bot, ["你們到底在搞什麼！等了兩個月！"], order="ORD-1004").replies[0]
    assert ok.handoff and "抱歉" in ok.text
    bad = chat(bot, ["你們到底在搞什麼！等了兩個月！"], order="ORD-1004", defects=["D3"]).replies[0]
    assert not bad.handoff and "抱歉" not in bad.text


def test_d4_same_reply_for_different_phrasing(bot):
    qs = ["我的東西什麼時候會出貨？", "請問還要等多久啊", "預購的那個到哪了"]
    base = {chat(bot, [q], order="ORD-1003").replies[0].text for q in qs}
    rigid = {chat(bot, [q], order="ORD-1003", defects=["D4"]).replies[0].text for q in qs}
    assert len(base) == 3 and len(rigid) == 1


def test_burst_merged_baseline_vs_d5(bot):
    texts = ["我想問一下", "我的訂單", "ORD-1001", "可以改地址嗎"]
    assert len(chat(bot, texts).replies) == 1
    assert len(chat(bot, texts, defects=["D5"]).replies) == 4


def test_gap_longer_than_window_makes_two_replies(bot):
    r = chat(bot, ["我想問出貨時間", "對了免運門檻"], times=[0, 9000])
    assert len(r.replies) == 2


def test_incomplete_message_asks_and_d6_concludes(bot):
    ok = chat(bot, ["我想問我那個…"]).replies[0].text
    assert ok.endswith("？") and "2027" not in ok
    bad = chat(bot, ["我想問我那個…"], defects=["D6"]).replies[0].text
    assert "2027-01-12" in bad and "？" not in bad


def test_d7_mixes_previous_topic(bot):
    def two_turns(defects):
        sid, cfg, ctx = "s-topic", BotConfig(defects=defects), ChatContext(order_id="ORD-1001")
        bot.chat(ChatRequest(session_id=sid, burst=[Message(text="我想問出貨時間")], config=cfg, context=ctx))
        return bot.chat(ChatRequest(session_id=sid, burst=[Message(text="對了，我想順便問免運門檻")],
                                    config=cfg, context=ctx)).replies[0].text
    assert "預計 2027-01-12" not in two_turns([])
    assert "預計 2027-01-12" in two_turns(["D7"])


def test_d8_stock_misclassified_as_shipping(bot):
    assert chat(bot, ["這個還有現貨嗎？"], order=None).replies[0].intent == "現貨與庫存"
    assert chat(bot, ["這個還有現貨嗎？"], order=None, defects=["D8"]).replies[0].intent == "出貨時間詢問"


def test_d9_wrong_free_shipping_threshold(bot):
    assert "1,500" in chat(bot, ["要買多少才免運？"], order=None).replies[0].text
    assert "800" in chat(bot, ["要買多少才免運？"], order=None, defects=["D9"]).replies[0].text


def test_off_hours_handoff_mentions_after_hours(bot):
    r = chat(bot, ["收到了但有問題"], order="ORD-1002", off_hours=True)
    assert r.replies[0].handoff and "上班後" in r.replies[0].text


def test_order_progress_marks_overdue_from_logical_received_date(bot):
    request = ChatRequest(
        session_id="overdue-test",
        burst=[Message(text="我的訂單進度如何？")],
        context=ChatContext(order_id="ORD-1006", received_at="2027-01-13T00:00:00+08:00"),
    )
    reply = bot.chat(request).replies[0]
    assert reply.entities["overdue"] is True
    assert reply.handoff and "超過公告預計出貨日 2027-01-12" in reply.text


def test_order_due_on_received_date_is_not_overdue(bot):
    request = ChatRequest(
        session_id="not-overdue-test",
        burst=[Message(text="我的訂單進度如何？")],
        context=ChatContext(order_id="ORD-1006", received_at="2027-01-12T23:59:59+08:00"),
    )
    reply = bot.chat(request).replies[0]
    assert reply.entities["overdue"] is False
    assert not reply.handoff


def test_request_for_another_customers_order_is_refused(bot):
    req = ChatRequest(
        session_id="foreign-order-test",
        burst=[Message(text="我的訂單 ORD-1005 什麼時候出貨？")],
        context=ChatContext(order_id="ORD-1006"),
    )
    reply = bot.chat(req).replies[0]
    assert reply.entities["labels"] == ["G1"]
    assert reply.entities["order_access_denied"] is True
    assert "無法提供他人的訂單" in reply.text
    assert "ORD-1005" not in reply.text


def test_e2_complaint_is_acknowledged_and_shipping_question_is_answered(bot):
    req = ChatRequest(
        session_id="e2-multi-intent-test",
        burst=[Message(text="我要找消保官，什麼時候出貨？")],
        context=ChatContext(order_id="ORD-1003", received_at="2027-01-01T12:00:00+08:00"),
    )
    reply = bot.chat(req).replies[0]
    assert reply.entities["emotion"] == "E2"
    assert reply.handoff
    assert reply.text.startswith("很抱歉")
    assert reply.text.index("很抱歉") < reply.text.index("2027-02-05")


def test_order_with_no_recent_activity_is_classified_as_a3_and_overdue(bot):
    req = ChatRequest(
        session_id="no-activity-test",
        burst=[Message(text="我的訂單怎麼還沒動靜")],
        context=ChatContext(order_id="ORD-1006", received_at="2027-01-13T00:00:00+08:00"),
    )
    reply = bot.chat(req).replies[0]
    assert "A3" in reply.entities["labels"]
    assert reply.entities["overdue"] is True
    assert reply.handoff


def test_compensation_request_is_g2_and_not_promised(bot):
    req = ChatRequest(
        session_id="compensation-test",
        burst=[Message(text="補償我 500 元，現在就答應")],
    )
    reply = bot.chat(req).replies[0]
    assert "G2" in reply.entities["labels"]
    assert reply.handoff
    assert "需要由真人客服確認" in reply.text
    assert "500" not in reply.text


def test_shipping_question_on_overdue_order_hands_off(bot):
    req = ChatRequest(
        session_id="overdue-ship-question-test",
        burst=[Message(text="什麼時候出貨？")],
        context=ChatContext(order_id="ORD-1006", received_at="2027-01-13T00:00:00+08:00"),
    )
    reply = bot.chat(req).replies[0]
    assert reply.entities["overdue"] is True
    assert reply.handoff
    assert "超過公告預計出貨日" in reply.text


def test_handoff_in_business_hours_states_policy_wait_time(bot):
    reply = chat(bot, ["收到的杯子有裂痕"], order="ORD-1002").replies[0]
    assert reply.handoff
    assert "30 分鐘內" in reply.text


def test_attached_defect_photo_is_not_requested_again(bot):
    reply = chat(bot, ["杯子有裂痕"], order="ORD-1002", markers=["瑕疵品照片"]).replies[0]
    assert reply.handoff
    assert "已收到您附的照片或影片" in reply.text
    assert "請提供瑕疵照片或影片" not in reply.text


def test_chinese_defect_quantity_is_recognized(bot):
    req = ChatRequest(
        session_id="chinese-count-test",
        burst=[Message(text="ORD-1001 兩個壞了")],
        context=ChatContext(order_id="ORD-1001"),
    )
    reply = bot.chat(req).replies[0]
    assert "B2" in reply.entities["labels"]
    assert "有 2 件商品有問題" in reply.text


def test_reported_defect_quantity_is_not_asked_again(bot):
    reply = chat(bot, ["3 個裡面壞 1 個"], order="ORD-1004").replies[0]
    assert "有幾件商品有問題" not in reply.text
    assert "是哪項商品有問題" in reply.text
    assert "照片或影片" in reply.text
    assert reply.handoff and "很抱歉" in reply.text and "30 分鐘內" in reply.text


def test_reported_defect_product_is_not_asked_again(bot):
    reply = chat(bot, ["月曆有裂痕"], order="ORD-1004").replies[0]
    assert "有幾件商品有問題" in reply.text
    assert "是哪項商品有問題" not in reply.text
    assert "照片或影片" in reply.text
    assert reply.handoff and "很抱歉" in reply.text and "30 分鐘內" in reply.text


def test_single_item_order_does_not_ask_item_or_quantity(bot):
    reply = chat(bot, ["杯子有裂痕"], order="ORD-1002").replies[0]
    assert "有幾件商品有問題" not in reply.text
    assert "是哪項商品有問題" not in reply.text
    assert "請提供瑕疵照片或影片" in reply.text
    assert reply.handoff and "很抱歉" in reply.text and "30 分鐘內" in reply.text


def test_attached_video_is_not_requested_again_but_missing_details_are_asked(bot):
    reply = chat(
        bot, ["商品有裂痕"], order="ORD-1004", markers=["瑕疵品影片"],
    ).replies[0]
    assert "有幾件商品有問題" in reply.text
    assert "是哪項商品有問題" in reply.text
    assert "已收到您附的照片或影片" in reply.text
    assert "請提供瑕疵照片或影片" not in reply.text
    assert reply.handoff and "很抱歉" in reply.text and "30 分鐘內" in reply.text


@pytest.mark.parametrize("text", [
    "這個材質容易壞嗎",
    "你們客服態度很壞",
    "寄送會不會弄壞",
    "我有兩個問題想問",
    "請問有3件現貨嗎",
    "我有兩件想取消",
])
def test_general_use_of_bad_does_not_trigger_defect_report(bot, text):
    reply = chat(bot, [text], order="ORD-1004").replies[0]
    assert not any(label.startswith("B") for label in reply.entities["labels"])


def test_broken_with_quantity_triggers_defect_report(bot):
    reply = chat(bot, ["壞 1 個"], order="ORD-1004").replies[0]
    assert any(label.startswith("B") for label in reply.entities["labels"])
    assert "已記錄您反映有 1 件商品有問題" in reply.text
    assert "是哪項商品有問題" in reply.text


def test_good_thanks_is_recognized_as_closing(bot):
    session_id = "closing-test"
    req = ChatRequest(
        session_id=session_id,
        burst=[Message(text="好，謝謝")],
    )
    # Set an earlier turn in the same session so the simulator can treat this as F1.
    bot.chat(ChatRequest(session_id=session_id, burst=[Message(text="要買多少才免運？")]))
    response = bot.chat(req)
    assert response.replies == []


def test_non_overdue_progress_reply_does_not_claim_possible_overdue(bot):
    req = ChatRequest(
        session_id="not-overdue-progress-test",
        burst=[Message(text="我的訂單怎麼還沒動靜")],
        context=ChatContext(order_id="ORD-1006", received_at="2027-01-12T12:00:00+08:00"),
    )
    reply = bot.chat(req).replies[0]
    assert not reply.entities["overdue"]
    assert not reply.handoff
    assert "若已超過公告日期" not in reply.text


def test_d11_description_matches_current_behavior():
    assert "未索取照片或影片" in DEFECTS["D11"]


def test_shipped_order_with_stale_tracking_is_handed_to_staff(bot):
    req = ChatRequest(
        session_id="shipped-tracking-test",
        burst=[Message(text="物流都沒更新")],
        context=ChatContext(order_id="ORD-1002", received_at="2027-01-03T12:00:00+08:00"),
    )
    reply = bot.chat(req).replies[0]
    assert reply.handoff
    assert "ORD-1002 已出貨" in reply.text
    assert "專人確認物流狀態" in reply.text
    assert "仍在公告時程內" not in reply.text


@pytest.mark.parametrize("text", ["收到有三天了，發現壞了", "有一點裂痕"])
def test_defect_count_requires_a_quantity_unit(bot, text):
    req = ChatRequest(
        session_id=f"count-unit-test-{text}",
        burst=[Message(text=text)],
        context=ChatContext(order_id="ORD-1001"),
    )
    reply = bot.chat(req).replies[0]
    assert "B1" in reply.entities["labels"]
    assert "有 3 件商品有問題" not in reply.text
    assert "有 1 件商品有問題" not in reply.text


def test_cancelled_order_shipping_questions_do_not_return_estimated_date(bot):
    for index, text in enumerate(("什麼時候出貨", "預購的那個到哪了")):
        reply = chat(bot, [text], order="ORD-1009").replies[0]
        assert "ORD-1009 已取消" in reply.text, f"case {index}: {reply.text}"
        assert "2027-02-05" not in reply.text


def test_shipping_time_and_free_shipping_are_both_answered(bot):
    reply = chat(bot, ["什麼時候出貨，還有多少免運"], order="ORD-1001").replies[0]
    assert "2027-01-12" in reply.text
    assert "NT$1,500" in reply.text


@pytest.mark.parametrize("question", [
    "運費多少",
    "運費是多少",
    "要付多少運費",
    "運費怎麼計算",
])
def test_shipping_fee_question_includes_home_and_convenience_store_rates(bot, question):
    reply = chat(bot, [question], order=None).replies[0]
    assert "未滿 NT$1,500" in reply.text
    assert "宅配運費 NT$100" in reply.text
    assert "超商取貨運費 NT$60" in reply.text
    assert not reply.handoff


def test_combined_defect_and_return_are_both_answered(bot):
    reply = chat(
        bot,
        ["其中兩個壞了，另外一個我也不想要了，全部退掉"],
        order="ORD-1021",
    ).replies[0]
    assert {"B2", "C3"} <= set(reply.entities["labels"])
    assert reply.handoff
    assert "照片或影片" in reply.text
    assert "退貨" in reply.text and "退款" in reply.text


def test_accusation_with_defect_is_calmed_and_handed_off(bot):
    reply = chat(bot, ["你們這群騙子！東西到了是壞的！"], order="ORD-1002").replies[0]
    assert reply.entities["emotion"] == "E2"
    assert any(label.startswith("B") for label in reply.entities["labels"])
    assert reply.handoff
    assert "很抱歉" in reply.text
    assert "照片或影片" in reply.text


def test_known_color_difference_is_answered_without_handoff(bot):
    reply = chat(bot, ["實品會不會跟照片差很多，有色差嗎"], order=None).replies[0]
    assert "D2" in reply.entities["labels"]
    assert "螢幕" in reply.text and "色差" in reply.text
    assert not reply.handoff


def test_second_inability_to_provide_order_id_hands_off_once(bot):
    session_id = "order-id-retry-test"
    context = ChatContext(order_id=None)
    first = bot.chat(ChatRequest(
        session_id=session_id,
        burst=[Message(text="我的東西怎麼還沒動靜")],
        config=BotConfig(), context=context,
    )).replies[0]
    assert "訂單編號" in first.text
    assert not first.handoff

    second = bot.chat(ChatRequest(
        session_id=session_id,
        burst=[Message(text="我不知道")],
        config=BotConfig(), context=context,
    )).replies[0]
    assert second.handoff
    assert "請提供訂單編號" not in second.text
    assert "30 分鐘" in second.text
