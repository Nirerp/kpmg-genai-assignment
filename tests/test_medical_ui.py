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
        self.assertEqual(status, "Q&A")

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

        first_answer = next(turn["content"] for turn in first_chat
                            if "Dental coverage" in turn["content"])
        second_answers = [turn["content"] for turn in second_chat
                          if "coverage" in turn["content"]]
        self.assertIn("Dental benefit", first_answer)
        self.assertIn("Dental benefit", second_answers[0])
        self.assertNotIn("Eye benefit", second_answers[0])
        self.assertIn("Eye benefit", second_answers[1])
        self.assertNotIn("Dental benefit", second_answers[1])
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
        self.assertEqual(len(chat), 1)
        self.assertEqual(chat[0]["role"], "assistant")
        self.assertIn("reset", status.lower())

    def test_new_tab_greets_in_both_languages_without_sending_history_to_api(self):
        chat, raw, _, status = render_state("")
        state = json.loads(raw)
        self.assertEqual(status, "Collecting details")
        self.assertEqual(len(chat), 1)
        self.assertEqual(chat[0]["role"], "assistant")
        self.assertIn("all your details in one message", chat[0]["content"])
        self.assertIn("כל הפרטים בהודעה אחת", chat[0]["content"])
        self.assertEqual(state["history"], [])

        seen = []

        def respond(request):
            seen.append(json.loads(request.content))
            return httpx.Response(200, json={
                "phase": "collect", "reply": "Please confirm these details.",
                "profile": {"firstName": "Dina", "lastName": "Levi"},
                "confirmed": False, "awaiting_confirmation": True,
                "citations": [], "request_id": "req-welcome",
            })

        client = httpx.Client(transport=httpx.MockTransport(respond),
                              base_url="http://test")
        _, updated_raw, _, _, _ = send_turn("All my details", raw, client)
        self.assertEqual(seen[0]["history"], [])
        self.assertEqual(json.loads(updated_raw)["transcript"][0]["role"], "assistant")

    def test_chat_renders_hebrew_punctuation_and_sources_in_message_direction(self):
        state = {"phase": "qa", "profile": {}, "confirmed": True,
                 "history": [], "transcript": [
                     {"role": "user", "content": "מה ההטבה?"},
                     {"role": "assistant", "content": "יש הנחה של 75% [1].",
                      "citations": [{"service": "דיקור סיני", "source_file":
                                     "alternative_services.html", "source_row": 1,
                                     "excerpt": "75% הנחה, עד 18 טיפולים בשנה"}]},
                 ], "citations": []}
        chat, _, _, _ = render_state(json.dumps(state, ensure_ascii=False))
        self.assertIn('dir="auto">מה ההטבה?</div>', chat[0]["content"])
        self.assertIn('dir="auto">יש הנחה של 75%', chat[1]["content"])
        self.assertIn("<bdi dir='ltr'>[1]</bdi>", chat[1]["content"])
        self.assertIn("מקורות", chat[1]["content"])
        self.assertIn("<ol dir='rtl'>", chat[1]["content"])
        self.assertIn("alternative_services.html", chat[1]["content"])

    def test_chat_escapes_untrusted_message_and_source_text(self):
        state = {"phase": "qa", "profile": {}, "confirmed": True,
                 "history": [], "transcript": [
                     {"role": "user", "content": "<script>alert(1)</script>"},
                     {"role": "assistant", "content": "Answer [1]",
                      "citations": [{"service": "<img src=x>",
                                     "source_file": "services.html", "source_row": 1,
                                     "excerpt": "<script>alert(2)</script>"}]},
                 ], "citations": []}
        chat, _, _, _ = render_state(json.dumps(state))
        self.assertNotIn("<script>", str(chat))
        self.assertNotIn("<img src=x>", str(chat))
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", chat[0]["content"])

    def test_gradio_page_exposes_chat_without_server_side_state(self):
        from medical_chat_app import build_app

        demo = build_app()
        names = {component.get("type") for component in demo.config["components"]}
        self.assertIn("chatbot", names)
        self.assertNotIn("state", names)
        chatbot = next(component for component in demo.config["components"]
                       if component.get("type") == "chatbot")
        self.assertEqual(chatbot["props"]["buttons"], [])
        send_events = [(event_id, event) for event_id, event in demo.fns.items()
                       if event.fn is send_turn]
        self.assertEqual(len(send_events), 1)
        self.assertIsNone(send_events[0][1].concurrency_limit)
        composer = next(component for component in demo.config["components"]
                        if component["props"].get("elem_id") == "chat-message")
        send = next(component for component in demo.config["components"]
                    if component["props"].get("elem_id") == "chat-send")
        send_dependency = next(event for event in demo.config["dependencies"]
                               if event["id"] == send_events[0][0])
        self.assertEqual(set(send_dependency["targets"]),
                         {(send["id"], "click"), (composer["id"], "submit")})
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
