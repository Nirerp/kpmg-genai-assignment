"""Gradio client for the stateless medical-services chat API."""

import json
import os

import gradio as gr

from kpmg.medical_chat.ui import DEFAULT_STATE, render_state, send_turn


STORAGE_KEY = "kpmg-medical-chat-session"
DEFAULT_BROWSER_STATE = json.dumps(DEFAULT_STATE, ensure_ascii=False)
DEFAULT_BROWSER_STATE_JS = json.dumps(DEFAULT_BROWSER_STATE, ensure_ascii=False)
DEFAULT_CHAT_JSON = json.dumps(render_state("")[0], ensure_ascii=False)
STAGE_TURN = r"""(message, raw, chat) => {
    const key = '__KEY__';
    let state;
    try {
        state = JSON.parse(sessionStorage.getItem(key) || __DEFAULT__);
        if (!Array.isArray(state.history) || !Array.isArray(state.transcript))
            throw new Error('Invalid state');
    } catch (_) {
        sessionStorage.removeItem(key);
        state = JSON.parse(__DEFAULT__);
    }
    const skip = {__type__: 'update'};
    if (!message?.trim()) return [skip, skip, skip, '', skip];
    if (sessionStorage.getItem(key + '-pending')) {
        return [skip, JSON.stringify({_request_token: 'stale'}), skip, '', skip];
    }
    const token = crypto.randomUUID();
    sessionStorage.setItem(key + '-pending', token);
    state._request_token = token;
    const cleanMessage = message.trim();
    const escaped = cleanMessage.replace(/[&<>"']/g, (character) =>
        ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[character]))
        .replace(/\n/g, '<br>');
    const preview = [...(Array.isArray(chat) ? chat : []),
        {role: 'user', metadata: null, options: null,
         content: [{type: 'text', text: `<div class="chat-text" dir="auto">${escaped}</div>`}]},
        {role: 'assistant', metadata: null, options: null,
         content: [{type: 'text', text: `<div class="chat-text chat-loading" dir="auto"
            role="status" aria-live="polite">...</div>`}]}];
    return [preview, JSON.stringify(state), '', cleanMessage,
            {__type__: 'update', interactive: false}];
}""".replace("__KEY__", STORAGE_KEY).replace("__DEFAULT__", DEFAULT_BROWSER_STATE_JS)
COMMIT_SESSION = f"""(chat, raw, sources, status, message) => {{
    const state = JSON.parse(raw);
    if (state._request_token !== sessionStorage.getItem('{STORAGE_KEY}-pending')) {{
        const skip = {{__type__: 'update'}};
        return [skip, skip, skip, skip, skip, skip, [], '', '', '', ''];
    }}
    sessionStorage.removeItem('{STORAGE_KEY}-pending');
    delete state._request_token;
    const clean = JSON.stringify(state);
    sessionStorage.setItem('{STORAGE_KEY}', clean);
    return [chat, clean, sources, status, message,
            {{__type__: 'update', interactive: true}}, [], '', '', '', ''];
}}"""
LOAD_SESSION = """(raw) => {
    const composer = document.querySelector('#chat-message textarea');
    if (composer) composer.setAttribute('dir', 'auto');
    if (!window.__kpmgChatEnterBound) {
        document.addEventListener('keydown', (event) => {
            if (!event.target?.matches?.('#chat-message textarea') ||
                    event.key !== 'Enter') return;
            if (event.isComposing || event.keyCode === 229) {
                event.stopImmediatePropagation();
                return;
            }
            if (!event.shiftKey && (event.ctrlKey || event.altKey || event.metaKey))
                return;
            event.preventDefault();
            event.stopImmediatePropagation();
            if (event.shiftKey) {
                const textarea = event.target;
                textarea.setRangeText('\\n', textarea.selectionStart,
                                      textarea.selectionEnd, 'end');
                textarea.dispatchEvent(new Event('input', {bubbles: true}));
            } else if (!event.repeat) {
                document.querySelector('#chat-send')?.click();
            }
        }, true);
        window.__kpmgChatEnterBound = true;
    }
    let state;
    try {
        state = JSON.parse(sessionStorage.getItem('__KEY__') || __DEFAULT__);
        if (!Array.isArray(state.history) || !Array.isArray(state.transcript))
            throw new Error('Invalid state');
    } catch (_) {
        sessionStorage.removeItem('__KEY__');
        state = JSON.parse(__DEFAULT__);
    }
    const token = crypto.randomUUID();
    sessionStorage.setItem('__KEY__-pending', token);
    state._request_token = token;
    return JSON.stringify(state);
}""".replace("__KEY__", STORAGE_KEY).replace("__DEFAULT__", DEFAULT_BROWSER_STATE_JS)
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
    return [{DEFAULT_CHAT_JSON}, '', '', 'Collecting details', '',
            {{__type__: 'update', interactive: true}}, [], '', '', '', '',
            [], '', '', '', '', ''];
}}"""

CSS = """
:root {
    --chat-blue: #00338d;
    --chat-blue-hover: #005eb8;
    --chat-text: #183153;
    --chat-muted: #5d718c;
    --chat-border: #d6e3f0;
}
body, .gradio-container {
    background: #f3f8fd !important;
    color: var(--chat-text) !important;
}
.gradio-container {
    max-width: none !important;
    width: 100% !important;
    padding: 0 !important;
}
#chat-shell {
    width: min(100%, 1040px);
    min-height: 100dvh;
    margin: 0 auto;
    padding: 18px clamp(16px, 3vw, 36px) 22px;
    gap: 12px;
}
#chat-header {
    align-items: center;
    border-bottom: 1px solid var(--chat-border);
    padding-bottom: 14px;
}
.chat-brand { display: flex; align-items: center; gap: 12px; }
.chat-brand-mark {
    display: inline-grid;
    place-items: center;
    width: 36px;
    height: 36px;
    border-radius: 11px;
    background: var(--chat-blue);
    color: white;
    font-size: 23px;
    font-weight: 600;
}
.chat-brand h1 { margin: 0; color: var(--chat-text); font-size: 1.15rem; line-height: 1.3; }
.chat-brand .mobile-title { display: none; }
.chat-brand p { margin: 2px 0 0; color: var(--chat-muted); font-size: 0.85rem; }
#chat-clear { min-width: 104px; max-width: 120px; align-self: center; }
#chat-status {
    width: fit-content;
    border: 1px solid #cbdcf3;
    border-radius: 999px;
    padding: 4px 12px;
    background: #e9f2fc;
    color: var(--chat-blue);
    font-size: 0.82rem;
    font-weight: 600;
}
#chat-status p { margin: 0; }
#chat-thread {
    border: 0 !important;
    border-radius: 0 !important;
    background: transparent !important;
    box-shadow: none !important;
}
#chat-thread .answer-sources {
    margin-top: 16px;
    padding-top: 12px;
    border-top: 1px solid var(--chat-border);
    color: #fff !important;
    font-size: 0.86rem;
    line-height: 1.5;
    overflow-wrap: anywhere;
    text-align: start;
}
#chat-thread .chat-text {
    text-align: start;
    unicode-bidi: plaintext;
    white-space: pre-wrap;
    line-height: 1.6;
}
#chat-thread .chat-loading {
    color: #fff;
    font-weight: 700;
    letter-spacing: 0.22em;
    animation: chat-pulse 1.2s ease-in-out infinite;
}
@keyframes chat-pulse {
    0%, 100% { opacity: 0.45; }
    50% { opacity: 1; }
}
@media (prefers-reduced-motion: reduce) {
    #chat-thread .chat-loading { animation: none; }
}
#chat-thread .answer-sources ol { margin: 8px 0 0; padding-inline-start: 1.4rem; }
#chat-thread .answer-sources li { margin: 0 0 8px; padding-inline-start: 4px; }
#chat-thread .answer-sources * { color: #fff !important; }
#chat-composer {
    align-items: flex-end;
    gap: 10px;
    border: 1px solid var(--chat-border);
    border-radius: 18px;
    padding: 8px;
    background: #fff;
    box-shadow: 0 8px 28px rgba(17, 54, 102, 0.08);
}
#chat-message { border: 0 !important; background: transparent !important; }
#chat-message textarea {
    border: 0 !important;
    background: transparent !important;
    color: var(--chat-text) !important;
    font-size: 1rem !important;
    line-height: 1.5 !important;
    text-align: start !important;
}
#chat-send {
    min-width: 84px;
    max-width: 94px;
    min-height: 44px;
    border-radius: 12px;
    background: var(--chat-blue) !important;
}
#chat-send:hover { background: var(--chat-blue-hover) !important; }
.chat-keyboard-hint {
    margin: 0;
    color: var(--chat-muted);
    font-size: 0.78rem;
    text-align: center;
}
#chat-clear:focus-visible, #chat-send:focus-visible, #chat-message textarea:focus-visible {
    outline: 2px solid var(--chat-blue-hover) !important;
    outline-offset: 2px;
}
@media (max-width: 600px) {
    #chat-shell { padding: 12px 12px 16px; gap: 10px; }
    .chat-brand p { display: none; }
    .chat-brand h1 { font-size: 1rem; }
    .chat-brand .desktop-title { display: none; }
    .chat-brand .mobile-title { display: inline; }
    #chat-clear { min-width: 86px; }
    #chat-send { min-width: 70px; }
}
"""


def build_app() -> gr.Blocks:
    with gr.Blocks(title="Medical services assistant", fill_height=True,
                   fill_width=True) as demo:
        with gr.Column(elem_id="chat-shell"):
            with gr.Row(elem_id="chat-header"):
                gr.HTML("<div class='chat-brand'>"
                        "<span class='chat-brand-mark' aria-hidden='true'>+</span>"
                        "<div><h1><span class='desktop-title'>Medical services assistant</span>"
                        "<span class='mobile-title'>Medical assistant</span></h1>"
                        "<p>Ask in Hebrew or English about your health fund.</p>"
                        "</div></div>")
                clear = gr.Button("New chat", variant="secondary", elem_id="chat-clear")
            status = gr.Markdown("Collecting details", elem_id="chat-status")
            chat = gr.Chatbot(height="max(120px, calc(100dvh - 365px))",
                              label="Conversation", show_label=False,
                              layout="panel", buttons=[], elem_id="chat-thread",
                              placeholder="Tell me about your health fund to get started.")
            with gr.Row(elem_id="chat-composer"):
                message = gr.Textbox(label="Your message / ההודעה שלך",
                                     show_label=False, container=False, lines=2,
                                     max_lines=5,
                                     placeholder="Message / הודעה…",
                                     elem_id="chat-message", scale=7)
                send = gr.Button("Send", variant="primary", elem_id="chat-send",
                                 scale=1)
            gr.HTML("<p class='chat-keyboard-hint'>Enter to send · "
                    "Shift+Enter for a new line</p>")
        sources = gr.HTML("", elem_id="sources", visible=False)
        state = gr.Textbox(visible=False, label="Browser session data")
        pending_chat = gr.Chatbot(visible=False, buttons=[])
        pending_state = gr.Textbox(visible=False)
        pending_sources = gr.Textbox(visible=False)
        pending_status = gr.Textbox(visible=False)
        pending_message = gr.Textbox(visible=False)
        staged_state = gr.Textbox(visible=False)
        staged_message = gr.Textbox(visible=False)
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

        staged = gr.on(triggers=[send.click, message.submit], fn=None,
                       inputs=[message, state, chat],
                       outputs=[chat, staged_state, message, staged_message, send],
                       js=STAGE_TURN, queue=False, trigger_mode="once")
        event = staged.then(fn=send_turn,
                            inputs=[staged_message, staged_state],
                            outputs=[pending_chat, pending_state, pending_sources,
                                     pending_status, pending_message],
                            show_progress="hidden", trigger_mode="once",
                            concurrency_limit=None)
        event.then(fn=None, inputs=[pending_chat, pending_state, pending_sources,
                                    pending_status, pending_message],
                   outputs=[chat, state, sources, status, message, send,
                            pending_chat, pending_state, pending_sources,
                            pending_status, pending_message],
                   js=COMMIT_SESSION, queue=False)
        clear.click(fn=None, inputs=[],
                    outputs=[chat, state, sources, status, message, send,
                             pending_chat, pending_state, pending_sources,
                             pending_status, pending_message, load_chat,
                             load_state, load_sources, load_status,
                             staged_state, staged_message],
                    js=CLEAR_SESSION, queue=False)
    return demo


if __name__ == "__main__":
    build_app().launch(server_name="127.0.0.1",
                       server_port=int(os.getenv("MEDICAL_CHAT_UI_PORT", "7860")), css=CSS,
                       theme=gr.themes.Base(primary_hue="blue", neutral_hue="slate"))
