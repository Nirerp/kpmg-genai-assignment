import json
import shutil
import subprocess
import unittest

import httpx

from kpmg.medical_chat.ui import render_state, send_turn


class MedicalUiTests(unittest.TestCase):
    def test_browser_stage_draws_preview_without_server_round_trip(self):
        import medical_chat_app as app

        stage = getattr(app, "STAGE_TURN", None)
        self.assertIsNotNone(stage)
        if not shutil.which("node"):
            self.skipTest("Node is needed to evaluate the browser-only callback")
        script = """
const stage = eval(process.argv[1]);
const store = new Map();
global.sessionStorage = {getItem: key => store.get(key) || null,
                         setItem: (key, value) => store.set(key, value),
                         removeItem: key => store.delete(key)};
const raw = JSON.stringify({phase:'collect',profile:{},confirmed:false,
                            history:[],transcript:[{role:'assistant',content:'Welcome'}]});
const output = stage('מה <b>ההטבות?</b>', raw,
                     [{role:'assistant',content:[{text:'Welcome',type:'text'}]}]);
if (output.length !== 5 || output[0].length !== 3 ||
    !Array.isArray(output[0][1].content) ||
    !output[0][1].content[0].text.includes('&lt;b&gt;') ||
    !Array.isArray(output[0][2].content) ||
    !output[0][2].content[0].text.includes('chat-loading') ||
    output[2] !== '' || output[3] !== 'מה <b>ההטבות?</b>' ||
    output[4].interactive !== false ||
    JSON.parse(output[1]).history.length !== 0 ||
    JSON.parse(output[1])._request_token !==
        store.get('kpmg-medical-chat-session-pending')) process.exit(1);
"""
        result = subprocess.run(["node", "-e", script, stage],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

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
        chat, raw, _, status, retry_message = send_turn("Hello", "", client)
        state = json.loads(raw)
        self.assertEqual(state["history"], [])
        self.assertEqual(state["transcript"][-2]["content"], "Hello")
        self.assertTrue(state["transcript"][-1]["failed"])
        self.assertEqual(chat[-2]["role"], "user")
        self.assertIn("Hello", chat[-2]["content"])
        self.assertEqual(chat[-1]["role"], "assistant")
        self.assertIn("could not complete", chat[-1]["content"])
        self.assertEqual(retry_message, "Hello")
        self.assertIn("err-42", status)

    def test_successful_retry_replaces_failed_turn_without_duplicate_question(self):
        responses = iter([
            httpx.Response(503, json={"detail": "Unavailable"}),
            httpx.Response(200, json={
                "phase": "collect", "reply": "Please continue.", "profile": {},
                "confirmed": False, "awaiting_confirmation": False,
                "citations": [], "request_id": "req-1",
            }),
        ])
        client = httpx.Client(transport=httpx.MockTransport(
            lambda request: next(responses)), base_url="http://test")
        _, failed_raw, _, _, _ = send_turn("Hello", "", client)
        self.assertTrue(json.loads(failed_raw)["transcript"][-1]["failed"])
        chat, retried_raw, _, _, _ = send_turn("Hello", failed_raw, client)
        state = json.loads(retried_raw)
        self.assertEqual([turn["content"] for turn in state["transcript"]
                          if turn["role"] == "user"], ["Hello"])
        self.assertFalse(any(turn.get("failed") for turn in state["transcript"]))
        self.assertIn("Please continue.", chat[-1]["content"])
        self.assertEqual(state["history"][-2:], [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Please continue."},
        ])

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
        stage_dependency = next(event for event in demo.config["dependencies"]
                                if set(event["targets"]) ==
                                {(send["id"], "click"), (composer["id"], "submit")})
        self.assertEqual(set(stage_dependency["targets"]),
                         {(send["id"], "click"), (composer["id"], "submit")})
        load_events = [event for event in demo.config["dependencies"]
                       if any(target[1] == "load" for target in event["targets"])]
        self.assertEqual(len(load_events), 1)
        self.assertNotIn(chatbot["id"], load_events[0]["outputs"])
        clear_button = next(component for component in demo.config["components"]
                            if component["props"].get("elem_id") == "chat-clear")
        clear_event = next(event for event in demo.config["dependencies"]
                           if event["targets"] == [(clear_button["id"], "click")])
        self.assertEqual(len(clear_event["outputs"]), 17)
        commit_events = [event for event in demo.config["dependencies"]
                         if event["trigger_after"] is not None]
        self.assertEqual(sorted(len(event["outputs"]) for event in commit_events),
                         [5, 8, 11])

    def test_submit_stages_preview_without_queue_before_api_request(self):
        from medical_chat_app import build_app

        demo = build_app()
        chatbot = next(component for component in demo.config["components"]
                       if component.get("type") == "chatbot" and
                       component["props"]["visible"])
        send = next(component for component in demo.config["components"]
                    if component["props"].get("elem_id") == "chat-send")
        composer = next(component for component in demo.config["components"]
                        if component["props"].get("elem_id") == "chat-message")
        stage = next(event for event in demo.config["dependencies"]
                     if set(event["targets"]) ==
                     {(send["id"], "click"), (composer["id"], "submit")})
        self.assertFalse(stage["queue"])
        self.assertFalse(stage["backend_fn"])
        self.assertIn(chatbot["id"], stage["outputs"])
        self.assertIn(send["id"], stage["outputs"])
        backend_id = next(event_id for event_id, event in demo.fns.items()
                          if event.fn is send_turn)
        backend = next(event for event in demo.config["dependencies"]
                       if event["id"] == backend_id)
        self.assertEqual(backend["trigger_after"], stage["id"])
        self.assertNotIn(chatbot["id"], backend["outputs"])

    def test_clearing_session_invalidates_in_flight_api_result(self):
        import medical_chat_app as app

        if not shutil.which("node"):
            self.skipTest("Node is needed to evaluate the browser-only callback")
        script = """
const store = new Map([['kpmg-medical-chat-session-pending', 'old-token']]);
global.sessionStorage = {getItem: key => store.get(key) || null,
                         setItem: (key, value) => store.set(key, value),
                         removeItem: key => store.delete(key)};
const clear = eval(process.argv[1]);
if (clear().length !== 17) process.exit(1);
const commit = eval(process.argv[2]);
const old = commit([{role:'user',content:'old'}],
                   JSON.stringify({_request_token:'old-token'}), '', '', '');
if (old[0].__type__ !== 'update' || old[5].__type__ !== 'update') process.exit(2);
"""
        result = subprocess.run(["node", "-e", script,
                                 app.CLEAR_SESSION, app.COMMIT_SESSION],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)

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
