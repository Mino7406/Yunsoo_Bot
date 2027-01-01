"""Reading DCinside for real, against small local servers: Cloudflare there turns HTTP/1.1 clients away with a 403."""
import gzip
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bot.er import community
from bot.er.community import DcGallery
from bot.er.news import NewsError

ROW = '<tr class="ub-content us-post" data-no="7" data-type="icon_txt"><td class="gall_tit ub-word"><a href="x">쿠폰 떴다</a></td></tr>'


@pytest.fixture(autouse=True)
def no_proxy(monkeypatch):
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")


@pytest.fixture
def site(monkeypatch):
    """answer(handler) decides each reply; the requests seen are kept in `seen`."""
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            server.seen.append((self.path, self.headers))
            server.answer(self)

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.seen = []
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    monkeypatch.setattr(community, "BASE", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()
    server.server_close()


def reply(h, status=200, body=b"", **headers):
    h.send_response(status)
    for k, v in headers.items():
        h.send_header(k.replace("_", "-"), v)
    h.send_header("Content-Length", str(len(body)))
    h.end_headers()
    h.wfile.write(body)


def test_gallery_connection_offers_http2(monkeypatch):
    hello = []
    with socket.create_server(("127.0.0.1", 0)) as s:
        def accept():
            conn, _ = s.accept()
            with conn:
                hello.append(conn.recv(4096))  # the TLS ClientHello names the protocols in the clear
        t = threading.Thread(target=accept, daemon=True)
        t.start()
        monkeypatch.setattr(community, "BASE", f"https://127.0.0.1:{s.getsockname()[1]}")
        with pytest.raises(NewsError):
            DcGallery().rows()
        t.join(5)
    assert b"\x02h2" in hello[0]


def test_gallery_page_is_read_and_the_bot_says_who_it_is(site):
    site.answer = lambda h: reply(h, 200, gzip.compress(ROW.encode()), Content_Encoding="gzip")
    (row,) = DcGallery().rows()
    assert (row.no, row.title) == (7, "쿠폰 떴다")
    path, headers = site.seen[0]
    assert path == "/mgallery/board/lists/?id=bser&page=1"
    assert "YunsooBot" in headers["User-Agent"]
    assert headers["Accept-Encoding"] == "gzip"
    assert headers["Accept-Language"].startswith("ko-KR")
    assert headers["Referer"].endswith("/mgallery/board/lists/?id=bser")


def test_gallery_follows_a_moved_page(site):
    site.answer = lambda h: reply(h, 200, ROW.encode()) if h.path == "/new" else reply(h, 302, Location="/new")
    assert len(DcGallery().rows()) == 1


def test_gallery_block_is_a_news_error_with_its_status(site):
    site.answer = lambda h: reply(h, 403, b"Just a moment...")
    with pytest.raises(NewsError, match="403"):
        DcGallery().rows()


def test_gallery_that_never_answers_gives_up(site, monkeypatch):
    done = threading.Event()
    site.answer = lambda h: done.wait(5)
    monkeypatch.setattr(community, "TIMEOUT_S", 1)
    try:
        with pytest.raises(NewsError):
            DcGallery().rows()
    finally:
        done.set()
