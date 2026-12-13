#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 🌐 웹 전체 누적 당첨 — 전 회원 DB(Supabase) 합산 점검
---------------------------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)로 확인합니다.
가짜 서버도 실제 SQL(downloads/로또_전회원_누적당첨.sql)과 같은 규칙으로
record_lotto_wins · get_lotto_global_wins 를 흉내 냅니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_global_wins.py

확인하는 것
  · 첫 화면 🌐 카드가 이 기기 기록이 아니라 전 회원 합산(Supabase)을 보여 준다
  · 내 저장·생성 번호의 확정 1~5등이 서버(record_lotto_wins)에 자동으로 올라간다
    (로그인: user_id 기준 · 로그인 전: 이 기기 열쇠 client_id 기준)
  · 같은 당첨을 여러 번 채점·다시 보내도 서버에는 한 줄만 쌓인다(중복 방지)
  · 서로 다른 회원이 같은 회차·같은 번호로 당첨되면 각각 1건씩 합산된다
  · 드롭다운에서 회차(1253회)를 고르면 그 회차의 전 회원 합산을 따로 조회한다
  · SQL 을 아직 실행하지 않은 서버(PGRST202)면 콘솔 오류 없이 기기 누적으로 보여 준다
  · 오프라인(요청 실패)이어도 콘솔 오류 없이 기기 누적으로 보여 준다
  · 전 회원 합산에만 있는 회차도 드롭다운 목록에 나온다
  · 390px 가로 넘침 0 · 콘솔 오류 0
"""
import http.server
import json
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8941

CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

MEMBERS = [
    {"id": "u-1", "nickname": "청풍", "email": "a@test.kr", "referral_code": "A1234", "is_admin": True,
     "membership_until": None, "trial_granted_at": None, "created_at": "2026-11-05T01:00:00.000Z"},
    {"id": "u-2", "nickname": "나그네", "email": "b@test.kr", "referral_code": "B2345", "is_admin": False,
     "membership_until": None, "trial_granted_at": None, "created_at": "2026-12-01T02:00:00.000Z"},
]

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


class Server(socketserver.TCPServer):
    allow_reuse_address = True


def gwin(draw_no, rank, win_key, actor="u:u-2", user_id="u-2", client_id=None):
    """가짜 서버(lotto_global_wins) 한 줄."""
    return {
        "id": "gw-%s-%s-%s" % (draw_no, win_key, actor),
        "draw_no": draw_no, "rank": rank, "win_key": win_key,
        "user_id": user_id, "client_id": client_id, "actor_key": actor,
        "created_at": "2026-12-13T01:00:00.000Z",
    }


def mock_db(user="u-1", global_wins=None):
    return {
        "user": ({"id": user, "email": "a@test.kr", "user_metadata": {"nickname": "청풍"}} if user else None),
        "members": MEMBERS, "deposits": [], "posts": [], "saved": [],
        "globalWins": global_wins or [],
    }


def new_page(browser, errors, db=None, seed=None, extra_init=None, no_global_rpc=False,
             net_fail=False, width=420):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, locale="ko-KR")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
    page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
    page.route("**/cdn.jsdelivr.net/**", lambda r: r.abort())
    page.route("**/supabase-js*/**", lambda r: r.abort())

    if db is not None:
        page.add_init_script("(() => { localStorage.setItem('__MOCK_LOTTO__', %s); })();"
                             % json.dumps(json.dumps(db, ensure_ascii=False), ensure_ascii=False))
    if seed:
        page.add_init_script("(() => { const s = %s; for (const k in s) localStorage.setItem(k, s[k]); })();"
                             % json.dumps(seed, ensure_ascii=False))
    page.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
    if no_global_rpc or net_fail:
        flags = []
        if no_global_rpc:
            flags.append("window.__MOCK__.noGlobalRpc = true;")
        if net_fail:
            flags.append("window.__MOCK__.globalNetFail = true;")
        page.add_init_script("".join(flags))
    if extra_init:
        page.add_init_script(extra_init)

    page.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
    page.wait_for_timeout(2600)      # 자동 전송(1.2초 뒤)까지 기다립니다
    return page


def counts(page):
    return page.evaluate(
        "Array.from(document.querySelectorAll('#webAllWinBoard .web-win-cnt')).map(e => e.textContent.trim())")


def meta(page):
    return page.inner_text("#webAllWinBoard .web-win-meta")


def rows(page):
    return page.evaluate("window.__MOCK__.DB.globalWins || []")


def rpc_calls(page, name):
    return [c for c in page.evaluate("window.__MOCK__.calls") if c.get("rpc") == name]


def refresh(page):
    page.evaluate("invalidateWebGlobal(); renderWebAllWinBoard();")
    page.wait_for_timeout(500)


def saved_set(round_target, games, mode="balanced"):
    return {
        "id": 1, "roundTarget": round_target, "mode": mode, "modeKey": mode,
        "modeLabel": "⚖️ 균형 추천", "sheets": (len(games) + 4) // 5,
        "games": games, "at": "12. 13. 08:00",
    }


def main():
    httpd = Server(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # ---------------- 1) 다른 회원이 쌓아 둔 당첨이 그대로 보인다 ----------------
        errors = []
        page = new_page(browser, errors, db=mock_db("u-1", [
            gwin(1254, 5, "1254|1,2,3,24,33,36"),
            gwin(1254, 5, "1254|4,5,6,24,33,43"),
            gwin(1253, 3, "1253|6,12,16,20,32,41"),
        ]))
        check("전 회원 합산 — 1~5등 칸(3등 1 · 5등 2)", counts(page) == ["0", "0", "1", "0", "2"], counts(page))
        check("전 회원 합산 — 문구 '전체 회차 합산 · 당첨 3건 · 전 회원 누적'",
              meta(page).strip() == "전체 회차 합산 · 당첨 3건 · 전 회원 누적", meta(page))
        check("전 회원 합산 — '현재 기기 누적' 문구가 사라짐", "현재 기기" not in meta(page), meta(page))
        check("전 회원 합산 — get_lotto_global_wins 호출",
              bool(rpc_calls(page, "get_lotto_global_wins")),
              str(rpc_calls(page, "get_lotto_global_wins")[:1])[:160])
        check("전 회원 합산 — 합산에만 있는 회차도 드롭다운에",
              page.evaluate("Array.from(document.querySelectorAll('#webAllWinBoard .web-win-sel option')).map(o => o.value)")
              .count("1253") == 1,
              page.evaluate("Array.from(document.querySelectorAll('#webAllWinBoard .web-win-sel option')).map(o => o.value)"))
        check("콘솔 오류 없음(전 회원 합산)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 2) 내 확정 당첨이 서버로 올라간다 ----------------
        errors = []
        win5 = [24, 33, 36, 1, 2, 3]        # 1254회 3개 = 5등
        win4 = [6, 12, 16, 20, 7, 8]        # 1253회 4개 = 4등
        seed = {"lotto_saved_sets_v1": json.dumps(
            [saved_set(1254, [win5, [1, 2, 3, 4, 5, 6]]), saved_set(1253, [win4])], ensure_ascii=False)}
        page = new_page(browser, errors, db=mock_db("u-1", []), seed=seed)
        pushed = rows(page)
        check("자동 전송 — 서버에 2건", len(pushed) == 2, str(pushed)[:200])
        check("자동 전송 — 회원(user_id) 기준·등수 5·4",
              sorted([(r["rank"], r["user_id"], r["actor_key"]) for r in pushed]) ==
              [(4, "u-1", "u:u-1"), (5, "u-1", "u:u-1")], str(pushed)[:200])
        check("자동 전송 — win_key 는 '회차|정렬된 번호'",
              sorted(r["win_key"] for r in pushed) == ["1253|6,7,8,12,16,20", "1254|1,2,3,24,33,36"],
              sorted(r["win_key"] for r in pushed))
        check("자동 전송 — 기기 열쇠(client_id)도 함께 보냄",
              bool(pushed) and all(r.get("client_id") for r in pushed),
              str([r.get("client_id") for r in pushed])[:120])
        rec = rpc_calls(page, "record_lotto_wins")
        check("자동 전송 — record_lotto_wins 1회 호출", len(rec) == 1, str(rec[:1])[:160])
        check("자동 전송 — 카드가 전 회원 누적으로 바뀜",
              meta(page).strip() == "전체 회차 합산 · 당첨 2건 · 전 회원 누적" and counts(page) == ["0", "0", "0", "1", "1"],
              meta(page) + " / " + str(counts(page)))
        check("자동 전송 — 보낸 표시 저장(재전송 방지)",
              page.evaluate("Object.keys(JSON.parse(localStorage.getItem('lotto_global_wins_sent_v1') || '{}')).length") == 2,
              page.evaluate("localStorage.getItem('lotto_global_wins_sent_v1')"))

        # ---------------- 3) 중복 전송·중복 집계 방지 ----------------
        page.evaluate("pushGlobalWins()")
        page.wait_for_timeout(700)
        page.evaluate("pushGlobalWins()")
        page.wait_for_timeout(700)
        check("중복 방지 — 다시 보내도 서버 2건 그대로", len(rows(page)) == 2, len(rows(page)))
        # 같은 당첨 번호가 든 세트를 하나 더 저장해도 한 줄만
        page.evaluate("""(() => {
            const sets = JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]');
            sets.push(%s);
            localStorage.setItem('lotto_saved_sets_v1', JSON.stringify(sets));
            renderWebAllWinBoard(); renderTopWinBoard();
        })()""" % json.dumps(saved_set(1254, [win5]), ensure_ascii=False))
        page.wait_for_timeout(2200)
        check("중복 방지 — 같은 번호 세트가 늘어도 서버 그대로", len(rows(page)) == 2, len(rows(page)))
        check("중복 방지 — 카드 숫자 그대로(4등 1 · 5등 1)", counts(page) == ["0", "0", "0", "1", "1"], counts(page))

        # ---------------- 4) 서로 다른 회원이 같은 번호로 당첨 → 각각 1건 ----------------
        page.evaluate("""(() => {
            window.__MOCK__.DB.globalWins.push(%s);
            invalidateWebGlobal();
        })()""" % json.dumps(gwin(1254, 5, "1254|1,2,3,24,33,36"), ensure_ascii=False))
        refresh(page)
        check("다른 회원 같은 번호 — 5등 2건으로 합산", counts(page) == ["0", "0", "0", "1", "2"], counts(page))
        check("다른 회원 같은 번호 — 문구 '당첨 3건'", "당첨 3건" in meta(page), meta(page))

        # ---------------- 5) 드롭다운 — 회차별 합산 ----------------
        page.select_option("#webAllWinBoard .web-win-sel", "1253")
        page.wait_for_timeout(700)
        args = [c.get("args") for c in rpc_calls(page, "get_lotto_global_wins")]
        check("회차 선택 — p_draw_no 1253 으로 조회", any(a and a.get("p_draw_no") == 1253 for a in args), str(args)[-200:])
        check("회차 선택 — 1253회 4등 1건만", counts(page) == ["0", "0", "0", "1", "0"], counts(page))
        check("회차 선택 — 문구 '1253회 · 당첨 1건 · 전 회원 누적'",
              meta(page).strip() == "1253회 · 당첨 1건 · 전 회원 누적", meta(page))
        page.select_option("#webAllWinBoard .web-win-sel", "all")
        page.wait_for_timeout(700)
        check("회차 선택 — 전체로 돌아오면 3건", "당첨 3건" in meta(page), meta(page))
        check("콘솔 오류 없음(전송·회차)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 6) 로그인 전(anon) 방문자도 합산에 쌓인다 ----------------
        errors = []
        hist = {"1254|1,2,3,24,33,36": {"r": 1254, "nums": [1, 2, 3, 24, 33, 36], "rank": 5,
                                        "pending": False, "saved": False}}
        page = new_page(browser, errors, db=mock_db(None, []),
                        seed={"lotto_win_history_v1": json.dumps(hist, ensure_ascii=False)})
        anon_rows = rows(page)
        check("로그인 전 — 서버에 1건", len(anon_rows) == 1, str(anon_rows)[:200])
        check("로그인 전 — actor_key 가 이 기기 열쇠(c:...)",
              bool(anon_rows) and str(anon_rows[0]["actor_key"]).startswith("c:")
              and anon_rows[0]["user_id"] is None, str(anon_rows)[:160])
        check("로그인 전 — 카드도 전 회원 누적", "전 회원 누적" in meta(page) and counts(page)[4] == "1",
              meta(page) + " / " + str(counts(page)))
        check("콘솔 오류 없음(로그인 전)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 7) SQL 미실행 서버 — 조용히 기기 누적 ----------------
        errors = []
        page = new_page(browser, errors, db=mock_db("u-1", []), seed=seed, no_global_rpc=True)
        check("SQL 미실행 — 기기 누적으로 표시", "현재 기기 누적" in meta(page) and "전 회원 합산 준비 중" in meta(page),
              meta(page))
        check("SQL 미실행 — 기기 기록 숫자 유지(4등 1 · 5등 1)",
              counts(page) == ["0", "0", "0", "1", "1"], counts(page))
        tries = len(rpc_calls(page, "record_lotto_wins"))
        check("SQL 미실행 — 다시 시도하지 않음(1회 이하)", tries <= 1, tries)
        page.wait_for_timeout(1500)
        check("SQL 미실행 — 기다려도 호출이 늘지 않음", len(rpc_calls(page, "record_lotto_wins")) <= 1,
              len(rpc_calls(page, "record_lotto_wins")))
        check("콘솔 오류 없음(SQL 미실행)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 8) 오프라인 — 조용히 기기 누적 ----------------
        errors = []
        page = new_page(browser, errors, db=mock_db("u-1", []), seed=seed, net_fail=True)
        check("오프라인 — 기기 누적으로 표시", "현재 기기 누적" in meta(page), meta(page))
        check("오프라인 — 기기 기록 숫자 유지(4등 1 · 5등 1)",
              counts(page) == ["0", "0", "0", "1", "1"], counts(page))
        js_errors = [e for e in errors if "Failed to load resource" not in e]
        check("콘솔 오류 없음(오프라인)", not js_errors, str(js_errors[:3]))
        page.context.close()

        # ---------------- 9) 390px 가로 넘침 · 스크린샷 ----------------
        errors = []
        page = new_page(browser, errors, db=mock_db("u-1", [
            gwin(1254, 4, "1254|1,2,3,4,24,33"),
            gwin(1254, 5, "1254|1,2,3,24,33,36"),
            gwin(1255, 1, "1255|1,2,3,4,5,6"),
        ]), width=390)
        over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 메인 가로 넘침 0", over <= 0, over)
        check("390px — 전 회원 누적 표시", "전 회원 누적" in meta(page) and counts(page)[0] == "1",
              meta(page) + " / " + str(counts(page)))
        page.screenshot(path=str(ROOT / "shots" / "global_wins_main_390.png"))
        check("콘솔 오류 없음(390px)", not errors, str(errors[:3]))
        page.context.close()

        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
