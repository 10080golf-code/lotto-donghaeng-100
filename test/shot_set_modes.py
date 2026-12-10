#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""보관 세트 방식 칩 화면 캡처(보고용) — 로컬 index.html"""
import http.server, pathlib, socketserver, threading
from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8941
CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)
    def log_message(self, *a):
        pass


socketserver.TCPServer.allow_reuse_address = True
httpd = socketserver.TCPServer(("127.0.0.1", PORT), H)
threading.Thread(target=httpd.serve_forever, daemon=True).start()

with sync_playwright() as pw:
    b = pw.chromium.launch()
    ctx = b.new_context(viewport={"width": 390, "height": 900}, locale="ko-KR", color_scheme="dark")
    p = ctx.new_page()
    p.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
    p.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
    p.route("**/supabase-js*/**", lambda r: r.abort())
    p.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
    p.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
    p.wait_for_timeout(1200)
    p.evaluate("""
      (() => {
        const mk = (id, mode, modeKey, modeLabel, sheets, n, at) => ({
          id, roundTarget: 1254, mode, modeKey, modeLabel, sheets,
          games: Array.from({length: n}, (_, i) => [i%44+1, i%43+2, i%42+3, i%41+4, i%40+5, i%39+6]),
          at });
        const sets = [
          mk(1, 'hotpair', 'hotpair', '다출현+최강궁합', 20, 100, '12. 10. 오후 01:03'),
          mk(2, 'balanced', 'balanced', '균형 추천', 20, 100, '12. 10. 오후 01:02'),
          mk(3, 'carry', 'carry', '이월+동행 집중', 20, 100, '12. 10. 오후 01:02'),
          mk(4, 'balanced', 'balanced', '균형 추천', 20, 100, '12. 10. 오전 11:40'),
        ];
        sets.push({ id: 5, roundTarget: 1254, mode: '3끝수 3개 조합', modeKey: 'three',
          modeLabel: '3끝수 3개 조합', sheets: 1,
          games: [[3,13,17,24,29,33],[13,19,23,25,38,43]], at: '12. 10. 오전 09:12' });
        sets.push({ id: 6, roundTarget: 1254, mode: '1끝수 3개 조합', modeKey: 'one',
          modeLabel: '1끝수 3개 조합', sheets: 1,
          games: [[1,11,17,21,37,38],[11,13,21,27,41,43]], at: '12. 10. 오전 09:10' });
        sets.push({ id: 7, roundTarget: 1254, sheets: 1, games: [[1,2,3,4,5,6]], at: '12. 01. 오후 01:00' });
        localStorage.setItem('lotto_saved_sets_v1', JSON.stringify(sets));
      })()
    """)
    p.evaluate("switchTab('saved')")
    p.wait_for_timeout(600)
    p.evaluate("document.getElementById('setFilterChips').scrollIntoView({block:'center'}); window.scrollBy(0,-60)")
    p.wait_for_timeout(300)
    p.screenshot(path=str(ROOT / "shots" / "set_modes_all_390.png"))
    p.evaluate("setSavedSetFilter('balanced'); document.getElementById('setFilterChips').scrollIntoView({block:'center'}); window.scrollBy(0,-60)")
    p.wait_for_timeout(300)
    p.screenshot(path=str(ROOT / "shots" / "set_modes_balanced_390.png"))
    p.evaluate("setSavedSetFilter('three'); document.getElementById('setFilterChips').scrollIntoView({block:'center'}); window.scrollBy(0,-60)")
    p.wait_for_timeout(300)
    p.screenshot(path=str(ROOT / "shots" / "set_modes_three_390.png"))
    b.close()
httpd.shutdown()
print("ok")
