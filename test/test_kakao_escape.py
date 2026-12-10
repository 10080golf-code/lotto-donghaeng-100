#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 카톡 인앱 브라우저 → 크롬·사파리로 열기 점검
----------------------------------------------------------------
실제 카톡 없이 User-Agent 만 바꿔 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_kakao_escape.py

확인하는 것
  · 안드로이드 카톡 + 비로그인: 상단에 「크롬으로 열기」 배너, intent:// 주소 규칙, 자동 전환 1회(세션 가드)
  · 같은 세션에서 새로고침해도 자동 전환을 다시 시도하지 않는다
  · 카톡(안드로이드)에서는 카카오 로그인 버튼을 눌러도 OAuth 를 시작하지 않고 안내를 먼저 보여 준다
  · 「링크 복사」가 지금 주소(?ref= 포함)를 복사한다
  · 「계속 둘러보기」를 누르면 배너가 숨고, 그 세션에서는 다시 뜨지 않는다
  · 아이폰 카톡: Safari 로 열기 안내 + 링크 복사(크롬 버튼은 숨김), 로그인은 그대로 가능
  · 크롬(비카톡): 배너 없음. 로그인하면 설치 배너가 바로 보인다(앱으로 열지 않은 상태)
  · 콘솔 오류 없음(외부 앱 실행 차단 안내는 제외)
"""
import http.server
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8927

CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

UA_ANDROID_KAKAO = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/120.0.0.0 Mobile Safari/537.36 KAKAOTALK 10.2.0")
UA_IPHONE_KAKAO = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
                   "(KHTML, like Gecko) Mobile/15E148 KAKAOTALK 10.2.0")
UA_ANDROID_CHROME = ("Mozilla/5.0 (Linux; Android 13; SM-G991B) AppleWebKit/537.36 (KHTML, like Gecko) "
                     "Chrome/120.0.0.0 Mobile Safari/537.36")

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


def open_page(browser, ua, path="index.html", errors=None):
    ctx = browser.new_context(viewport={"width": 420, "height": 900}, locale="ko-KR", user_agent=ua)
    page = ctx.new_page()
    if errors is not None:
        page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
        page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
    page.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
    page.route("**/supabase-js*/**", lambda r: r.abort())
    page.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
    page.goto(f"http://127.0.0.1:{PORT}/{path}", wait_until="load")
    page.wait_for_timeout(1200)
    return page


def visible(page, sel):
    return page.evaluate("(s) => { const el = document.querySelector(s); return !!el && !el.hidden && getComputedStyle(el).display !== 'none'; }", sel)


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # ================= 안드로이드 카톡 + 초대 링크 =================
        page = open_page(browser, UA_ANDROID_KAKAO, "index.html?ref=A1234", errors)
        page.evaluate("window.__MOCK__.logout()")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(400)

        check("안드로이드 카톡 — 배너 보임", visible(page, "#kakaoEscape"))
        check("안드로이드 카톡 — 제목", "크롬으로 열면" in page.locator("#keTitle").inner_text(),
              page.locator("#keTitle").inner_text())
        check("안드로이드 카톡 — 「크롬으로 열기」 버튼",
              visible(page, "#keOpen") and "크롬으로 열기" in page.locator("#keOpen").inner_text()
              and "로그인 1번" in page.locator("#keOpen").inner_text(), page.locator("#keOpen").inner_text())
        check("안드로이드 카톡 — 안내에 초대 코드", "A1234" in page.locator("#keSub").inner_text(),
              page.locator("#keSub").inner_text().replace("\n", " "))
        check("안드로이드 카톡 — 링크 복사 버튼", visible(page, "#keCopy"))
        check("안드로이드 카톡 — 계속 둘러보기 버튼", visible(page, "#keStay"))

        intent = page.evaluate("externalBrowserUrl()")
        expect = ("intent://127.0.0.1:%d/index.html?ref=A1234#Intent;scheme=https;"
                  "package=com.android.chrome;S.browser_fallback_url=" % PORT)
        check("안드로이드 카톡 — intent:// 주소 규칙", intent.startswith(expect) and intent.endswith(";end"),
              intent)
        check("안드로이드 카톡 — 자동 전환 1회 시도(세션 가드)",
              page.evaluate("sessionStorage.getItem('lotto_kakao_escape_try_v1')") == "1")
        page.reload(wait_until="load")
        page.wait_for_timeout(1000)
        check("새로고침 — 자동 전환을 다시 시도하지 않음(가드 유지)",
              page.evaluate("sessionStorage.getItem('lotto_kakao_escape_try_v1')") == "1")

        # 로그인 버튼 — 카톡(안드로이드)에서는 OAuth 를 시작하지 않음
        page.evaluate("window.__MOCK__.logout()")
        page.evaluate("closeInfo()")
        page.evaluate("loginKakao()")
        page.wait_for_timeout(500)
        check("카톡(안드로이드) — 로그인 눌러도 OAuth 시작 안 함", page.evaluate("__MOCK__.user") is None,
              page.evaluate("__MOCK__.user"))
        check("카톡(안드로이드) — 대신 크롬 안내를 보여 줌", visible(page, "#kakaoEscape"))
        check("카톡(안드로이드) — 안내 토스트", "크롬" in page.locator("#toast").inner_text(),
              page.locator("#toast").inner_text())

        # 링크 복사
        page.evaluate("Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: (t) => { window.__copied = t; return Promise.resolve(); } } });")
        page.click("#keCopy")
        page.wait_for_timeout(300)
        copied = page.evaluate("window.__copied")
        check("링크 복사 — 지금 주소(?ref 포함)", copied == f"http://127.0.0.1:{PORT}/index.html?ref=A1234", copied)

        # 계속 둘러보기
        page.click("#keStay")
        page.wait_for_timeout(200)
        check("계속 둘러보기 — 배너 숨김", not visible(page, "#kakaoEscape"))
        check("계속 둘러보기 — 세션에 기록", page.evaluate("sessionStorage.getItem('lotto_kakao_stay_v1')") == "1")
        page.reload(wait_until="load")
        page.wait_for_timeout(1000)
        check("새로고침 — 계속 둘러보기면 배너 다시 안 뜸", not visible(page, "#kakaoEscape"))
        check("카톡 안에서도 번호 기능은 그대로", page.locator("#savedCnt").count() == 1)

        # ================= 아이폰 카톡 =================
        page2 = open_page(browser, UA_IPHONE_KAKAO, "index.html?invite=B2345", errors)
        page2.evaluate("window.__MOCK__.logout()")
        page2.evaluate("refreshAccount()")
        page2.wait_for_timeout(300)
        check("아이폰 카톡 — 배너 보임", visible(page2, "#kakaoEscape"))
        check("아이폰 카톡 — Safari 안내", "Safari" in page2.locator("#keTitle").inner_text(),
              page2.locator("#keTitle").inner_text())
        check("아이폰 카톡 — Safari 여는 순서 안내", "Safari로 열기" in page2.locator("#keSub").inner_text(),
              page2.locator("#keSub").inner_text().replace("\n", " "))
        check("아이폰 카톡 — 크롬 버튼은 숨김", not visible(page2, "#keOpen"))
        check("아이폰 카톡 — 링크 복사 버튼", visible(page2, "#keCopy"))
        check("아이폰 카톡 — 자동 전환 시도 없음",
              page2.evaluate("sessionStorage.getItem('lotto_kakao_escape_try_v1')") is None)
        page2.evaluate("loginKakao()")
        page2.wait_for_timeout(600)
        check("아이폰 카톡 — 로그인은 그대로 가능", page2.evaluate("!!__MOCK__.user") is True,
              page2.evaluate("__MOCK__.user"))

        # ================= 크롬(카톡 아님) =================
        page3 = open_page(browser, UA_ANDROID_CHROME, "index.html?ref=C3456", errors)
        check("크롬 — 카톡 배너 없음", not visible(page3, "#kakaoEscape"))
        page3.evaluate("localStorage.setItem('lotto_install_later_v1','1'); sessionStorage.setItem('lotto_install_later_v1','1');")
        page3.evaluate("paintInstall()")
        check("크롬 — 로그인 전 '나중에'로 설치 배너 숨김 상태",
              not visible(page3, "#installCtaLot"))
        page3.evaluate("window.__MOCK__.login('u-1')")
        page3.evaluate("refreshAccount()")
        page3.wait_for_timeout(900)
        check("크롬 — 로그인하면 설치 배너가 바로 보임", visible(page3, "#installCtaLot"))
        check("크롬 — 설치 배너 문구", "바탕화면에 로또 앱 깔기" in page3.locator("#installCtaLot").inner_text())
        check("크롬 — 앱으로 열지 않은 상태", page3.evaluate("isStandaloneApp()") is False)
        check("크롬 — 앱 설치 전에는 배너 유지(paintInstall)", page3.evaluate("window.__lottoInstallInfo().showable") is True)

        # ================= 컴퓨터 브라우저 =================
        page4 = open_page(browser, UA_ANDROID_CHROME.replace("Android", "Windows NT"))
        check("데스크톱 — 카톡 배너 없음", not visible(page4, "#kakaoEscape"))

        blocked = [e for e in errors if ("intent" not in e.lower() and "not allowed to launch" not in e.lower()
                                         and "err_unknown_url_scheme" not in e.lower())]
        check("콘솔 오류 없음", not blocked, str(blocked[:3]))
        page.screenshot(path=str(ROOT / "shots" / "kakao_escape_android.png"))
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
