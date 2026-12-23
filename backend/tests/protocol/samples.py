"""One instance of every message in both unions.

The round-trip tests are only as exhaustive as this file, so
``test_roundtrip.py`` asserts that its keys cover ``SERVER_TAGS`` and
``CLIENT_TAGS`` exactly — a new message with no sample fails the suite.
"""

from __future__ import annotations

import msgspec

from chainlit.protocol import client as c, server as s
from chainlit.protocol.codec import ErrorCode
from chainlit.protocol.payloads import (
    Action,
    ArtifactAddress,
    ArtifactCard,
    ArtifactCount,
    ArtifactFact,
    ArtifactLimits,
    ArtifactNode,
    ArtifactThumb,
    ArtifactTopic,
    AskElementReply,
    AskFileSpec,
    CustomElement,
    Feedback,
    FileRef,
    SidebarSlotRef,
    Step,
    StepPatch,
    TextElement,
    Thread,
    Wait,
)

SAMPLE_STEP = Step(
    id="4d8f0e5e-0b3a-4a1e-8a1f-1f0f3a2b9c11",
    output="hello",
    name="Assistant",
    type="assistant_message",
    thread_id="thread-1",
    parent_id=None,
    created_at="2026-08-27T10:00:00Z",
    streaming=True,
    show_input="python",
    metadata={"favorite": True},
    feedback=Feedback(value=1, for_id="4d8f", comment="good"),
    wait=Wait(texts=["thinking", "still thinking"], interval_ms=3000, loop=True),
)

# A patch is deliberately *not* a full step: it sets a couple of fields,
# turns one boolean explicitly off, and stays silent about everything else.
SAMPLE_STEP_PATCH = StepPatch(
    id=SAMPLE_STEP.id,
    output="hello there",
    streaming=False,
    wait=None,
)

SAMPLE_ACTION = Action(
    id="action-1",
    name="confirm",
    payload={"answer": "yes"},
    label="Confirm",
    tooltip="Go ahead",
    icon="check",
    for_id=SAMPLE_STEP.id,
)

# Every nested field off its default, or the round-trip of an omitted field
# proves nothing: a field the decoder mis-spelled would come back as the
# default it never left.
SAMPLE_ARTIFACTS = s.ArtifactsState(
    topics=[
        ArtifactTopic(id="T1", title="Phone"),
        ArtifactTopic(id="T2", title="Cases", related=["T1"]),
    ],
    artifacts=[
        ArtifactNode(
            id="A1",
            topic="T1",
            kind="search_photo",
            title="Phone",
            status="ready",
            summary="20 cards, ¥410-980",
            slot="art-A1",
            badge="20",
            card=ArtifactCard(
                kind_label="Photo search",
                progress=0.7,
                progress_text="Searching the catalogue",
                facts=[ArtifactFact(label="cards", value="20")],
                thumbs=[ArtifactThumb(url="/public/thumbs/phone-1.svg", price="¥410")],
                more=16,
                actions=[
                    Action(
                        id="act-A1",
                        name="shortlist",
                        payload={"aid": "A1"},
                        label="Build a shortlist",
                        variant="primary",
                    )
                ],
            ),
            card_step="step-card-A1",
        ),
        ArtifactNode(
            id="A1.1",
            topic="T1",
            kind="shortlist",
            title="Shortlist",
            parent="A1",
            status="partial",
        ),
    ],
    active=ArtifactAddress(topic="T1", aid="A1.1"),
    limits=ArtifactLimits(
        topics=ArtifactCount(used=2, max=3),
        searches=ArtifactCount(used=1, max=6),
        artifacts=ArtifactCount(used=2),
    ),
    rev=4,
)

SAMPLE_THREAD = Thread(
    id="thread-1",
    created_at="2026-08-27T09:00:00Z",
    name="A chat",
    user_identifier="someone@example.com",
    parent_thread_id="thread-0",
    tags=["profile:default"],
    metadata={"chat_profile": "default"},
    steps=[SAMPLE_STEP],
    elements=[TextElement(id="el-1", name="notes", language="python")],
)


SERVER_SAMPLES: dict[str, s.ServerMsg] = {
    "session.ready": s.SessionReady(
        session_id="session-1",
        thread_id="thread-1",
        chat_profile="default",
        restored=True,
    ),
    "error": s.Error(
        code=ErrorCode.ASK_SLOT_BUSY.value,
        message="An ask is already pending",
        detail={"stepId": SAMPLE_STEP.id},
    ),
    "hb": s.Heartbeat(seq=7),
    "reload": s.Reload(),
    # The card step of an artifact: the one place `artifact` is set.
    "step.upsert": s.StepUpsert(
        step=msgspec.structs.replace(SAMPLE_STEP, artifact="A1")
    ),
    "step.update": s.StepUpdate(step=SAMPLE_STEP_PATCH),
    "step.delete": s.StepDelete(step_id=SAMPLE_STEP.id),
    "step.stream.start": s.StepStreamStart(step=SAMPLE_STEP),
    "step.stream.token": s.StepStreamToken(
        id=SAMPLE_STEP.id, token="tok", is_sequence=True
    ),
    "element.upsert": s.ElementUpsert(
        element=CustomElement(id="el-2", name="widget", props={"count": 3})
    ),
    "element.remove": s.ElementRemove(id="el-2"),
    "action.add": s.ActionAdd(action=SAMPLE_ACTION),
    "action.remove": s.ActionRemove(id=SAMPLE_ACTION.id),
    "ask.start": s.AskStart(
        spec=AskFileSpec(
            step_id=SAMPLE_STEP.id,
            timeout=120,
            accept={"image/*": [".png", ".jpg"]},
            max_files=3,
            max_size_mb=10,
        ),
        step=SAMPLE_STEP,
    ),
    "ask.end": s.AskEnd(step_id=SAMPLE_STEP.id, reason="timeout"),
    "task.indicator": s.TaskIndicator(running=True),
    "thread.resume": s.ThreadResume(thread=SAMPLE_THREAD),
    "thread.first_interaction": s.ThreadFirstInteraction(
        interaction="resume", thread_id="thread-1"
    ),
    "thread.renamed": s.ThreadRenamed(thread_id="thread-1", name="Ceramic mug"),
    "thread.parent": s.ThreadParent(parent_thread_id="thread-0"),
    "thread.open": s.ThreadOpen(thread_id="thread-0", keep_transcript=False),
    "session.handoff": s.SessionHandoff(
        chat_profile="fast",
        next_thread_id="thread-2",
        keep_transcript=True,
        has_transit_message=True,
    ),
    "sidebar.state": s.SidebarState(
        slots=[
            SidebarSlotRef(
                id="sources",
                title="Sources",
                element_ids=["el-3", "el-4"],
            ),
            SidebarSlotRef(id="board", title="Board", closable=False, canvas=True),
        ],
        active="sources",
        visible=True,
        rev=7,
    ),
    "composer.state": s.ComposerState(
        placeholder="Add a correction", hint="**41** of 60 left"
    ),
    "artifacts.state": SAMPLE_ARTIFACTS,
    "toast": s.Toast(message="Saved", type="success"),
    "account.badge": s.AccountBadge(count=3),
}


CLIENT_SAMPLES: dict[str, c.ClientMsg] = {
    "hello": c.Hello(
        client_type="teams",
        device="mobile",
        thread_id="thread-1",
        chat_profile="default",
        user_env={"OPENAI_API_KEY": "x"},
        page_load=True,
    ),
    "hb.ack": c.HeartbeatAck(seq=7),
    "session.clear": c.SessionClear(),
    "stop": c.Stop(),
    "message.send": c.MessageSend(
        message=SAMPLE_STEP,
        file_references=[FileRef(id="file-1")],
        address=ArtifactAddress(topic="T2", aid="A2"),
    ),
    "ask.reply": c.AskReply(
        step_id=SAMPLE_STEP.id,
        value=AskElementReply(submitted=True, props={"choice": "b"}),
    ),
    "sidebar.user": c.SidebarUser(op="preview", element_id="el-3", rev=7),
    "artifacts.user": c.ArtifactsUser(op="open", topic="T1", aid="A1", rev=4),
}
