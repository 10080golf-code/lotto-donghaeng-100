#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 1254회 반영 + 「최신 회차 확인」 실제 조회 + 저장번호 자동 당첨확인 점검
------------------------------------------------------------------------------------
실제 동행복권·프록시 없이, draws_data.js 와 동행복권 조회 API 를 모의 응답으로 바꿔 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_sync_latest.py

확인하는 것
  · 내장 데이터에 제1254회(2026.12.12 · 24,33,36,39,41,43 + 23)가 들어 있고
    배지 `1~1254회 분석` · `직전 1254회 (2026.12.12)` · 공 6개+보너스가 그려진다
  · 「🔄 최신 회차 확인」이 동행복권 조회 API 로 새 회차(1254)를 실제로 받아
    토스트 `1254회까지 반영했어요!` · 배지·직전 회차·메인 누적 당첨판까지 새로고침 없이 갱신
  · 받아 온 회차가 localStorage(lotto_extra_draws_v1)에 남고, 다음 방문에는 열자마자 복원
  · 이미 최신이면 `현재 1254회가 가장 최신 회차예요.` 만 뜨고 안내창이 열리지 않는다
  · 배포 파일·프록시·API 가 모두 막히면 그때만 「직접 조회가 어려워…」 안내창 + 동행복권 링크
  · 페이지를 열면 「📌 내 저장번호」 화면 맨 위에서 저장번호를 회차별로 자동 채점해 보여 준다
    (첫 화면에서는 자동 당첨확인 카드를 뺐고, 휴대폰 번호 저장 카드보다 위에 놓였다)
  · 새 회차가 반영되는 순간 그 카드·당첨확인·누적 당첨판이 함께 갱신된다
  · [📋 전체 보기](기본) / [🏆 당첨된 것만 보기] 두 버튼으로 저장번호·보관 세트를 골라 보고,
    당첨 건수 요약과 1~5등 칸이 함께 보인다
  · 누적 당첨판 세 곳(🏆 내 저장·다운로드 / 🌐 웹 전체 / 🎯 자동 당첨확인)에는
    「총 N게임 확인」「N게임 중」「(대기 N)」 같은 총 게임 수 문구가 없고 당첨 건수만 보인다
  · 확정 당첨(1~5등)은 '회차|정렬된 번호' 로 영구 이력(lotto_win_history_v1)에 남아,
    보관 세트를 삭제·비우기해도 첫 화면·웹 전체 누적 당첨 숫자가 줄지 않는다 (추첨 전에 지운
    번호도 추첨번호가 들어오면 자동 채점되어 이력에 남는다)
  · 당첨이 있는 보관 세트는 카드 안에서 당첨된 게임의 번호(맞힌 공 강조 + 등수 배지)가 바로 펼쳐진다
  · 당첨확인 화면의 「🏆 당첨된 게임만 모아 보기」가 각 저장 회차 기준으로 당첨 게임만 보여 준다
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
PORT = 8933

CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: '',
  SUPABASE_ANON_KEY: '',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

DRAW_1254 = {"r": 1254, "d": "20261212", "n": [24, 33, 36, 39, 41, 43], "b": 23}
DRAW_1253 = {"r": 1253, "d": "20261205", "n": [6, 12, 16, 20, 32, 41], "b": 18}

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


def bundled_js(max_round):
    """draws_data.js 를 max_round 까지만 남긴 모의 파일로 만듭니다."""
    text = (ROOT / "draws_data.js").read_text(encoding="utf-8")
    arr = json.loads(text[text.index("["):text.rindex("]") + 1])
    arr = [d for d in arr if d["r"] <= max_round]
    return "window.BASE_DRAWS = " + json.dumps(arr, ensure_ascii=False) + ";\n"


def api_body(draws):
    """동행복권 개편 조회 API 응답 형태로 감쌉니다(없는 회차는 list 가 빔)."""
    items = [{
        "ltEpsd": d["r"], "ltRflYmd": d["d"],
        "tm1WnNo": d["n"][0], "tm2WnNo": d["n"][1], "tm3WnNo": d["n"][2],
        "tm4WnNo": d["n"][3], "tm5WnNo": d["n"][4], "tm6WnNo": d["n"][5],
        "bnsWnNo": d["b"],
    } for d in draws]
    return {"resultCode": None, "resultMessage": None, "data": {"list": items}}


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


class Server(socketserver.TCPServer):
    allow_reuse_address = True


def new_page(browser, errors, bundled=None, api_draws=None, block_all=False,
             seed=None, width=420):
    """bundled: draws_data.js 로 내려 줄 모의 내용(None 이면 실제 파일)
       api_draws: 동행복권 API 가 알고 있는 회차 목록
       block_all: 배포 파일·API·프록시 요청을 모두 막음"""
    ctx = browser.new_context(viewport={"width": width, "height": 900}, locale="ko-KR")
    page = ctx.new_page()
    page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
    page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
    page.route("**/cdn.jsdelivr.net/**", lambda r: r.abort())

    if bundled is not None:
        page.route("**/draws_data.js*", lambda r: r.fulfill(status=200, content_type="application/javascript", body=bundled))

    draws = api_draws if api_draws is not None else []

    def api_handler(route):
        if block_all:
            return route.abort()
        url = route.request.url
        if "selectPstLt645InfoNew.do" in url:
            from urllib.parse import urlparse, parse_qs
            q = parse_qs(urlparse(url).query)
            try:
                r_no = int((q.get("srchLtEpsd") or ["0"])[0])
            except ValueError:
                r_no = 0
            found = [d for d in draws if d["r"] == r_no]
            return route.fulfill(status=200, content_type="application/json",
                                 headers={"Access-Control-Allow-Origin": "*"},
                                 body=json.dumps(api_body(found), ensure_ascii=False))
        return route.abort()

    page.route("**/selectPstLt645InfoNew.do*", api_handler)
    # 프록시·옛 주소는 쓰지 않는 경로 — 테스트에서는 늘 막아 둡니다.
    page.route("**/api.allorigins.win/**", lambda r: r.abort())
    page.route("**/corsproxy.io/**", lambda r: r.abort())
    page.route("**/api.codetabs.com/**", lambda r: r.abort())
    page.route("**/common.do?method=getLottoNumber*", lambda r: r.abort())

    if seed:
        page.add_init_script("(() => { const s = %s; for (const k in s) localStorage.setItem(k, s[k]); })();"
                             % json.dumps(seed, ensure_ascii=False))
    page.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
    page.wait_for_timeout(900)
    return page


def toast_text(page):
    return page.evaluate("document.getElementById('toast').textContent")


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

        # ---------------- 1) 내장 데이터에 1254회가 반영됐는가 ----------------
        errors = []
        page = new_page(browser, errors)
        check("내장 데이터 — 배지 1~1254회", page.inner_text("#roundBadge").strip() == "1~1254회 분석",
              page.inner_text("#roundBadge"))
        check("내장 데이터 — 직전 1254회 (2026.12.12)",
              "1254" in page.inner_text("#latestInfo") and "2026.12.12" in page.inner_text("#latestInfo"),
              page.inner_text("#latestInfo"))
        balls = page.evaluate("Array.from(document.querySelectorAll('#latestBalls .ball')).map(e => e.textContent.trim())")
        check("내장 데이터 — 24,33,36,39,41,43 + 23",
              [b for b in balls if b != "+"] == ["24", "33", "36", "39", "41", "43", "23"], balls)
        check("메인 — 자동 당첨확인 카드는 첫 화면에서 빠짐", page.evaluate(
            "!document.getElementById('latestAutoCheck') && !document.body.innerText.includes('직전 1254회 자동 당첨확인')"))
        check("콘솔 오류 없음(기본 화면)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 2) 🔄 최신 회차 확인 → 1254회 실제 반영 ----------------
        errors = []
        page = new_page(browser, errors, bundled=bundled_js(1253), api_draws=[DRAW_1254])
        page.evaluate("window.__noReload = 'kept'")
        check("출발점 — 1253회까지만 있는 배포본", "1253" in page.inner_text("#roundBadge"), page.inner_text("#roundBadge"))
        page.click("#syncBtn")
        page.wait_for_timeout(3500)
        check("조회 성공 — 토스트 '1254회까지 반영했어요!'", "1254회까지 반영했어요!" in toast_text(page), toast_text(page))
        check("조회 성공 — 배지 1~1254회", "1254" in page.inner_text("#roundBadge"), page.inner_text("#roundBadge"))
        check("조회 성공 — 직전 1254회 (2026.12.12) 표시",
              "1254" in page.inner_text("#latestInfo") and "2026.12.12" in page.inner_text("#latestInfo"),
              page.inner_text("#latestInfo"))
        balls = page.evaluate("Array.from(document.querySelectorAll('#latestBalls .ball')).map(e => e.textContent.trim())")
        check("조회 성공 — 새 당첨번호 공 24,33,36,39,41,43 + 23",
              [b for b in balls if b != "+"] == ["24", "33", "36", "39", "41", "43", "23"], balls)
        check("메인 — 새로고침 없이 그대로(화면 유지)", page.evaluate("window.__noReload") == "kept")
        check("조회 성공 — localStorage lotto_extra_draws_v1 에 1254 저장",
              page.evaluate("(JSON.parse(localStorage.getItem('lotto_extra_draws_v1') || '[]').map(d => d.r)).includes(1254)"),
              page.evaluate("localStorage.getItem('lotto_extra_draws_v1')"))
        board = page.inner_text("#topWinBoard")
        check("메인 — 누적 당첨판도 1254회 기준으로 갱신", "1254" in page.inner_text("#latestInfo") and board != "", board[:60])
        check("버튼 — 확인 후 원래 글자로 복귀", page.inner_text("#syncBtn").strip() == "🔄 최신 회차 확인",
              page.inner_text("#syncBtn"))
        check("콘솔 오류 없음(조회)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 3) 이미 최신이면 안내만 ----------------
        errors = []
        page = new_page(browser, errors, bundled=bundled_js(1254), api_draws=[])
        page.click("#syncBtn")
        page.wait_for_timeout(3000)
        check("이미 최신 — '현재 1254회가 가장 최신 회차예요.'", "현재 1254회가 가장 최신 회차예요." in toast_text(page),
              toast_text(page))
        check("이미 최신 — 안내창이 열리지 않음",
              page.evaluate("getComputedStyle(document.getElementById('infoModal')).display") == "none")
        check("이미 최신 — 배지 그대로 1254", "1254" in page.inner_text("#roundBadge"), page.inner_text("#roundBadge"))
        check("콘솔 오류 없음(이미 최신)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 4) 저장해 둔 새 회차 복원 ----------------
        errors = []
        page = new_page(browser, errors, bundled=bundled_js(1254), block_all=True,
                        seed={"lotto_extra_draws_v1": json.dumps(
                            [{"r": 1255, "d": "20261219", "n": [1, 2, 3, 4, 5, 6], "b": 7}])})
        check("복원 — 열자마자 1255회 반영", "1255" in page.inner_text("#roundBadge"), page.inner_text("#roundBadge"))
        check("복원 — 직전 1255회 (2026.12.19)", "1255" in page.inner_text("#latestInfo"), page.inner_text("#latestInfo"))
        check("콘솔 오류 없음(복원)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 5) 모두 막혔을 때만 안내창 + 링크 ----------------
        errors = []
        page = new_page(browser, errors, bundled=None, block_all=True)
        page.route("**/draws_data.js*", lambda r: r.abort())
        page.click("#syncBtn")
        page.wait_for_timeout(3500)
        body = page.inner_text("#infoModalBody")
        check("네트워크 실패 — 안내창 '직접 조회가 어려워'", "직접 조회가 어려워" in body, body[:80])
        check("네트워크 실패 — 동행복권 당첨결과 링크", page.evaluate(
            "Array.from(document.querySelectorAll('#infoModalBody a')).some(a => a.href.includes('dhlottery.co.kr'))"))
        check("네트워크 실패 — 화면은 1254회 그대로", "1254" in page.inner_text("#roundBadge"), page.inner_text("#roundBadge"))
        # 일부러 요청을 막은 경우라 'Failed to load resource' 는 정상 — 스크립트 오류만 봅니다.
        js_errors = [e for e in errors if "Failed to load resource" not in e]
        check("콘솔 오류 없음(실패 처리)", not js_errors, str(js_errors[:3]))
        page.context.close()

        # ---------------- 6) 「📌 내 저장번호」 맨 위 자동 당첨확인 ----------------
        errors = []
        # 1254회 3개 일치 = 5등, 1253회 4개 일치 = 4등, 꽝 1게임
        win5 = [24, 33, 36, 1, 2, 3]
        win4 = [6, 12, 16, 20, 7, 8]
        nothing = [1, 2, 3, 4, 5, 6]
        seed = {
            "lotto_saved_sets_v1": json.dumps([
                saved_set(1254, [win5, nothing]),
                saved_set(1253, [win4]),
            ], ensure_ascii=False),
            "lotto_saved_games_v1": json.dumps([{"nums": nothing, "roundTarget": 1254, "at": "12. 13."}],
                                               ensure_ascii=False),
        }
        page = new_page(browser, errors, seed=seed)
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(700)
        card = page.inner_text("#savedWinCard")
        check("저장번호 맨 위 — 자동 당첨확인 카드", "내 저장번호 자동 당첨확인" in card,
              card.replace("\n", " | ")[:160])
        summary_text = page.inner_text("#savedWinSummary")
        check("자동 채점 — 당첨 2건(5등·4등)", "당첨 2건" in summary_text and "5등 1건" in summary_text
              and "4등 1건" in summary_text, summary_text)
        check("자동 채점 — 총 게임 수 문구 없음", "게임 확인" not in summary_text and "3게임" not in summary_text,
              summary_text)
        top_meta = page.inner_text("#topWinBoard .top-win-meta")
        check("첫 화면 누적 당첨판 — '당첨 합계 2건'만", top_meta.strip() == "당첨 합계 2건", top_meta)
        web_meta = page.inner_text("#webAllWinBoard .web-win-meta")
        check("웹 전체 누적 당첨 — 회차 기준 + 당첨 건수만", "전체 회차 합산 · 당첨 2건 · 현재 기기 누적 기준" in web_meta
              and "게임" not in web_meta and "대기" not in web_meta, web_meta)
        check("자동 채점 — 1~5등 칸(5등·4등 각 1)", page.evaluate(
            "(() => { const b = document.querySelectorAll('#savedWinCard .top-win-box');"
            " return b.length === 5 && b[4].classList.contains('has-win') && b[4].querySelector('.top-win-cnt').textContent.trim() === '1'"
            " && b[3].classList.contains('has-win') && b[3].querySelector('.top-win-cnt').textContent.trim() === '1'; })()"))
        check("배치 — 돌아가기 버튼 아래 · 휴대폰 번호 카드보다 위", page.evaluate(
            "(() => { const c = document.getElementById('savedWinCard').getBoundingClientRect();"
            " const p = document.getElementById('phoneCardSaved').getBoundingClientRect();"
            " const back = document.querySelector('#panel-saved .btn-sec').getBoundingClientRect();"
            " return c.top >= back.top && c.top + c.height <= p.top + 1; })()"))
        check("기본 선택 — 📋 전체 보기", page.evaluate(
            "document.getElementById('savedViewAllBtn').getAttribute('aria-pressed') === 'true'"
            " && document.getElementById('savedViewWinBtn').getAttribute('aria-pressed') === 'false'"))
        check("전체 보기 — 찜 게임·보관 세트가 모두 보임", page.evaluate(
            "document.querySelectorAll('#savedGamesList .saved-pick-chk').length === 1"
            " && document.querySelectorAll('#savedSetsList .saved-item').length === 2"),
              page.inner_text("#savedGamesList").replace("\n", " | ")[:120])
        check("콘솔 오류 없음(자동 채점)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 7) 새 회차 반영 순간 자동 채점도 함께 갱신 ----------------
        errors = []
        seed = {"lotto_saved_sets_v1": json.dumps([saved_set(1254, [win5, nothing])], ensure_ascii=False)}
        page = new_page(browser, errors, bundled=bundled_js(1253), api_draws=[DRAW_1254], seed=seed)
        before = page.evaluate("document.getElementById('savedWinSummary').textContent")
        check("반영 전 — 1253회까지라 아직 추첨 전", "추첨이 끝난 저장번호가 아직 없어요" in before
              and "추첨 전 번호 있음" in before and "2게임" not in before, before)
        page.click("#syncBtn")
        page.wait_for_timeout(3500)
        after = page.evaluate("document.getElementById('savedWinSummary').textContent")
        check("반영 직후 — 저장번호 카드가 1254회 기준으로 다시 채점", "당첨 1건" in after
              and "게임 확인" not in after and "2게임" not in after, after)
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(500)
        check("반영 직후 — 카드 제목·5등 칸 1", page.evaluate(
            "(() => { const b = document.querySelectorAll('#savedWinCard .top-win-box');"
            " return document.getElementById('savedWinCard').innerText.includes('내 저장번호 자동 당첨확인')"
            " && b[4].querySelector('.top-win-cnt').textContent.trim() === '1'; })()"))
        check("반영 직후 — 누적 당첨판도 5등 1건", page.evaluate(
            "(() => { const b = document.querySelectorAll('#topWinBoard .top-win-box')[4];"
            " return b.querySelector('.top-win-cnt').textContent.trim() === '1'; })()"))
        check("반영 직후 — 토스트로 알려 줌", "1254회까지 반영했어요!" in toast_text(page), toast_text(page))
        check("콘솔 오류 없음(반영 직후)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 8) [📋 전체 보기] ↔ [🏆 당첨된 것만 보기] ----------------
        errors = []
        page = new_page(browser, errors, seed=seed)
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(600)
        # 전체 보기 — 당첨이 있는 세트는 카드 안에서 당첨 게임이 바로 펼쳐짐
        set_titles = page.inner_text("#savedSetsList")
        check("전체 보기 — 세트에 🏆 1건 표시", "🏆 1건" in set_titles, set_titles.replace("\n", " | ")[:160])
        check("전체 보기 — 세트 안에 당첨 게임 번호(맞힌 공 강조)가 바로 펼쳐짐", page.evaluate(
            "(() => { const w = document.querySelector('#savedSetsList .set-win-games');"
            " if (!w) return false; const hit = w.querySelectorAll('.saved-win-row .ball.hit').length;"
            " return hit === 3 && !!w.querySelector('.saved-win-row .rank-badge'); })()"))
        page.click("#savedViewWinBtn")
        page.wait_for_timeout(600)
        check("필터 — 버튼이 당첨된 것만 보기로 바뀜", page.evaluate(
            "document.getElementById('savedViewWinBtn').getAttribute('aria-pressed') === 'true'"
            " && document.getElementById('savedViewAllBtn').getAttribute('aria-pressed') === 'false'"))
        listed = page.inner_text("#savedWinCard")
        check("필터 — 카드 안에 당첨된 게임이 보임", "5등" in listed, listed.replace("\n", " | ")[:200])
        set_titles = page.inner_text("#savedSetsList")
        check("필터 — 당첨 게임이 든 보관 세트만 남음", "🏆 1건" in set_titles, set_titles.replace("\n", " | ")[:160])
        page.click("#savedViewAllBtn")
        page.wait_for_timeout(500)
        check("필터 해제 — 전체 보기로 복귀", page.evaluate(
            "document.getElementById('savedViewAllBtn').getAttribute('aria-pressed') === 'true'"))
        check("필터 해제 — 카드의 당첨 목록은 접히고 세트 목록은 그대로", page.evaluate(
            "!document.getElementById('savedWinList') && !!document.querySelector('#savedSetsList .set-win-games')"))
        check("콘솔 오류 없음(필터)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 10) 당첨확인 화면 — 당첨된 게임만 모아 보기 ----------------
        errors = []
        seed2 = {
            "lotto_saved_sets_v1": json.dumps([saved_set(1254, [win5, nothing]), saved_set(1253, [win4])],
                                              ensure_ascii=False),
        }
        page = new_page(browser, errors, seed=seed2)
        page.evaluate("switchTab('check')")
        page.wait_for_timeout(600)
        page.select_option("#checkTargetSel", "win:all")
        page.wait_for_timeout(500)
        lst = page.inner_text("#checkGamesList")
        check("당첨확인 — 당첨 게임만 모아 보기(5등·4등)", "5등" in lst and "4등" in lst, lst.replace("\n", " | ")[:200])
        check("당첨확인 — 각 저장 회차가 함께 표시", "1253회" in lst and "1254회" in lst, lst.replace("\n", " | ")[:200])
        check("당첨확인 — 요약 '당첨 2건'", "당첨 2건" in page.inner_text("#checkPrizeSummary"),
              page.inner_text("#checkPrizeSummary"))
        check("콘솔 오류 없음(당첨확인)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 11) 390px 가로 넘침 · 스크린샷 ----------------
        errors = []
        page = new_page(browser, errors, seed=seed, width=390)
        page.wait_for_timeout(400)
        overflow_main = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 메인 가로 넘침 0", overflow_main <= 0, overflow_main)
        page.screenshot(path=str(ROOT / "shots" / "sync_latest_main_390.png"))
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(500)
        page.click("#savedViewWinBtn")
        page.wait_for_timeout(500)
        overflow_saved = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 내 저장번호 가로 넘침 0(필터 ON)", overflow_saved <= 0, overflow_saved)
        page.screenshot(path=str(ROOT / "shots" / "sync_latest_win_only_390.png"), full_page=False)
        page.set_viewport_size({"width": 1280, "height": 900})
        page.wait_for_timeout(400)
        page.screenshot(path=str(ROOT / "shots" / "sync_latest_win_only_desktop.png"))
        check("콘솔 오류 없음(마지막)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 12) 저장함에서 지워도 누적 당첨은 그대로 (2026-12-13) ----------------
        errors = []
        win5b = [24, 33, 43, 11, 12, 13]      # 1254회 3개 일치 = 5등
        seed3 = {
            "lotto_saved_sets_v1": json.dumps([
                saved_set(1254, [win5, win5b]),      # 5등 2건
                saved_set(1253, [win4]),             # 4등 1건
                saved_set(1254, [win5]),             # 같은 번호가 든 세트 — 겹쳐 세지 않아야 함
            ], ensure_ascii=False),
        }
        page = new_page(browser, errors, seed=seed3)
        top_before = page.evaluate(
            "Array.from(document.querySelectorAll('#topWinBoard .top-win-cnt')).map(e => e.textContent.trim())")
        web_before = page.evaluate(
            "Array.from(document.querySelectorAll('#webAllWinBoard .web-win-cnt')).map(e => e.textContent.trim())")
        check("영구 이력 — 삭제 전 4등 1 · 5등 2 (첫 화면)", top_before == ["0", "0", "0", "1", "2"], top_before)
        check("영구 이력 — 삭제 전 4등 1 · 5등 2 (웹 전체)", web_before == ["0", "0", "0", "1", "2"], web_before)
        hist_keys = page.evaluate("Object.keys(JSON.parse(localStorage.getItem('lotto_win_history_v1') || '{}'))")
        check("영구 이력 — '회차|정렬된 번호' 키로 당첨 3건만(중복 방지)", len(hist_keys) == 3, hist_keys)
        top_meta = page.inner_text("#topWinBoard .top-win-meta")
        check("영구 이력 — 첫 화면 문구 '당첨 합계 3건' · 게임 수 없음", top_meta.strip() == "당첨 합계 3건", top_meta)

        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(500)
        page.evaluate("removeSavedSet(0)")          # 5등 2건이 든 세트 삭제
        page.wait_for_timeout(400)
        check("삭제 — 저장함 세트 2개로 줄어듦",
              page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_sets_v1')||'[]').length") == 2)
        top_after = page.evaluate(
            "Array.from(document.querySelectorAll('#topWinBoard .top-win-cnt')).map(e => e.textContent.trim())")
        web_after = page.evaluate(
            "Array.from(document.querySelectorAll('#webAllWinBoard .web-win-cnt')).map(e => e.textContent.trim())")
        check("삭제 뒤 — 첫 화면 누적 당첨 그대로(4등 1 · 5등 2)", top_after == ["0", "0", "0", "1", "2"], top_after)
        check("삭제 뒤 — 웹 전체 누적 당첨 그대로(4등 1 · 5등 2)", web_after == ["0", "0", "0", "1", "2"], web_after)

        page.evaluate("clearSavedSets()")           # 보관 세트 전체 비우기
        page.wait_for_timeout(400)
        check("비우기 — 저장함 세트 0개",
              page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_sets_v1')||'[]').length") == 0)
        top_clear = page.evaluate(
            "Array.from(document.querySelectorAll('#topWinBoard .top-win-cnt')).map(e => e.textContent.trim())")
        web_clear = page.evaluate(
            "Array.from(document.querySelectorAll('#webAllWinBoard .web-win-cnt')).map(e => e.textContent.trim())")
        check("비우기 뒤 — 첫 화면 누적 당첨 그대로(4등 1 · 5등 2)", top_clear == ["0", "0", "0", "1", "2"], top_clear)
        check("비우기 뒤 — 웹 전체 누적 당첨 그대로(4등 1 · 5등 2)", web_clear == ["0", "0", "0", "1", "2"], web_clear)
        check("비우기 뒤 — 문구 '당첨 합계 3건' 유지",
              page.inner_text("#topWinBoard .top-win-meta").strip() == "당첨 합계 3건",
              page.inner_text("#topWinBoard .top-win-meta"))
        page.evaluate("switchTab('home')")
        page.wait_for_timeout(300)
        check("비우기 뒤 — 첫 화면 카드가 그대로 보임",
              page.evaluate("!!document.getElementById('topWinBoard').innerText"))
        check("콘솔 오류 없음(영구 이력)", not errors, str(errors[:3]))
        page.context.close()

        # ---------------- 13) 추첨 전에 지운 번호도 추첨되면 자동 채점 ----------------
        errors = []
        DRAW_1255 = {"r": 1255, "d": "20261219", "n": [1, 2, 3, 4, 5, 6], "b": 7}
        late_nums = [1, 2, 3, 4, 5, 45]              # 1255회 5개 일치 = 3등
        seed4 = {"lotto_saved_sets_v1": json.dumps([saved_set(1255, [late_nums])], ensure_ascii=False)}
        page = new_page(browser, errors, bundled=bundled_js(1254), api_draws=[DRAW_1255], seed=seed4)
        check("추첨 전 — 첫 화면 '추첨 대기 중'", "추첨 대기 중" in page.inner_text("#topWinBoard .top-win-meta"),
              page.inner_text("#topWinBoard .top-win-meta"))
        check("추첨 전 — 이력에 pending 으로 남음", page.evaluate(
            "Object.values(JSON.parse(localStorage.getItem('lotto_win_history_v1')||'{}'))"
            ".some(e => e.pending && Number(e.r) === 1255)"))
        page.evaluate("clearSavedSets()")
        page.wait_for_timeout(400)
        check("추첨 전 — 세트를 비워도 대기 표시 유지",
              "추첨 대기 중" in page.inner_text("#topWinBoard .top-win-meta"),
              page.inner_text("#topWinBoard .top-win-meta"))
        page.click("#syncBtn")
        page.wait_for_timeout(3500)
        late = page.evaluate(
            "Array.from(document.querySelectorAll('#topWinBoard .top-win-cnt')).map(e => e.textContent.trim())")
        check("추첨 후 — 지운 세트도 자동 채점돼 3등 1건", late == ["0", "0", "1", "0", "0"], late)
        late_web = page.evaluate(
            "Array.from(document.querySelectorAll('#webAllWinBoard .web-win-cnt')).map(e => e.textContent.trim())")
        check("추첨 후 — 웹 전체에도 3등 1건", late_web[2] == "1", late_web)   # 웹 전체는 새로 뽑힌 생성 번호도 함께 셉니다
        check("콘솔 오류 없음(추첨 전 삭제)", not errors, str(errors[:3]))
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
