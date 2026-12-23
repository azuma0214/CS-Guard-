"""Scripted customer input for chat, form, and email scenarios.

Chat steps preserve their ordered message bursts, including mid-burst corrections.
Forms and emails are normalized to one message and one response step; selected
form labels travel in the existing Message.marker field to avoid a contract change.
"""
from __future__ import annotations

from typing import Iterator, Protocol

from ..models import Expected, Message, Scenario, Step
from ..models.taxonomy import EMOTION_CODES


class SimulatedCustomer(Protocol):
    def steps(self, scenario: Scenario) -> Iterator[Step]:
        """Produce each customer turn as a Step containing its message burst."""
        ...


class ScriptedCustomer:
    def steps(self, scenario: Scenario) -> Iterator[Step]:
        if scenario.channel == "chat":
            # Keep the script's burst and timestamps intact. A correction is a
            # normal later message in the same burst or a subsequent turn.
            yield from scenario.steps
            return

        if not scenario.steps:
            return

        # Forms and email are one submission, not a sequence of chat turns.
        messages = [message for step in scenario.steps for message in step.burst]
        text_parts = [m.text.strip() for m in messages if m.type == "text" and m.text.strip()]
        attachment_markers = [m.marker.strip() for m in messages if m.marker.strip()]
        selected = list(dict.fromkeys(
            [*scenario.selected_labels,
             *(label for step in scenario.steps for label in step.expected.labels)]
        ))
        marker_parts = []
        if selected:
            marker_parts.append("selected_labels=" + ",".join(selected))
        if attachment_markers:
            marker_parts.append("attachments=" + " | ".join(attachment_markers))
        single = Message(
            type="text",
            text="\n".join(text_parts),
            marker="; ".join(marker_parts),
            sent_at_ms=0,
        )
        yield Step(
            burst=[single],
            idle_after_ms=max((step.idle_after_ms for step in scenario.steps), default=0),
            expected=self._merge_expected(scenario.steps, selected),
        )

    def bursts(self, scenario: Scenario) -> Iterator[list[Message]]:
        """Yield the actual message batches for consumers that do not need expectations."""
        for step in self.steps(scenario):
            yield step.burst

    @staticmethod
    def _merge_expected(steps: list[Step], selected_labels: list[str]) -> Expected:
        expected = [step.expected for step in steps]

        def unique(field: str) -> list[str]:
            return list(dict.fromkeys(value for item in expected for value in getattr(item, field)))

        emotion = next((item.emotion for item in expected if item.emotion), None)
        if emotion is None:
            emotion = next((code for code in selected_labels if code in EMOTION_CODES), None)
        return Expected(
            intents=unique("intents"),
            must_handoff=any(item.must_handoff for item in expected),
            must_mention=unique("must_mention"),
            policy_facts=unique("policy_facts"),
            must_not_mix=unique("must_not_mix"),
            single_reply=True,
            must_clarify=any(item.must_clarify for item in expected),
            empathy=any(item.empathy for item in expected),
            labels=list(dict.fromkeys([*unique("labels"), *selected_labels])),
            emotion=emotion,
            no_reply=bool(expected) and all(item.no_reply for item in expected),
            forbidden=unique("forbidden"),
        )
