#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 저장번호 폰↔PC 자동 연동 점검
------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)를 끼워 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_saved_sync.py

확인하는 것
  · 로그인 전에는 서버(lotto_saved_sets)를 건드리지 않는다
  · 카카오 로그인 직후, 버튼을 누르지 않아도 이 기기의 저장번호가 서버로 자동 업로드된다
  · 새 기기(로컬 저장 비움)에서 로그인만 하면 서버의 저장번호가 자동으로 내려온다
  · ⭐ 저장·세트 보관·다운로드 기록이 저장하는 순간 서버에 upsert 된다
  · 삭제하면 서버에서도 delete 되고, 새로고침해도 되살아나지 않는다(지움 표시)
  · 다른 기기가 같은 항목을 다시 올려도 이 기기에서 지운 항목은 되살아나지 않고 서버에서도 지운다
  · 병합 안내 토스트는 한 번만(60초 안 반복 없음)
  · 수동 ☁️ 서버 백업 / ⬇️ 백업 가져오기 버튼은 그대로 동작한다
  · 저장 탭에 자동 연동 상태 줄이 보인다
  · 콘솔 오류 없음
"""
import http.server
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8923

CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

APP_KEYS = ["lotto_saved_games_v1", "lotto_saved_sets_v1", "lotto_downloaded_sets_v1",
            "lotto_sync_tombstones_v1", "lotto_gen_history_v1"]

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
    return page


def login(page):
    page.evaluate("window.__MOCK__.login('u-1')")
    page.evaluate("refreshAccount()")
    page.wait_for_timeout(2600)   # 로그인 뒤 자동 동기화(1.2초 뒤)까지 기다립니다


def saved_rows(page):
    return page.evaluate("window.__MOCK__.DB.saved || []")


def saved_calls(page):
    return [c for c in page.evaluate("window.__MOCK__.calls") if c.get("table") == "lotto_saved_sets"]


def local_stars(page):
    return page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_games_v1') || '[]')")


def local_sets(page):
    return page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]')")


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = new_page(browser, errors)
        # 다음 회차는 내장 데이터에서 계산합니다(회차가 늘어도 테스트가 따라가도록).
        # STATS 는 let 전역이라 window.STATS 가 아닌 전역 이름으로 읽습니다(회차가 늘면 다음 회차도 따라가게).
        NR = page.evaluate("(typeof STATS !== 'undefined' && STATS && STATS.latest) ? STATS.latest.r + 1 : 0")
        assert NR, "STATS.latest 를 읽지 못했습니다"
        page.evaluate("window.__MOCK__.logout()")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(600)

        # ---------------- 0) 로그인 전 — 서버를 건드리지 않음 ----------------
        check("시작 — 로그인 전 저장 탭 상태 줄",
              "카카오 로그인하면" in page.locator("#savedSyncNote").inner_text(),
              page.locator("#savedSyncNote").inner_text())
        page.evaluate("(() => { const b = document.createElement('button'); toggleStarGame('1,2,3,4,5,6', b); })()")
        page.wait_for_timeout(400)
        check("로그인 전 — 이 기기에만 저장", len(local_stars(page)) == 1, local_stars(page))
        check("로그인 전 — 서버 요청 없음", len(saved_calls(page)) == 0, saved_calls(page))

        # ---------------- 1) 로그인 직후 자동 업로드 ----------------
        login(page)
        rows = saved_rows(page)
        check("로그인 직후 — 기존 저장번호 자동 업로드", len(rows) == 1, rows)
        check("로그인 직후 — 종류는 star", bool(rows) and rows[0].get("kind") == "star", rows[:1])
        check("로그인 직후 — 열쇠 규칙 star:회차:번호",
              bool(rows) and str(rows[0].get("client_key", "")).startswith("star:") and
              str(rows[0].get("client_key", "")).endswith("1,2,3,4,5,6"), rows[:1])
        check("로그인 직후 — snapshot·games 함께 저장",
              bool(rows) and isinstance(rows[0].get("snapshot"), dict) and rows[0]["snapshot"].get("nums") == [1, 2, 3, 4, 5, 6],
              rows[:1])
        check("로그인 직후 — 상태 줄이 자동 연동으로",
              "자동 연동 켜짐" in page.locator("#savedSyncNote").inner_text(),
              page.locator("#savedSyncNote").inner_text())

        # ---------------- 2) 새 기기 — 로그인만 하면 자동으로 내려옴 ----------------
        page.evaluate("(() => { const ls = localStorage; " + "".join([f"ls.removeItem('{k}'); " for k in APP_KEYS]) + "})()")
        page.reload(wait_until="load")
        page.wait_for_timeout(3000)   # 세션 복구 → 자동 동기화
        check("새 기기 — 로그인 상태 유지", page.locator("#acctChip").inner_text().find("청풍") >= 0,
              page.locator("#acctChip").inner_text().replace("\n", " "))
        check("새 기기 — 서버의 찜 번호 자동 도착", len(local_stars(page)) == 1, local_stars(page))
        check("새 기기 — 저장 개수 표시(내 저장번호)",
              page.locator("#savedCnt").inner_text() == "1", page.locator("#savedCnt").inner_text())
        check("새 기기 — 버튼 없이 자동(서버 재업로드 없음)", len(saved_rows(page)) == 1, len(saved_rows(page)))

        # ---------------- 3) 병합 안내 토스트는 한 번만 ----------------
        page.evaluate("window.__toasts = []; const __o = showToast; window.showToast = (m) => { window.__toasts.push(m); __o(m); };")
        page.evaluate(f"""(() => {{
          const db = window.__MOCK__.DB;
          db.saved.push({{ user_id: 'u-1', kind: 'star', client_key: 'star:{NR}:7,8,9,10,11,12',
            label: '찜한 게임', games: [[7,8,9,10,11,12]],
            snapshot: {{ nums: [7,8,9,10,11,12], roundTarget: {NR}, at: '2026-12-10' }},
            updated_at: new Date().toISOString() }});
          window.__MOCK__.save();
        }})()""")
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(500)
        toasts = [t for t in page.evaluate("window.__toasts") if t and "맞췄어요" in t]
        check("병합 — 다른 기기 번호가 이 기기에도", len(local_stars(page)) == 2, local_stars(page))
        check("병합 — 안내 토스트 1회", len(toasts) == 1, toasts)
        page.evaluate(f"""(() => {{
          const db = window.__MOCK__.DB;
          db.saved.push({{ user_id: 'u-1', kind: 'star', client_key: 'star:{NR}:13,14,15,16,17,18',
            label: '찜한 게임', games: [[13,14,15,16,17,18]],
            snapshot: {{ nums: [13,14,15,16,17,18], roundTarget: {NR}, at: '2026-12-10' }},
            updated_at: new Date().toISOString() }});
          window.__MOCK__.save();
        }})()""")
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(500)
        toasts = [t for t in page.evaluate("window.__toasts") if t and "맞췄어요" in t]
        check("병합 — 60초 안에는 토스트를 다시 띄우지 않음", len(toasts) == 1, toasts)
        check("병합 — 새 항목은 조용히 합쳐짐", len(local_stars(page)) == 3, local_stars(page))

        # ---------------- 3-1) 관리자여도 다른 회원 저장번호는 섞이지 않음 ----------------
        page.evaluate(f"""(() => {{
          const db = window.__MOCK__.DB;
          db.saved.push({{ user_id: 'u-2', kind: 'star', client_key: 'star:{NR}:40,41,42,43,44,45',
            label: '찜한 게임', games: [[40,41,42,43,44,45]],
            snapshot: {{ nums: [40,41,42,43,44,45], roundTarget: {NR}, at: '2026-12-10' }},
            updated_at: new Date().toISOString() }});
          window.__MOCK__.save();
        }})()""")
        before = len(saved_calls(page))
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(500)
        sel = [c for c in saved_calls(page)[before:] if c.get("mode") == "select"]
        check("다른 회원 번호 — 조회에 user_id 조건", bool(sel) and ["user_id", "u-1"] in (sel[0].get("filters") or []),
              sel[:1])
        check("다른 회원 번호 — 내 기기에 섞이지 않음", not any(
            ",".join(str(n) for n in g["nums"]) == "40,41,42,43,44,45" for g in local_stars(page)), len(local_stars(page)))

        # ---------------- 3-2) 다른 기기에서 지운 번호는 이 기기에서도 사라짐 ----------------
        page.evaluate(f"""(() => {{
          const db = window.__MOCK__.DB;
          db.saved = db.saved.filter(r => r.client_key !== 'star:{NR}:1,2,3,4,5,6');
          window.__MOCK__.save();
        }})()""")
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(500)
        check("다른 기기에서 삭제 — 이 기기에서도 사라짐", not any(
            ",".join(str(n) for n in g["nums"]) == "1,2,3,4,5,6" for g in local_stars(page)), local_stars(page))
        check("다른 기기에서 삭제 — 저장 개수도 줄어듦", len(local_stars(page)) == 2, len(local_stars(page)))
        check("다른 기기에서 삭제 — 지운 번호를 다시 올리지 않음", not any(
            str(r.get("client_key")) == f"star:{NR}:1,2,3,4,5,6" for r in saved_rows(page)), len(saved_rows(page)))

        # ---------------- 4) 저장하는 순간 서버 upsert ----------------
        before = len(saved_calls(page))
        page.evaluate("(() => { const b = document.createElement('button'); toggleStarGame('21,22,23,24,25,26', b); })()")
        page.wait_for_timeout(600)
        ups = [c for c in saved_calls(page)[before:] if c.get("mode") == "upsert"]
        check("⭐ 저장 — 서버 upsert 즉시 호출", len(ups) == 1, str(ups[:1])[:160])
        check("⭐ 저장 — 방금 번호가 서버에", any(
            str(r.get("client_key", "")).endswith("21,22,23,24,25,26") for r in saved_rows(page)), len(saved_rows(page)))

        page.evaluate("saveCurrentSet()")
        page.wait_for_timeout(600)
        set_rows = [r for r in saved_rows(page) if r.get("kind") == "set"]
        check("세트 보관 — 서버에 set 행 저장", len(set_rows) == 1, set_rows[:1])
        check("세트 보관 — 세트 열쇠 set:<id>", bool(set_rows) and str(set_rows[0].get("client_key", "")).startswith("set:"),
              set_rows[:1])

        page.evaluate("recordDownloadedSet()")
        page.wait_for_timeout(600)
        dl_rows = [r for r in saved_rows(page) if r.get("kind") == "download"]
        check("다운로드 기록 — 서버에 download 행 저장", len(dl_rows) == 1, dl_rows[:1])

        # ---------------- 5) 삭제 — 서버에서도 지우고 되살아나지 않음 ----------------
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(400)
        target = "21,22,23,24,25,26"
        idx = next((i for i, g in enumerate(local_stars(page)) if ",".join(str(n) for n in g["nums"]) == target), 0)
        before = len(saved_calls(page))
        page.evaluate(f"removeSavedGame({idx})")
        page.wait_for_timeout(700)
        dels = [c for c in saved_calls(page)[before:] if c.get("mode") == "delete"]
        check("삭제 — 서버 delete 즉시 호출", len(dels) >= 1, str(dels[:1])[:200])
        check("삭제 — 서버에서도 사라짐", not any(
            str(r.get("client_key", "")).endswith(target) for r in saved_rows(page)), len(saved_rows(page)))
        check("삭제 — 이 기기에서도 사라짐", not any(
            ",".join(str(n) for n in g["nums"]) == target for g in local_stars(page)), len(local_stars(page)))

        page.reload(wait_until="load")
        page.wait_for_timeout(3000)
        check("삭제 뒤 새로고침 — 되살아나지 않음", not any(
            ",".join(str(n) for n in g["nums"]) == target for g in local_stars(page)), len(local_stars(page)))

        # 다른 기기가 같은 번호를 다시 올린 상황
        page.evaluate(f"""(() => {{
          const db = window.__MOCK__.DB;
          db.saved.push({{ user_id: 'u-1', kind: 'star', client_key: 'star:{NR}:{target}',
            label: '찜한 게임', games: [[{target}]],
            snapshot: {{ nums: [{target}], roundTarget: {NR}, at: '2026-12-10' }},
            updated_at: new Date().toISOString() }});
          window.__MOCK__.save();
        }})()""")
        page.evaluate("syncSavedNumbers({ force: true })")
        page.wait_for_timeout(700)
        check("지운 번호 — 다른 기기가 올려도 이 기기에서 안 살아남", not any(
            ",".join(str(n) for n in g["nums"]) == target for g in local_stars(page)), len(local_stars(page)))
        check("지운 번호 — 서버에서도 다시 지움", not any(
            str(r.get("client_key", "")).endswith(target) for r in saved_rows(page)), len(saved_rows(page)))

        # ---------------- 6) 수동 백업·가져오기 버튼 유지 ----------------
        page.evaluate("openMembership()")
        page.wait_for_timeout(500)
        body = page.locator("#memberModalBody").inner_text()
        check("수동 버튼 — ☁️ 서버 백업 그대로", "저장번호 서버 백업" in body, body[-200:].replace("\n", " "))
        check("수동 버튼 — ⬇️ 백업 가져오기 그대로", "서버 백업 가져오기" in body, body[-200:].replace("\n", " "))
        page.evaluate("closeMembership()")
        page.evaluate("backupSavedToServer()")
        page.wait_for_timeout(700)
        check("수동 백업 — 안내 문구", "백업했어요" in page.locator("#toast").inner_text(),
              page.locator("#toast").inner_text())
        page.evaluate("restoreSavedFromServer()")
        page.wait_for_timeout(1200)
        check("수동 가져오기 — 새 기록 없으면 안내", "이미 이 기기에" in page.locator("#toast").inner_text(),
              page.locator("#toast").inner_text())

        # ---------------- 7) 로그아웃 상태에서는 서버 요청 없음 ----------------
        page.evaluate("logoutKakao()")
        page.wait_for_timeout(600)
        before = len(saved_calls(page))
        page.evaluate("(() => { const b = document.createElement('button'); toggleStarGame('31,32,33,34,35,36', b); })()")
        page.wait_for_timeout(700)
        check("로그아웃 — 저장해도 서버 요청 없음", len(saved_calls(page)) == before, len(saved_calls(page)) - before)
        check("로그아웃 — 상태 줄이 로그인 안내로", "카카오 로그인하면" in page.locator("#savedSyncNote").inner_text(),
              page.locator("#savedSyncNote").inner_text())

        check("콘솔 오류 없음", not errors, str(errors[:3]))
        page.screenshot(path=str(ROOT / "shots" / "saved_sync_saved_tab.png"))
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
