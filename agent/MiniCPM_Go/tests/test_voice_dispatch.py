"""Duplex transport invariants, shared by offline and AArch64 regression runs."""

import asyncio
import json
import time
import unittest
from unittest.mock import Mock, patch

import harness
import live
import protocol


class Receipts(unittest.TestCase):
    def test_budget_keeps_valid_json_and_execution_receipt(self):
        msg = protocol.tool_result("c", dict(id="41", state="queued", data="图" * 2000))
        self.assertLessEqual(len(msg["content"].encode()), 3000)
        receipt = json.loads(msg["content"])
        self.assertEqual((receipt["state"], receipt["id"]), ("queued", "41"))
        self.assertNotIn("data", receipt)

    def test_job_events_are_scoped_and_never_forward_raw_output(self):
        h = harness.Harness("7", foreground=True)
        h.jobs["42"] = "queued"
        row = dict(id="42", sid="6", state="done", output="PRIVATE")
        with self.assertRaises(ValueError):
            h.job_update("42", "queued", row)
        row["sid"] = "7"
        self.assertNotIn("PRIVATE", h.job_update("42", "queued", row))
        self.assertFalse(h.job_update("42", "queued", row))
        self.assertFalse(h.jobs)

    def test_old_question_after_answer_and_unrecognized_state(self):
        agent = harness.VoiceAgent("5")
        agent.job, agent.goal, agent.edge = "26", "example", 2
        old = agent.watch()
        agent.edge = 3
        self.assertIsNone(agent.observation(old, dict(state="done")))
        self.assertEqual(agent.job, "26")
        self.assertIsNone(agent.observation(agent.watch(), dict(state="queued")))
        self.assertIn("排队", agent.status)
        self.assertIsNone(agent.observation(agent.watch(), dict(state="unknown")))
        self.assertEqual(agent.job, "26")


class Duplex(unittest.IsolatedAsyncioTestCase):
    async def run_events(self, events):
        h = harness.Harness("23", foreground=True)
        h.end_turn = Mock()
        engine = live.Live()
        plays = []
        replies = []

        class Media:
            async def sample(self, owner):
                await asyncio.Event().wait()

            async def silence(self):
                plays.append("flush")

            async def play(self, pcm):
                plays.append(pcm)

        class Socket:
            async def recv(self):
                event = next(events)
                if event == "interrupt":
                    engine.interrupt()
                    await asyncio.sleep(0)
                    return json.dumps(next(events))
                if event == "voice":
                    engine._voice_at = time.monotonic() + 0.0001
                    return json.dumps(next(events))
                return json.dumps(event)

            async def send(self, data):
                replies.append(json.loads(json.loads(data)["content"]))

        engine.active = True
        engine.loop = asyncio.get_running_loop()
        engine.media = Media()
        with patch.object(live, "decode_audio", side_effect=lambda pcm: pcm):
            await asyncio.wait_for(engine.converse(Socket(), h, engine.media), 1)
        return plays, [c.args[0] for c in h.end_turn.call_args_list], replies

    async def test_manual_cut_drops_late_speech_and_final_text(self):
        events = [
            dict(type="response.spoken.delta", audio="start"),
            "interrupt",
            dict(type="response.non_spoken.end", reason="eos"),
            dict(type="response.spoken.delta", audio="late"),
            dict(type="response.spoken.end", reason="turn_eos", full_text="old"),
            dict(type="response.spoken.delta", audio="new"),
            dict(type="response.spoken.end", reason="turn_eos", full_text="new"),
            dict(type="session.closed"),
        ]
        plays, turns, _ = await self.run_events(iter(events))
        self.assertEqual(plays, ["start", "flush", "new"])
        self.assertEqual(turns, ["", "new"])

    async def test_slots_do_not_cut_speech_but_listening_with_local_voice_does(self):
        events = [
            dict(type="response.spoken.delta", audio="one"),
            dict(type="response.spoken.end", reason="slot_eos"),
            dict(type="response.spoken.delta", audio="two"),
            "voice",
            dict(type="response.spoken.end", reason="listen"),
            dict(type="response.spoken.delta", audio="answer"),
            dict(type="session.closed"),
        ]
        plays, _, _ = await self.run_events(iter(events))
        self.assertEqual(plays, ["one", "two", "flush", "answer"])

    async def test_replayed_call_id_cannot_acquire_another_meaning(self):
        call = dict(type="response.tool_call.done", tool_call_id="x")
        a = dict(call, call=dict(name="go_info", arguments={}))
        b = dict(call, call=dict(name="go_files", arguments=dict(op="list")))
        events = [a, a, b, dict(type="session.closed")]
        with patch.object(harness.Harness, "invoke", return_value={"message": "ok"}) as invoke:
            _, _, replies = await self.run_events(iter(events))
        self.assertEqual(invoke.call_count, 1)
        self.assertEqual(replies[:2], [{"message": "ok"}] * 2)
        self.assertIn("error", replies[-1])

    async def test_rejected_tool_frame_cannot_end_a_video_reply(self):
        events = [
            dict(type="response.tool_call.done", error="parse error"),
            dict(type="response.tool_call.done", tool_call_id="bad", call=["go_agent"]),
            dict(type="response.spoken.delta", audio="after"),
            dict(type="session.closed"),
        ]
        with patch.object(harness.Harness, "invoke") as invoke:
            played, _, replies = await self.run_events(iter(events))
        invoke.assert_not_called()
        self.assertEqual(played, ["after"])
        self.assertIn("error", replies[0])


if __name__ == "__main__":
    unittest.main()
