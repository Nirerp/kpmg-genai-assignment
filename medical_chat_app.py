"""Gradio client for the stateless medical-services chat API."""

import os

import gradio as gr

from kpmg.medical_chat.ui import render_state, send_turn


STORAGE_KEY = "kpmg-medical-chat-session"
DEFAULT_BROWSER_STATE = ('{"phase":"collect","profile":{},"confirmed":false,'
                         '"awaiting_confirmation":false,"history":[],"transcript":[],'
                         '"citations":[]}')
READ_SESSION = """(message, raw) => {
    let state;
    try {
        state = JSON.parse(sessionStorage.getItem('__KEY__') || '__DEFAULT__');
        if (!Array.isArray(state.history) || !Array.isArray(state.transcript))
            throw new Error('Invalid state');
    } catch (_) {
        sessionStorage.removeItem('__KEY__');
        state = JSON.parse('__DEFAULT__');
    }
    const token = crypto.randomUUID();
    sessionStorage.setItem('__KEY__-pending', token);
    state._request_token = token;
    return [message, JSON.stringify(state)];
}""".replace("__KEY__", STORAGE_KEY).replace("__DEFAULT__", DEFAULT_BROWSER_STATE)
COMMIT_SESSION = f"""(chat, raw, sources, status, message) => {{
    const state = JSON.parse(raw);
    if (state._request_token !== sessionStorage.getItem('{STORAGE_KEY}-pending')) {{
        const skip = {{__type__: 'update'}};
        return [skip, skip, skip, skip, skip, [], '', '', '', ''];
    }}
    sessionStorage.removeItem('{STORAGE_KEY}-pending');
    delete state._request_token;
    const clean = JSON.stringify(state);
    sessionStorage.setItem('{STORAGE_KEY}', clean);
    return [chat, clean, sources, status, message, [], '', '', '', ''];
}}"""
LOAD_SESSION = """(raw) => {
    let state;
    try {
        state = JSON.parse(sessionStorage.getItem('__KEY__') || '__DEFAULT__');
        if (!Array.isArray(state.history) || !Array.isArray(state.transcript))
            throw new Error('Invalid state');
    } catch (_) {
        sessionStorage.removeItem('__KEY__');
        state = JSON.parse('__DEFAULT__');
    }
    const token = crypto.randomUUID();
    sessionStorage.setItem('__KEY__-pending', token);
    state._request_token = token;
    return JSON.stringify(state);
}""".replace("__KEY__", STORAGE_KEY).replace("__DEFAULT__", DEFAULT_BROWSER_STATE)
COMMIT_LOAD = f"""(chat, raw, sources, status) => {{
    const state = JSON.parse(raw);
    if (state._request_token !== sessionStorage.getItem('{STORAGE_KEY}-pending')) {{
        const skip = {{__type__: 'update'}};
        return [skip, skip, skip, skip, [], '', '', ''];
    }}
    sessionStorage.removeItem('{STORAGE_KEY}-pending');
    delete state._request_token;
    const clean = JSON.stringify(state);
    sessionStorage.setItem('{STORAGE_KEY}', clean);
    return [chat, clean, sources, status, [], '', '', ''];
}}"""
CLEAR_SESSION = f"""() => {{
    sessionStorage.removeItem('{STORAGE_KEY}-pending');
    sessionStorage.removeItem('{STORAGE_KEY}');
    return [[], '', '', 'Collecting details', '', [], '', '', '', '',
            [], '', '', ''];
}}"""

CSS = """
body, .gradio-container { background: #edf5fc !important; color: #172d4a; }
.gradio-container { max-width: 980px !important; margin: auto !important; }
#hero { background: linear-gradient(120deg,#00338d,#005eb8); color: white;
        padding: 1.5rem 2rem; border-radius: 14px; margin-bottom: 1rem; }
#hero h1, #hero p { color: white; margin: 0.3rem 0; }
#sources { background: white; border: 1px solid #d2e3f4; border-radius: 12px;
           padding: 1rem 1.25rem; min-height: 90px; }
"""


def build_app() -> gr.Blocks:
    with gr.Blocks(title="Medical services assistant") as demo:
        gr.HTML("<div id='hero'><h1>Medical services assistant</h1>"
                "<p>Ask in Hebrew or English. First, tell me about your health fund "
                "membership.</p></div>")
        status = gr.Markdown("Collecting details")
        chat = gr.Chatbot(height=450, label="Conversation", buttons=[])
        with gr.Row():
            message = gr.Textbox(label="Your message / ההודעה שלך", lines=2,
                                 placeholder="Tell me about yourself, or ask a question…",
                                 scale=7)
            send = gr.Button("Send", variant="primary", scale=1)
        clear = gr.Button("Clear this session", variant="secondary")
        gr.Markdown("### Sources for the latest answer")
        sources = gr.HTML("No sources for this turn.", elem_id="sources")
        state = gr.Textbox(visible=False, label="Browser session data")
        pending_chat = gr.Chatbot(visible=False, buttons=[])
        pending_state = gr.Textbox(visible=False)
        pending_sources = gr.Textbox(visible=False)
        pending_status = gr.Textbox(visible=False)
        pending_message = gr.Textbox(visible=False)
        load_chat = gr.Chatbot(visible=False, buttons=[])
        load_state = gr.Textbox(visible=False)
        load_sources = gr.Textbox(visible=False)
        load_status = gr.Textbox(visible=False)

        restored = demo.load(render_state, inputs=[state],
                             outputs=[load_chat, load_state,
                                      load_sources, load_status],
                             js=LOAD_SESSION)
        restored.then(fn=None, inputs=[load_chat, load_state,
                                       load_sources, load_status],
                      outputs=[chat, state, sources, status, load_chat,
                               load_state, load_sources, load_status],
                      js=COMMIT_LOAD, queue=False)

        event = send.click(send_turn, inputs=[message, state],
                           outputs=[pending_chat, pending_state, pending_sources,
                                    pending_status, pending_message],
                           js=READ_SESSION, show_progress="minimal",
                           trigger_mode="once", concurrency_limit=None)
        event.then(fn=None, inputs=[pending_chat, pending_state, pending_sources,
                                    pending_status, pending_message],
                   outputs=[chat, state, sources, status, message,
                            pending_chat, pending_state, pending_sources,
                            pending_status, pending_message],
                   js=COMMIT_SESSION, queue=False)
        clear.click(fn=None, inputs=[],
                    outputs=[chat, state, sources, status, message,
                             pending_chat, pending_state, pending_sources,
                             pending_status, pending_message, load_chat,
                             load_state, load_sources, load_status],
                    js=CLEAR_SESSION, queue=False)
    return demo


if __name__ == "__main__":
    build_app().launch(server_name="127.0.0.1",
                       server_port=int(os.getenv("MEDICAL_CHAT_UI_PORT", "7860")), css=CSS,
                       theme=gr.themes.Base(primary_hue="blue", neutral_hue="slate"))
