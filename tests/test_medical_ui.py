import json
import unittest

import httpx

from kpmg.medical_chat.ui import render_state, send_turn


class MedicalUiTests(unittest.TestCase):
    def test_turn_sends_client_state_and_keeps_citations(self):
        seen = []

        def respond(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={
                "phase": "qa", "reply": "Covered [1]", "profile": {"hmoName": "מכבי"},
                "confirmed": True, "awaiting_confirmation": False,
                "citations": [{"source_id": "maccabi:1", "source_file": "services.html",
                               "source_row": 1, "service": "Dental", "hmo": "מכבי",
                               "tier": "זהב", "excerpt": "Covered service"}],
                "request_id": "req-123",
            })

        client = httpx.Client(transport=httpx.MockTransport(respond),
                              base_url="http://test")
        initial = {"phase": "qa", "confirmed": True,
                   "profile": {"hmoName": "מכבי"},
                   "history": [{"role": "user", "content": "Earlier"}],
                   "transcript": [], "citations": [], "_request_token": "turn-7"}
        _, raw, sources, status, _ = send_turn("Dental?", json.dumps(initial), client)
        state = json.loads(raw)
        self.assertEqual(seen[0]["history"], [{"role": "user", "content": "Earlier"}])
        self.assertEqual(seen[0]["profile"], {"hmoName": "מכבי"})
        self.assertEqual(state["history"][-2:], [
            {"role": "user", "content": "Dental?"},
            {"role": "assistant", "content": "Covered [1]"}])
        self.assertEqual(state["_request_token"], "turn-7")
        self.assertIn("Covered service", sources)
        self.assertIn("req-123", status)

    def test_collection_transition_resets_qa_context_but_preserves_transcript(self):
        def respond(request):
            return httpx.Response(200, json={
                "phase": "qa", "reply": "Confirmed", "profile": {"age": 35},
                "confirmed": True, "awaiting_confirmation": False,
                "citations": [], "request_id": "req-456",
            })

        client = httpx.Client(transport=httpx.MockTransport(respond),
                              base_url="http://test")
        initial = {"phase": "collect", "confirmed": False,
                   "profile": {"age": 35}, "history": [{"role": "user", "content": "ID 123"}],
                   "transcript": [{"role": "user", "content": "ID 123"}],
                   "citations": [], "awaiting_confirmation": True}
        _, raw, _, _, _ = send_turn("Yes", json.dumps(initial), client)
        state = json.loads(raw)
        self.assertEqual(state["history"], [])
        self.assertEqual(len(state["transcript"]), 3)
        self.assertEqual(state["phase"], "qa")

    def test_each_answer_keeps_its_own_sources_in_chat(self):
        replies = iter([
            ("Dental coverage [1]", "Dental", "dental.html", "Dental benefit"),
            ("Optometry coverage [1]", "Optometry", "optometry.html", "Eye benefit"),
        ])

        def respond(request):
            reply, service, filename, excerpt = next(replies)
            return httpx.Response(200, json={
                "phase": "qa", "reply": reply, "profile": {"hmoName": "מכבי"},
                "confirmed": True, "awaiting_confirmation": False,
                "citations": [{"source_id": filename, "source_file": filename,
                               "source_row": 2, "service": service, "hmo": "מכבי",
                               "tier": "זהב", "excerpt": excerpt}],
                "request_id": "req-1",
            })

        client = httpx.Client(transport=httpx.MockTransport(respond),
                              base_url="http://test")
        first_chat, first_raw, _, _, _ = send_turn("Dental?", "", client)
        second_chat, second_raw, _, _, _ = send_turn("Optometry?", first_raw, client)

        self.assertIn("Dental benefit", first_chat[1]["content"])
        self.assertIn("Dental benefit", second_chat[1]["content"])
        self.assertNotIn("Eye benefit", second_chat[1]["content"])
        self.assertIn("Eye benefit", second_chat[3]["content"])
        self.assertNotIn("Dental benefit", second_chat[3]["content"])
        restored, _, _, _ = render_state(second_raw)
        self.assertEqual(restored, second_chat)

    def test_http_error_does_not_advance_client_state(self):
        client = httpx.Client(transport=httpx.MockTransport(
            lambda request: httpx.Response(503, json={"detail": "Unavailable"},
                                           headers={"X-Request-ID": "err-42"})),
            base_url="http://test")
        _, raw, _, status, _ = send_turn("Hello", "", client)
        self.assertEqual(json.loads(raw)["history"], [])
        self.assertIn("err-42", status)

    def test_render_state_rejects_corrupt_browser_data(self):
        chat, _, _, status = render_state("not-json")
        self.assertEqual(chat, [])
        self.assertIn("reset", status.lower())

    def test_gradio_page_exposes_chat_without_server_side_state(self):
        from medical_chat_app import build_app

        demo = build_app()
        names = {component.get("type") for component in demo.config["components"]}
        self.assertIn("chatbot", names)
        self.assertNotIn("state", names)
        chatbot = next(component for component in demo.config["components"]
                       if component.get("type") == "chatbot")
        self.assertEqual(chatbot["props"]["buttons"], [])
        send_events = [event for event in demo.fns.values() if event.fn is send_turn]
        self.assertEqual(len(send_events), 1)
        self.assertIsNone(send_events[0].concurrency_limit)
        load_events = [event for event in demo.config["dependencies"]
                       if any(target[1] == "load" for target in event["targets"])]
        self.assertEqual(len(load_events), 1)
        self.assertNotIn(chatbot["id"], load_events[0]["outputs"])
        clear_event = next(event for event in demo.config["dependencies"]
                           if event["targets"][0][1] == "click" and
                           not event["backend_fn"] and not event["trigger_after"])
        self.assertEqual(len(clear_event["outputs"]), 14)
        commit_events = [event for event in demo.config["dependencies"]
                         if event["trigger_after"] is not None]
        self.assertEqual(sorted(len(event["outputs"]) for event in commit_events),
                         [8, 10])

    def test_chat_layout_fills_viewport_and_hides_old_sources_panel(self):
        from medical_chat_app import build_app

        config = build_app().config
        visible_chat = next(component for component in config["components"]
                            if component["type"] == "chatbot"
                            and component["props"]["visible"])
        old_sources = next(component for component in config["components"]
                           if component["props"].get("elem_id") == "sources")
        composer = next(component for component in config["components"]
                        if component["props"].get("elem_id") == "chat-message")
        self.assertTrue(config["fill_height"])
        self.assertIn("dvh", visible_chat["props"]["height"])
        self.assertFalse(old_sources["props"]["visible"])
        self.assertEqual(visible_chat["props"]["label"], "Conversation")
        self.assertEqual(composer["props"]["label"], "Your message / ההודעה שלך")


if __name__ == "__main__":
    unittest.main()
