#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 보관 세트 저장 한도 (일반 10개 · 관리자 100개) 점검
------------------------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)를 끼워 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_saved_sets_limit.py

확인하는 것
  · 로그인 전(비회원)은 지금처럼 보관 세트 10개까지만 남는다
  · 일반 회원(is_admin=false)도 10개까지만 남는다
  · 관리자(is_admin=true)는 10개에서 잘리지 않고 100개까지 쌓인다
  · 관리자도 100개를 넘으면 100개까지만 남는다
  · 서버 병합(폰↔PC)에서도 같은 한도 — 관리자는 12개가 잘리지 않고, 일반은 10개
  · ⭐ 별표 찜(LS_SAVED_GAMES)은 한도 없이 그대로 (관리자·일반 모두 15개 유지)
  · 콘솔 오류 없음
"""
import http.server
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8926

CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

APP_KEYS = ["lotto_saved_games_v1", "lotto_saved_sets_v1", "lotto_downloaded_sets_v1",
            "lotto_sync_tombstones_v1", "lotto_sync_seen_v1"]

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


def new_page(browser, errors):
    ctx = browser.new_context(viewport={"width": 420, "height": 900}, locale="ko-KR")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
    page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
    page.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
    page.route("**/supabase-js*/**", lambda r: r.abort())
    page.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
    page.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
    page.wait_for_timeout(900)
    # 12개·105개를 한 번에 저장해도 id(Date.now)가 겹치지 않도록 시계를 조금씩 앞으로 돌립니다.
    page.evaluate("(() => { let t = Date.now(); const __now = Date.now; Date.now = () => (t += 1000); })()")
    return page


def login(page, uid):
    page.evaluate(f"window.__MOCK__.login('{uid}')")
    page.evaluate("refreshAccount()")
    page.wait_for_timeout(2600)   # 로그인 뒤 자동 동기화(1.2초 뒤)까지 기다립니다


def local_sets(page):
    return page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]')")


def local_stars(page):
    return page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_games_v1') || '[]')")


def clear_keeps(page, *keys):
    page.evaluate("(() => { const ls = localStorage; " + "".join([f"ls.removeItem('{k}'); " for k in keys]) + "})()")


def save_sets(page, n):
    """현재 화면 번호를 n번 보관합니다(같은 번호라도 보관 세트는 매번 새로 쌓입니다)."""
    page.evaluate(f"(() => {{ for (let i = 0; i < {n}; i++) saveCurrentSet(); }})()")
    page.wait_for_timeout(500)


def save_stars(page, n):
    """⭐ 찜한 개별 게임을 n개 저장합니다(번호는 서로 다르게)."""
    page.evaluate(f"""(() => {{
      for (let i = 0; i < {n}; i++) {{
        const a = 1 + (i % 30), b = 31 + (i % 14);
        const nums = [a, a + 1, b, 42 + (i % 3), 44, 45].join(',');
        const btn = document.createElement('button');
        toggleStarGame(nums, btn);
      }}
    }})()""")
    page.wait_for_timeout(500)


def seed_server_sets(page, uid, n):
    """서버(lotto_saved_sets)에 어떤 기기가 올린 보관 세트 n개를 흉내 냅니다."""
    rows = []
    for i in range(n):
        key = f"set:srv-{i}"
        games = [[1, 2, 3, 40, 41, 45 - (i % 3)]]
        rows.append({
            "user_id": uid, "kind": "set", "client_key": key, "label": "보관 세트",
            "round_target": 1255, "games": games,
            "snapshot": {"id": f"srv-{i}", "roundTarget": 1255, "mode": "balanced",
                         "modeLabel": "균형 추천", "games": games, "at": "2026-12-16"},
            "updated_at": "2026-12-16T00:00:00.000Z"
        })
    page.evaluate("(rows) => { const db = window.__MOCK__.DB; db.saved = rows; window.__MOCK__.save(); }", rows)


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # ================= 0) 로그인 전 — 10개 유지 =================
        page = new_page(browser, errors)
        page.evaluate("window.__MOCK__.logout()")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(600)
        clear_keeps(page, *APP_KEYS)
        page.reload(wait_until="load")
        page.wait_for_timeout(1000)
        page.evaluate("(() => { let t = Date.now(); Date.now = () => (t += 1000); })()")
        page.evaluate("generateAndRender()")
        page.wait_for_timeout(400)
        save_sets(page, 12)
        sets = local_sets(page)
        check("로그인 전 — 12개 저장해도 10개까지만 보관", len(sets) == 10, len(sets))
        page.close()

        # ================= 1) 일반 회원(u-2) — 10개 유지 =================
        page = new_page(browser, errors)
        login(page, "u-2")
        check("일반 회원 — 관리자가 아님", page.evaluate("!!(AUTH.profile && AUTH.profile.is_admin)") is False,
              page.evaluate("AUTH.profile && AUTH.profile.is_admin"))
        check("일반 회원 — 세트 한도 10", page.evaluate("savedSetsLimit()") == 10, page.evaluate("savedSetsLimit()"))
        clear_keeps(page, *APP_KEYS)
        page.evaluate("generateAndRender()")
        page.wait_for_timeout(400)
        save_sets(page, 12)
        sets = local_sets(page)
        check("일반 회원 — 12개 저장 시 10개", len(sets) == 10, len(sets))
        save_sets(page, 20)
        sets = local_sets(page)
        check("일반 회원 — 더 저장해도 10개 그대로", len(sets) == 10, len(sets))

        # 일반 회원 — 서버 병합도 10개
        clear_keeps(page, "lotto_saved_sets_v1", "lotto_sync_tombstones_v1", "lotto_sync_seen_v1")
        seed_server_sets(page, "u-2", 12)
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(800)
        check("일반 회원 — 서버 12세트 병합해도 10개", len(local_sets(page)) == 10, len(local_sets(page)))

        # 일반 회원 — ⭐ 찜은 한도 없음
        clear_keeps(page, "lotto_saved_games_v1")
        save_stars(page, 15)
        check("일반 회원 — ⭐ 찜 15개는 모두 유지", len(local_stars(page)) == 15, len(local_stars(page)))
        check("일반 회원 — 콘솔 오류 없음", not errors, str(errors[:3]))
        page.close()

        # ================= 2) 관리자(u-1) — 100개까지 =================
        errors.clear()
        page = new_page(browser, errors)
        login(page, "u-1")
        check("관리자 — is_admin 판별", page.evaluate("isAdminAccount()") is True,
              page.evaluate("AUTH.profile && AUTH.profile.is_admin"))
        check("관리자 — 세트 한도 100", page.evaluate("savedSetsLimit()") == 100, page.evaluate("savedSetsLimit()"))

        clear_keeps(page, *APP_KEYS)
        page.evaluate("generateAndRender()")
        page.wait_for_timeout(400)
        save_sets(page, 12)
        sets = local_sets(page)
        check("관리자 — 12개 저장 시 10개에서 잘리지 않음", len(sets) == 12, len(sets))
        save_sets(page, 8)
        sets = local_sets(page)
        check("관리자 — 20개까지 그대로", len(sets) == 20, len(sets))
        save_sets(page, 85)
        sets = local_sets(page)
        check("관리자 — 105개 저장 시 100개", len(sets) == 100, len(sets))
        first_id = page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]')[0].id")
        check("관리자 — 가장 최근 세트가 맨 앞", bool(first_id), first_id)

        # 관리자 — 화면에도 100개가 그대로 보임
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(800)
        cards = page.evaluate("document.querySelectorAll('#savedSetsList .saved-item').length")
        chips = page.evaluate(
            "Array.from(document.querySelectorAll('#setFilterChips .set-filter-chip')).map(e => e.innerText.replace(/\\n/g,' ').trim())")
        check("관리자 — 저장 탭 칩 «전체 (100)»", any(c.startswith("전체 (100)") for c in chips), chips)
        check("관리자 — 카드도 100개", cards == 100, cards)

        # 관리자 — ⭐ 찜은 한도 없음
        clear_keeps(page, "lotto_saved_games_v1")
        save_stars(page, 15)
        check("관리자 — ⭐ 찜 15개는 모두 유지", len(local_stars(page)) == 15, len(local_stars(page)))

        # 관리자 — 서버 병합도 12개가 잘리지 않음
        clear_keeps(page, "lotto_saved_sets_v1", "lotto_sync_tombstones_v1", "lotto_sync_seen_v1")
        seed_server_sets(page, "u-1", 12)
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(900)
        check("관리자 — 서버 12세트 병합 시 12개", len(local_sets(page)) == 12, len(local_sets(page)))

        clear_keeps(page, "lotto_saved_sets_v1", "lotto_sync_tombstones_v1", "lotto_sync_seen_v1")
        seed_server_sets(page, "u-1", 30)
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(900)
        check("관리자 — 서버 30세트 병합 시 30개", len(local_sets(page)) == 30, len(local_sets(page)))
        check("관리자 — 콘솔 오류 없음", not errors, str(errors[:3]))

        page.screenshot(path=str(ROOT / "shots" / "saved_sets_limit_admin.png"))
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
