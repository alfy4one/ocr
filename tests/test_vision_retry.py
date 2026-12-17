"""Perilaku retry/diagnosis klien 9Router (tanpa jaringan, memakai httpx.MockTransport)."""
import asyncio

import httpx
import pytest

from app.config import Settings
from app.vision import Vision, VisionError


def make(handler, **over):
    s = Settings()
    s.router_max_retries = 3
    s.router_base_url = "http://router.test/v1"
    for k, v in over.items():
        setattr(s, k, v)
    v = Vision(s)
    v.client = httpx.AsyncClient(base_url=s.router_base_url, transport=httpx.MockTransport(handler))
    return v


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    async def fake(_):
        return None

    monkeypatch.setattr("app.vision.asyncio.sleep", fake)


def ok(text):
    return httpx.Response(200, json={"choices": [{"message": {"content": text}, "finish_reason": "stop"}]})


def run(coro):
    return asyncio.run(coro)


def test_http200_empty_content_is_not_retried_and_explains_itself():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "", "reasoning_content": "saya berpikir..."}, "finish_reason": "length"}],
            "usage": {"completion_tokens": 2498},
        })

    v = make(handler)
    with pytest.raises(VisionError) as e:
        run(v.ocr_page(b"x", "m", 1, 1))
    assert len(calls) == 1
    msg = str(e.value)
    assert "kosong" in msg and "length" in msg and "2498" in msg


def test_http200_not_json_is_not_retried():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(200, text="<html>bukan json</html>")

    with pytest.raises(VisionError):
        run(make(handler).ocr_page(b"x", "m", 1, 1))
    assert len(calls) == 1


def test_429_then_ok_is_retried_and_reported():
    calls, notes = [], []

    def handler(req):
        calls.append(1)
        return httpx.Response(429, json={"error": {"message": "sibuk"}}) if len(calls) == 1 else ok("halo")

    text, finish = run(make(handler).ocr_page(b"x", "m", 1, 1, note=notes.append))
    assert text == "halo" and len(calls) == 2
    assert notes and "429" in notes[0]


def test_4xx_is_not_retried():
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(404, json={"error": {"message": "model tidak ada"}})

    with pytest.raises(VisionError) as e:
        run(make(handler).ocr_page(b"x", "m", 1, 1))
    assert len(calls) == 1 and "404" in str(e.value)


def test_list_content_is_joined():
    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}]}, "finish_reason": "stop"}]})

    assert run(make(handler).ocr_page(b"x", "m", 1, 1))[0] == "ab"

