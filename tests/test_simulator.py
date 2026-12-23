from app.core.simulator import ScriptedCustomer
from app.models import Scenario


def test_chat_keeps_consecutive_messages_and_correction_order():
    scenario = Scenario(
        id="SIM-CHAT", title="連發後改口", channel="chat",
        steps=[{"burst": [
            {"text": "我要取消訂單", "sent_at_ms": 0},
            {"text": "等等，我是想改地址", "sent_at_ms": 900},
        ]}],
    )

    step = next(ScriptedCustomer().steps(scenario))
    assert [message.text for message in step.burst] == ["我要取消訂單", "等等，我是想改地址"]
    assert [message.sent_at_ms for message in step.burst] == [0, 900]


def test_form_is_one_message_and_keeps_selected_labels_and_attachments():
    scenario = Scenario(
        id="SIM-FORM", title="瑕疵表單", channel="form", selected_labels=["B1", "C1"],
        steps=[{"burst": [
            {"text": "杯子有裂痕"},
            {"type": "image_marker", "marker": "瑕疵品照片"},
        ], "expected": {"labels": ["G1"]}}],
    )

    step = next(ScriptedCustomer().steps(scenario))
    assert len(step.burst) == 1
    assert step.burst[0].text == "杯子有裂痕"
    assert "selected_labels=B1,C1" in step.burst[0].marker
    assert "G1" not in step.burst[0].marker
    assert "瑕疵品照片" in step.burst[0].marker
    assert step.expected.labels == ["G1", "B1", "C1"]


def test_email_steps_are_collapsed_to_one_submission():
    scenario = Scenario(
        id="SIM-EMAIL", title="Email", channel="email",
        steps=[{"burst": [{"text": "訂單 ORD-1001"}]}, {"burst": [{"text": "請問何時出貨？"}]}],
    )

    steps = list(ScriptedCustomer().steps(scenario))
    assert len(steps) == 1
    assert len(steps[0].burst) == 1
    assert steps[0].burst[0].text == "訂單 ORD-1001\n請問何時出貨？"
