"""Pengujian Gradio Blocks, chat_handler, antrean, keamanan HTML, dan interaksi tombol."""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import gradio as gr
import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import agent_core  # noqa: E402
from agent_runtime import AgentRuntime  # noqa: E402
from ui.app_builder import (  # noqa: E402
    APP_JS,
    _bangun_pesan_jejak,
    _runtime_sibuk,
    _runtime_siap,
    build_blocks,
    chat_handler,
)
from ui.formatters import konversi_sitasi  # noqa: E402


POTONGAN_CONTOH = {
    "doc_id": "SOP-03",
    "judul": "SOP Rantai Dingin",
    "bab": "2. Ketentuan Suhu Penyimpanan",
    "chunk_id": "SOP-03_2",
    "teks": "Suhu 2-8 C.",
    "similarity": 0.88,
}


class _FakeRuntime:
    """Tiruan AgentRuntime memakai skema status() dan event agent_core yang sesungguhnya."""

    def __init__(
        self,
        *,
        siap: bool = True,
        kunci_tersedia: bool = False,
        mode: str = "demo",
        model: str = "demo (FakeLLM)",
        ask_fn: Optional[Callable[..., agent_core.AgentResult]] = None,
    ) -> None:
        self._siap = siap
        self._kunci_tersedia = kunci_tersedia
        self._mode = mode
        self._model = model
        self._ask_fn = ask_fn
        self._lock = threading.Lock()
        self.calls: List[Dict[str, Any]] = []

    def status(self) -> Dict[str, Any]:
        return {
            "runtime": {
                "status": "berjalan",
                "sejak": "2026-12-17T09:00:00+00:00",
                "siap": self._siap,
                "sedang_menjawab": self._lock.locked(),
            },
            "mcp": {"status": "connected", "tools": ["cek_stok"], "count": 9, "sejak": "2026-12-17T09:00:00+00:00"},
            "kb": {"status": "siap" if self._siap else "memuat", "jumlah_dokumen": 18, "jumlah_chunk": 245, "model_embedding": "mpnet"},
            "llm": {"mode": self._mode, "model": self._model, "kunci_tersedia": self._kunci_tersedia},
            "alat": {},
            "startup_ms": {},
        }

    def ask(
        self,
        question: str,
        *,
        history: Optional[List[Dict[str, Any]]] = None,
        prior_chunks: Optional[List[Dict[str, Any]]] = None,
        on_event: Any = None,
        cancel_event: Optional[threading.Event] = None,
        llm: Any = None,
    ) -> agent_core.AgentResult:
        with self._lock:
            self.calls.append({"question": question, "history": list(history or []), "prior_chunks": list(prior_chunks or [])})
            if self._ask_fn is not None:
                return self._ask_fn(
                    question,
                    history=history,
                    prior_chunks=prior_chunks,
                    on_event=on_event,
                    cancel_event=cancel_event,
                    llm=llm,
                )
            if cancel_event and cancel_event.is_set():
                return agent_core.AgentResult(
                    question=question,
                    answer=agent_core.PESAN_GALAT["DIBATALKAN"],
                    stopped_reason="DIBATALKAN",
                )
            if on_event:
                on_event({"type": "run_start", "question": question, "model": self._model})
                on_event({"type": "step_start", "step": 1, "max_steps": 8})
                on_event({"type": "thought", "step": 1, "text": "Cari SOP."})
                on_event({"type": "tool_start", "step": 1, "action": "cari_dokumen", "action_input": {"kueri": question}, "reason": "Cari SOP."})
                on_event({
                    "type": "tool_end",
                    "step": 1,
                    "action": "cari_dokumen",
                    "action_input": {"kueri": question},
                    "observation": {"potongan": [dict(POTONGAN_CONTOH)]},
                    "ok": True,
                    "duration_ms": 10,
                })
                on_event({"type": "answer_delta", "text": "Berdasarkan SOP, "})
                on_event({"type": "answer_checking", "text": "Berdasarkan SOP, suhu 2–8 °C [SOP-03, 2. Ketentuan Suhu Penyimpanan]."})
            ans = "Berdasarkan SOP, suhu 2–8 °C [SOP-03, 2. Ketentuan Suhu Penyimpanan]."
            if on_event:
                on_event({"type": "answer_final", "text": ans, "citations_valid": True, "citation_issues": [], "stopped_reason": "final_answer"})
                on_event({"type": "run_end", "stopped_reason": "final_answer"})
            return agent_core.AgentResult(
                question=question,
                answer=ans,
                trace=[
                    agent_core.TraceStep(
                        step=1,
                        thought="Cari SOP.",
                        action="cari_dokumen",
                        action_input={"kueri": question},
                        observation={"potongan": [dict(POTONGAN_CONTOH)]},
                        durasi_ms=10,
                    )
                ],
                tools_used=["cari_dokumen"],
                citations_valid=True,
                stopped_reason="final_answer",
                retrieved_chunks=[dict(POTONGAN_CONTOH)],
            )

    def simpan_transkrip(self, result: agent_core.AgentResult, sesi_id: str) -> None:
        return None


def _cari_fn(demo: gr.Blocks, api_name: str):
    for fn in demo.fns.values():
        if fn.api_name == api_name:
            return fn.fn
    raise AssertionError(f"Endpoint {api_name!r} tidak ditemukan")


def test_build_blocks_without_launch():
    demo = build_blocks(_FakeRuntime(siap=True))
    assert demo is not None
    assert demo.title == "Smart Warehouse Agent"


def test_build_blocks_locks_input_when_not_ready_and_unlocks_on_tick():
    rt = _FakeRuntime(siap=False)
    demo = build_blocks(rt)
    textboxes = [c for c in demo.blocks.values() if c.__class__.__name__ == "Textbox"]
    kirim_btns = [c for c in demo.blocks.values() if c.__class__.__name__ == "Button" and getattr(c, "value", None) == "Kirim"]
    assert textboxes and textboxes[0].interactive is False
    assert kirim_btns and kirim_btns[0].interactive is False

    tick_fn = _cari_fn(demo, "status_sistem")
    _, _, banner_upd, msg_upd, btn_upd = tick_fn()
    assert banner_upd["visible"] is True
    assert msg_upd["interactive"] is False and btn_upd["interactive"] is False

    rt._siap = True
    header_html, _, banner_upd2, msg_upd2, btn_upd2 = tick_fn()
    assert "Siap" in header_html and "swa-dot-ok" in header_html
    assert banner_upd2["visible"] is False
    assert msg_upd2["interactive"] is True and btn_upd2["interactive"] is True


def test_mode_gemini_nonaktif_bila_kunci_tidak_ada():
    demo_tanpa_kunci = build_blocks(_FakeRuntime(kunci_tersedia=False))
    radios = [c for c in demo_tanpa_kunci.blocks.values() if c.__class__.__name__ == "Radio"]
    assert len(radios) == 1
    r = radios[0]
    pilihan = [c[0] if isinstance(c, tuple) else c for c in r.choices]
    assert pilihan == ["Demo"]
    assert r.value == "Demo"
    assert r.interactive is False
    assert "nonaktif" in (r.label or "").lower()

    demo_dengan_kunci = build_blocks(_FakeRuntime(kunci_tersedia=True, mode="gemini"))
    r2 = [c for c in demo_dengan_kunci.blocks.values() if c.__class__.__name__ == "Radio"][0]
    pilihan2 = [c[0] if isinstance(c, tuple) else c for c in r2.choices]
    assert pilihan2 == ["Gemini", "Demo"]
    assert r2.value == "Gemini"
    assert r2.interactive is True


def test_chat_handler_runtime_belum_siap_terkunci_dan_pesan_jelas():
    rt = _FakeRuntime(siap=False)
    outputs = list(chat_handler("Cek stok", [], [], [], "sesi-1", rt))
    assert len(outputs) == 1
    msgs, _, hs, pc, upd_msg, upd_kirim, upd_stop = outputs[0]
    assert "masih disiapkan" in msgs[-1].content.lower()
    assert "GALAT_RUNTIME" in msgs[-1].content
    assert hs == [] and pc == []
    assert upd_msg["interactive"] is False
    assert upd_kirim["interactive"] is False
    assert upd_stop["interactive"] is False
    assert rt.calls == []


def test_chat_handler_streaming_history_and_gradio_postprocess():
    runtime = _FakeRuntime()
    outputs = list(chat_handler("Apa aturan suhu rantai dingin?", [], [], [], "sesi-1", runtime))
    assert len(outputs) >= 3
    # Pastikan status akhir valid terhadap Pydantic schema gr.Chatbot.postprocess
    bot = gr.Chatbot(sanitize_html=True, render_markdown=True)
    for step_out in outputs:
        processed = bot.postprocess(step_out[0])
        assert processed is not None

    last_chat, sumber_html, history, prior_chunks, *_ = outputs[-1]
    assert len(history) == 2
    assert history[0]["role"] == "user"
    assert "SOP-03" in history[1]["content"]
    assert 'href="#sumber-1"' in last_chat[-1].content
    assert 'id="sumber-1"' in sumber_html
    assert "dikutip" in sumber_html
    assert len(prior_chunks) == 1

    outputs2 = list(chat_handler("Lalu bagaimana?", last_chat, history, prior_chunks, "sesi-1", runtime))
    _, _, history2, _, *_ = outputs2[-1]
    assert len(history2) == 4


def test_chat_handler_antrean_saat_runtime_sibuk():
    """BUG antrean: status()['runtime']['sedang_menjawab'] True -> 'menunggu antrean…', lalu tetap selesai."""
    sedang_jalan = threading.Event()
    lepas_giliran = threading.Event()

    def ask_lambat(question, **kw):
        if question == "Pertanyaan pertama":
            sedang_jalan.set()
            lepas_giliran.wait(timeout=5.0)
        return agent_core.AgentResult(
            question=question,
            answer=f"Jawaban untuk {question}.",
            stopped_reason="final_answer",
        )

    runtime = _FakeRuntime(ask_fn=ask_lambat)
    t1 = threading.Thread(target=lambda: runtime.ask("Pertanyaan pertama"), daemon=True)
    t1.start()
    assert sedang_jalan.wait(timeout=3.0)
    assert runtime.status()["runtime"]["sedang_menjawab"] is True

    gen = chat_handler("Pertanyaan kedua", [], [], [], "sesi-antre", runtime)
    pertama = next(gen)
    teks_awal = " ".join(m.content for m in pertama[0] if isinstance(m.content, str))
    assert "menunggu antrean…" in teks_awal

    lepas_giliran.set()
    t1.join(timeout=5.0)
    sisa = list(gen)
    assert sisa
    chat_akhir = sisa[-1][0]
    assert "Jawaban untuk Pertanyaan kedua." in chat_akhir[-1].content


@pytest.mark.parametrize("bad_input", ["", "   \n\t ", "x" * 2001])
def test_chat_handler_invalid_input_rejected(bad_input):
    runtime = _FakeRuntime()
    outputs = list(chat_handler(bad_input, [], [], [], "sesi-1", runtime))
    assert len(outputs) == 1
    import gradio as gr
    assert outputs[0][0] == gr.skip()
    assert outputs[0][2] == gr.skip()
    assert runtime.calls == []


@pytest.mark.parametrize("kode_detail,timeout_flag", [
    ("KUOTA_HABIS", False),
    ("KONEKSI_BERMASALAH", False),
    ("KUNCI_API_TIDAK_VALID", False),
    ("LAYANAN_SIBUK", False),
    ("MODEL_TIDAK_TERSEDIA", False),
    ("GALAT_LAIN", False),
    ("KONEKSI_BERMASALAH", True),
])
def test_chat_handler_pesan_galat_tiap_kode_detail(kode_detail, timeout_flag):
    pesan, saran = agent_core.PESAN_LLM_TIMEOUT if timeout_flag else agent_core.PESAN_LLM[kode_detail]
    obs = {"ok": False, "kode": "GALAT_LLM", "pesan": pesan, "saran": saran, "kode_detail": kode_detail}
    if timeout_flag:
        obs["penyebab"] = "TIMEOUT"

    def ask_galat(question, **kw):
        return agent_core.AgentResult(
            question=question,
            answer=pesan,
            trace=[agent_core.TraceStep(step=1, thought=None, observation=obs)],
            stopped_reason="GALAT_LLM",
        )

    runtime = _FakeRuntime(ask_fn=ask_galat)
    outputs = list(chat_handler("Cek stok", [], [], [], "sesi-err", runtime))
    last_chat, _, history, _, *_ = outputs[-1]
    isi = last_chat[-1].content
    assert kode_detail in isi
    if timeout_flag:
        assert "TIMEOUT" in isi
    assert pesan in isi
    assert saran in isi
    assert history == []


def test_chat_handler_stop_di_tengah_lalu_giliran_berikutnya_normal():
    cancel_ev = threading.Event()
    mode = {"batal": True}

    def ask_stop(question, *, on_event=None, cancel_event=None, **kw):
        if mode["batal"]:
            if on_event:
                on_event({"type": "step_start", "step": 1, "max_steps": 8})
                on_event({"type": "answer_delta", "text": "Draf terpotong..."})
                cancel_event.set()
                on_event({"type": "answer_reset", "reason": "dibatalkan"})
                on_event({"type": "answer_final", "text": agent_core.PESAN_GALAT["DIBATALKAN"], "stopped_reason": "DIBATALKAN"})
                on_event({"type": "run_end", "stopped_reason": "DIBATALKAN"})
            return agent_core.AgentResult(
                question=question,
                answer=agent_core.PESAN_GALAT["DIBATALKAN"],
                stopped_reason="DIBATALKAN",
            )
        return agent_core.AgentResult(
            question=question,
            answer="Stok SKU-M003 adalah 100 unit.",
            stopped_reason="final_answer",
        )

    rt = _FakeRuntime(ask_fn=ask_stop)
    out_stop = list(chat_handler("Pertanyaan 1", [], [], [], "sesi-stop", rt, cancel_ev))
    chat_stop, _, hist_stop, _, *_ = out_stop[-1]
    assert "DIBATALKAN" in chat_stop[-1].content
    assert "dihentikan" in chat_stop[-1].content.lower()
    assert hist_stop == []

    mode["batal"] = False
    out_next = list(chat_handler("Pertanyaan 2", chat_stop, hist_stop, [], "sesi-stop", rt, cancel_ev))
    chat_next, _, hist_next, _, *_ = out_next[-1]
    import re
    assert "Stok SKU-M003 adalah 100 unit." in re.sub(r"<[^>]+>", "", chat_next[-1].content)
    assert len(hist_next) == 2


def test_chat_handler_teks_berbahaya_disanitasi():
    def ask_xss(question, **kw):
        return agent_core.AgentResult(
            question=question,
            answer='Suhu 2-8 C [SOP-03, 2. Ketentuan Suhu Penyimpanan] <script>alert(1)</script> <img src=x onerror=alert(2)>',
            stopped_reason="final_answer",
            retrieved_chunks=[dict(POTONGAN_CONTOH)],
        )

    rt = _FakeRuntime(ask_fn=ask_xss)
    outputs = list(chat_handler("Cek XSS", [], [], [], "sesi-xss", rt))
    final_msg = outputs[-1][0][-1].content
    assert "<script" not in final_msg
    assert "<img" not in final_msg
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in final_msg
    assert 'href="#sumber-1"' in final_msg


def test_app_js_dan_chatbot_sanitasi():
    demo = build_blocks(_FakeRuntime())
    chatbots = [c for c in demo.blocks.values() if c.__class__.__name__ == "Chatbot"]
    assert chatbots and chatbots[0].sanitize_html is True
    assert "href.match" in APP_JS and "#sumber-" in APP_JS
    assert "Sumber Dokumen" in APP_JS and "tab-sumber" in APP_JS
    assert "swa-highlight" in APP_JS and "scrollIntoView" in APP_JS


def test_ulangi_mengganti_giliran_lama():
    counter = {"n": 0}

    def ask_u(question, **kw):
        counter["n"] += 1
        return agent_core.AgentResult(
            question=question,
            answer=f"Jawaban versi #{counter['n']}.",
            stopped_reason="final_answer",
        )

    rt = _FakeRuntime(ask_fn=ask_u)
    demo = build_blocks(rt)
    kirim_fn = _cari_fn(demo, "kirim")
    ulangi_fn = _cari_fn(demo, "ulangi")

    catatan = {}
    out1 = list(kirim_fn("Berapa stok SKU-M003?", [], [], [], "sesi-u", "Demo", catatan))[-1]
    ch1, _, hs1, pc1, *_ = out1
    assert len(hs1) == 2 and "Jawaban versi #1." in ch1[-1].content

    out2 = list(ulangi_fn(hs1, ch1, pc1, "sesi-u", "Demo", catatan))[-1]
    ch2, _, hs2, _, *_ = out2
    assert len(hs2) == 2
    assert len(ch2) == 3  # 1 user + 1 jejak + 1 assistant
    assert "Jawaban versi #2." in ch2[-1].content
    assert "Jawaban versi #1." not in ch2[-1].content


def test_percakapan_baru_mengosongkan_state():
    rt = _FakeRuntime()
    demo = build_blocks(rt)
    baru_fn = _cari_fn(demo, "baru")
    ch, sumber, hs, pc, sid = baru_fn()
    assert ch == []
    assert "Belum ada sumber dokumen" in sumber
    assert hs == []
    assert pc == []
    assert isinstance(sid, str) and len(sid) >= 16
    _, _, _, _, sid2 = baru_fn()
    assert sid2 != sid


def test_metadata_jejak_tanpa_durasi_tidak_memuat_kunci_duration():
    """Perbaikan: metadata 'duration' tidak boleh None; kunci dihilangkan saat durasi belum diketahui."""
    pending = _bangun_pesan_jejak([], "pending")
    assert "duration" not in pending.metadata
    assert pending.metadata["status"] == "pending"
    selesai = _bangun_pesan_jejak([], "done", 1.23456)
    assert selesai.metadata["duration"] == 1.23
    assert selesai.metadata["title"] == "Jejak Berpikir"
    nol = _bangun_pesan_jejak([], "done", 0.0)
    assert nol.metadata["duration"] == 0.0
    bot = gr.Chatbot(sanitize_html=True, render_markdown=True)
    for pesan in (pending, selesai, nol):
        assert bot.postprocess([pesan]) is not None


def test_kunci_status_runtime_nyata_dibaca_dengan_benar():
    """Skema nyata AgentRuntime.status(): runtime.siap dan runtime.sedang_menjawab (bukan 'sibuk')."""
    st = AgentRuntime(mode="demo").status()
    assert "sedang_menjawab" in st["runtime"] and "siap" in st["runtime"]
    assert "sibuk" not in st["runtime"]
    assert _runtime_siap(st) is False
    assert _runtime_sibuk(st) is False
    sibuk = {"runtime": {"siap": True, "sedang_menjawab": True}}
    assert _runtime_siap(sibuk) is True and _runtime_sibuk(sibuk) is True
    # kunci lama 'sibuk' di tingkat atas tidak dipakai bila blok 'runtime' ada
    assert _runtime_sibuk({"runtime": {"siap": True, "sedang_menjawab": False}, "sibuk": True}) is False


def test_markup_sitasi_hanya_memakai_atribut_aman_untuk_sanitasi():
    """Setelah sanitasi Gradio (DOMPurify) tautan harus utuh: hanya href #sumber-N, class, data-*, title."""
    import re

    sumber = [{"nomor": 3, "doc_id": "SOP-03", "judul": 'SOP "Dingin"', "bab": "2. Suhu"}]
    hasil = konversi_sitasi("Suhu 2-8 C [SOP-03, 2. Suhu] <b>x</b>", sumber)
    tag = re.search(r"<a\b[^>]*>", hasil).group(0)
    atribut = set(re.findall(r'\s([a-z-]+)=', tag))
    assert atribut == {"href", "class", "data-sumber", "title"}
    assert 'href="#sumber-3"' in tag and 'data-sumber="3"' in tag
    assert "onclick" not in hasil and "<b>" not in hasil
    assert "&quot;Dingin&quot;" in tag


def test_app_js_menunggu_kartu_sumber_setelah_tab_dibuka():
    """Tab tidak aktif dipasang lambat oleh Gradio: JS harus mencari ulang kartu, bukan sekali saja."""
    assert "percobaan" in APP_JS and "setTimeout(cari" in APP_JS
    assert "preventDefault" in APP_JS
    assert "swa-tab-sumber-button" in APP_JS


def test_app_js_has_tooltip_and_cross_tab_click():
    from ui.app_builder import APP_JS

    assert "swa-tooltip" in APP_JS
    assert "mouseover" in APP_JS and "focusin" in APP_JS
    assert "dispatchEvent" in APP_JS
    assert "Sumber Dokumen" in APP_JS


def test_skrip_demo_multiturn_dan_chilled():
    from google.genai import types
    import agent_runtime

    contents = [
        types.Content(role="user", parts=[types.Part.from_text(text="Berapa stok SKU-M003?")]),
        types.Content(role="model", parts=[types.Part.from_text(text="Stok SKU-M003 ada 10 unit.")]),
        types.Content(role="user", parts=[types.Part.from_text(text="Kalau barang itu stoknya habis, apa prosedurnya?")]),
    ]
    resp = agent_runtime.skrip_demo(contents, [], "")
    skus = [c.args.get("sku") for c in resp.tool_calls if c.name == "cek_stok"]
    assert skus == ["SKU-M003"]

    selesai = [
        ("cek_stok", {"sku": "SKU-M003"}, {"ok": True, "sku": "SKU-M003", "stok": 10, "cold": True}),
        ("cari_dokumen", {"kueri": "penyimpanan"}, {
            "di_bawah_ambang": False,
            "potongan": [{
                "doc_id": "SOP-03",
                "bab": "2. Suhu",
                "teks": "Produk beku disimpan -18 C. Produk chilled disimpan 2-8 C. Catatan tambahan.",
            }],
        }),
    ]
    jwb = agent_runtime._susun_jawaban("Bagaimana aturan penyimpanan produk chilled?", selesai)
    assert "chilled" in jwb.lower()
    assert jwb.count("[SOP-03, 2. Suhu]") == 2


def test_rejected_input_uses_gr_skip_and_toast_observer_in_js():
    import gradio as gr
    from ui.app_builder import APP_JS

    runtime = _FakeRuntime()
    outputs = list(chat_handler("   ", ["chat"], ["hist"], ["prior"], "sesi-1", runtime))
    assert len(outputs) == 1
    assert outputs[0][0] == gr.skip()
    assert outputs[0][1] == gr.skip()
    assert "MutationObserver" in APP_JS and "Peringatan" in APP_JS


def test_penomoran_sumber_per_giliran_mulai_dari_satu():
    from ui.app_builder import _format_hasil_akhir
    from ui.formatters import format_kartu_sumber

    sumber = [
        {"nomor": 1, "doc_id": "SOP-05", "judul": "SOP Mutu", "bab": "1. Umum", "teks": "Isi.", "similarity": 0.7, "dikutip": True},
    ]
    html = format_kartu_sumber(sumber)
    assert 'id="sumber-1"' in html
    assert "[1]" in html
    assert "[4]" not in html


@pytest.mark.parametrize("kode_detail,penyebab,judul", [
    ("KONEKSI_BERMASALAH", "TIMEOUT", "Layanan terlalu lama merespons"),
    ("KONEKSI_BERMASALAH", None, "Koneksi bermasalah"),
    ("KUOTA_HABIS", None, "Kuota model habis"),
    ("KUNCI_API_TIDAK_VALID", None, "Kunci API tidak valid"),
    ("LAYANAN_SIBUK", None, "Layanan sedang sibuk"),
    ("MODEL_TIDAK_TERSEDIA", None, "Model tidak tersedia"),
    ("GALAT_LAIN", None, "Layanan model bermasalah"),
])
def test_judul_kartu_galat_model_bahasa_awam_lewat_chat_handler(kode_detail, penyebab, judul):
    observasi = {"ok": False, "kode": "GALAT_LLM", "kode_detail": kode_detail, "pesan": "Pesan.", "saran": "Saran."}
    if penyebab:
        observasi["penyebab"] = penyebab

    def ask_galat(question, **kw):
        return agent_core.AgentResult(
            question=question,
            answer="Pesan.",
            stopped_reason="GALAT_LLM",
            trace=[agent_core.TraceStep(step=1, thought="", action="", action_input={}, observation=observasi)],
        )

    keluaran = list(chat_handler("Berapa stok SKU-M003?", [], [], [], "sesi-judul", _FakeRuntime(ask_fn=ask_galat)))
    kartu = keluaran[-1][0][-1].content
    assert f"</span>{judul}</div>" in kartu
    assert "Terjadi kendala</div>" not in kartu
    assert kode_detail in kartu and "Saran." in kartu



def test_catatan_jalur_cadangan_muncul_di_jejak_dan_status():
    from ui.formatters import format_status_sistem

    def ask_cadangan(question, *, on_event=None, **kw):
        on_event({"type": "llm_cadangan", "step": 1, "text": agent_core.CATATAN_JALUR_CADANGAN})
        on_event({"type": "answer_delta", "text": "Stok aman."})
        return agent_core.AgentResult(question=question, answer="Stok aman.", stopped_reason="final_answer")

    keluaran = list(chat_handler("Cek stok", [], [], [], "sesi-cadangan", _FakeRuntime(ask_fn=ask_cadangan)))
    jejak = [m for m in keluaran[-1][0] if getattr(m, "metadata", None) and m.metadata.get("title")]
    assert "Langkah 1: " + agent_core.CATATAN_JALUR_CADANGAN in jejak[-1].content

    status = format_status_sistem({"llm": {"mode": "gemini", "cadangan": 2, "stream": "auto"}})
    assert "jalur cadangan dipakai 2 kali" in status
    assert "jalur cadangan" not in format_status_sistem({"llm": {"mode": "demo"}})



# --- tombol Ulangi: apa pun hasil giliran terakhir -------------------------


def _lewat_gradio(chat):
    """Bentuk chat seperti yang benar-benar dikirim balik browser ke handler."""
    bot = gr.Chatbot()
    return bot.preprocess(bot.postprocess(chat))


class _Skenario:
    """Runtime tiruan yang hasilnya per panggilan diatur: "ok", "galat", atau "batal"."""

    def __init__(self, *hasil):
        self.hasil = list(hasil)
        self.panggilan = []
        self.runtime = _FakeRuntime(ask_fn=self._ask)
        demo = build_blocks(self.runtime)
        self.kirim_fn = _cari_fn(demo, "kirim")
        self.ulangi_fn = _cari_fn(demo, "ulangi")
        self.baru_fn = _cari_fn(demo, "baru")
        self.catatan, self.chat, self.riwayat, self.potongan = {}, [], [], []

    def _ask(self, question, *, history=None, on_event=None, **kw):
        self.panggilan.append((question, [m["content"] for m in history or []]))
        jenis = self.hasil.pop(0)
        if on_event:
            on_event({"type": "answer_delta", "text": "draf"})
        alasan = {"ok": "final_answer", "galat": "GALAT_LLM", "batal": "DIBATALKAN"}[jenis]
        teks = f"Jawaban {question}" if jenis == "ok" else f"Gagal ({jenis})"
        return agent_core.AgentResult(question=question, answer=teks, stopped_reason=alasan)

    def _terapkan(self, keluaran):
        chat, _, riwayat, potongan, *_ = keluaran[-1]
        self.chat, self.riwayat, self.potongan = _lewat_gradio(chat), riwayat, potongan
        return keluaran

    def kirim(self, teks):
        return self._terapkan(list(self.kirim_fn(
            teks, self.chat, self.riwayat, self.potongan, "s", "Demo", self.catatan)))

    def ulangi(self):
        return self._terapkan(list(self.ulangi_fn(
            self.riwayat, self.chat, self.potongan, "s", "Demo", self.catatan)))

    def pertanyaan_di_chat(self):
        from ui.app_builder import _teks_pesan

        return [_teks_pesan(m) for m in self.chat if m["role"] == "user"]


def test_ulangi_setelah_berhasil_mengganti_giliran_dengan_konteks_yang_sama():
    sk = _Skenario("ok", "ok", "ok")
    sk.kirim("Satu")
    sk.kirim("Dua")
    sk.ulangi()
    assert sk.panggilan[-1] == ("Dua", ["Satu", "Jawaban Satu"])  # tanpa jawaban lama "Dua"
    assert sk.pertanyaan_di_chat() == ["Satu", "Dua"]
    assert [m["content"] for m in sk.riwayat] == ["Satu", "Jawaban Satu", "Dua", "Jawaban Dua"]


@pytest.mark.parametrize("hasil_gagal", ["galat", "batal"])
def test_ulangi_setelah_gagal_mengirim_pertanyaan_yang_gagal_tanpa_dobel(hasil_gagal):
    sk = _Skenario("ok", hasil_gagal, "ok")
    sk.kirim("Satu")
    sk.kirim("Dua")
    assert [m["content"] for m in sk.riwayat] == ["Satu", "Jawaban Satu"]
    sk.ulangi()
    assert sk.panggilan[-1] == ("Dua", ["Satu", "Jawaban Satu"])
    assert sk.pertanyaan_di_chat() == ["Satu", "Dua"]
    assert f"Gagal ({hasil_gagal})" not in str(sk.chat)
    assert [m["content"] for m in sk.riwayat] == ["Satu", "Jawaban Satu", "Dua", "Jawaban Dua"]


def test_ulangi_yang_gagal_lagi_tidak_menambah_giliran_atau_riwayat():
    sk = _Skenario("galat", "galat", "ok")
    sk.kirim("Satu")
    sk.ulangi()
    assert sk.pertanyaan_di_chat() == ["Satu"] and sk.riwayat == []
    sk.ulangi()
    assert sk.pertanyaan_di_chat() == ["Satu"] and len(sk.riwayat) == 2


def test_ulangi_setelah_stop_yang_menghentikan_generator():
    """Gradio membatalkan generator saat Stop: keluaran akhir tidak pernah sampai ke browser."""
    sk = _Skenario("ok", "batal", "ok")
    sk.kirim("Satu")
    berjalan = sk.kirim_fn("Dua", sk.chat, sk.riwayat, sk.potongan, "s", "Demo", sk.catatan)
    next(berjalan)                       # pertanyaan tampil, jawaban belum mulai
    tampil_terakhir = next(berjalan)[0]  # draf sedang mengalir
    assert "draf" in str(tampil_terakhir)
    berjalan.close()                     # Stop: sisa generator tidak pernah dijalankan
    assert len(sk.panggilan) == 2
    sk.chat = _lewat_gradio(tampil_terakhir)
    sk.ulangi()
    assert sk.panggilan[-1] == ("Dua", ["Satu", "Jawaban Satu"])
    assert sk.pertanyaan_di_chat() == ["Satu", "Dua"]
    assert "draf" not in str(sk.chat) and "Jawaban Dua" in str(sk.chat)
    assert [m["content"] for m in sk.riwayat] == ["Satu", "Jawaban Satu", "Dua", "Jawaban Dua"]


def test_ulangi_tidak_menghapus_giliran_lain_bila_pertanyaan_belum_tampil():
    """Stop ditekan sebelum pertanyaan muncul di chat: giliran sebelumnya tidak boleh hilang."""
    sk = _Skenario("ok", "ok")
    sk.kirim("Satu")
    sk.catatan.update(pertanyaan="Dua", riwayat=list(sk.riwayat), potongan=[])
    sk.ulangi()
    assert sk.pertanyaan_di_chat() == ["Satu", "Dua"]


def test_ulangi_saat_chat_kosong_atau_setelah_percakapan_baru_tidak_berbuat_apa_apa():
    sk = _Skenario("ok")
    keluaran = list(sk.ulangi_fn([], [], [], "s", "Demo", sk.catatan))
    assert keluaran == [tuple(gr.skip() for _ in range(7))] and sk.panggilan == []
    sk.kirim("Satu")
    sk.baru_fn(sk.catatan)
    assert sk.catatan == {}
    keluaran = list(sk.ulangi_fn([], [], [], "s", "Demo", sk.catatan))
    assert keluaran == [tuple(gr.skip() for _ in range(7))] and len(sk.panggilan) == 1


def test_catatan_giliran_terpasang_pada_semua_event_dan_bertahan_per_sesi():
    from gradio.state_holder import SessionState

    demo = build_blocks(_FakeRuntime())
    masukan = {f.api_name: f.inputs for f in demo.fns.values() if f.api_name in {"kirim", "submit", "ulangi", "baru"}}
    states = {blok for blok in masukan["kirim"] if isinstance(blok, gr.State) and blok.value == {}}
    assert len(states) == 1
    state = states.pop()
    assert all(state in masukan[nama] for nama in ("kirim", "submit", "ulangi", "baru"))
    sesi_a, sesi_b = SessionState(demo), SessionState(demo)
    sesi_a[state._id]["pertanyaan"] = "A"
    assert sesi_a[state._id] == {"pertanyaan": "A"} and sesi_b[state._id] == {}


def test_draf_streaming_dan_jawaban_akhir_tanpa_notasi_panah_latex():
    jawaban = r"Rute: DOCK_IN $\rightarrow$ STAGING"

    def ask(question, *, on_event=None, **kw):
        for potong in (r"Rute: DOCK_IN $\right", r"arrow$ STAGING"):  # notasi terbelah dua potongan
            on_event({"type": "answer_delta", "text": potong})
        on_event({"type": "answer_checking", "text": jawaban})
        return agent_core.AgentResult(question=question, answer=jawaban, stopped_reason="final_answer")

    keluaran = list(chat_handler("Rute ke STAGING?", [], [], [], "sesi-panah", _FakeRuntime(ask_fn=ask),
                                 threading.Event()))
    isi = [keluar[0][-1].content for keluar in keluaran]
    assert any("sedang ditulis" in t and "DOCK_IN → STAGING" in t for t in isi)
    assert any("memeriksa sitasi" in t and "DOCK_IN → STAGING" in t for t in isi)
    assert "DOCK_IN → STAGING" in isi[-1] and "rightarrow" not in isi[-1]
    assert keluaran[-1][2][-1]["content"] == jawaban  # riwayat untuk model tetap teks asli
