#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 📲 바탕화면에 앱 깔기(PWA 설치) 배너 점검 (2026-12-10)
------------------------------------------------------------------
실제 Supabase 없이 config.js 를 비운 정적 모드로 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_install_banner.py

확인하는 것
  A. 홈(번호 생성 화면) 상단 — 🎁 경품 이벤트 칸 위에 「📲 바탕화면에 로또 앱 깔기」 배너
     · 제목 · 설명 · [설치/방법 보기] 버튼 · ✕ 닫기
  B. 설치 팝업(beforeinstallprompt)이 없는 브라우저 → 「방법 보기」 → 기기별 안내 창
     · 번호 순서가 보이고 「나중에 할게요」로 닫으면 이번 세션에는 배너가 숨는다
  C. ✕ 를 누르면 이 기기(localStorage)에서 다시 보이지 않는다
  D. beforeinstallprompt 를 받으면 버튼이 「설치」로 바뀌고, 누르면 prompt() 가 불린다
     · 수락(accepted)하면 배너가 사라진다
  E. 이미 앱(standalone)으로 열린 경우 배너가 뜨지 않는다
  F. 기기 판별 — 카톡 인앱 · 아이폰 Safari · 안드로이드 크롬 · PC
  G. manifest.json · sw.js 가 200 으로 내려오고 서비스 워커가 등록된다
  H. 390px 가로 넘침 0 · 콘솔 오류 0
"""
import http.server
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8924
BASE = f"http://127.0.0.1:{PORT}"
SHOTS = ROOT / "shots"
SHOTS.mkdir(exist_ok=True)

# 정적 모드 — 서버 키를 비워 둡니다(기존 static 배포와 같은 상태).
CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: '', SUPABASE_ANON_KEY: '', KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

UA_KAKAO = ("Mozilla/5.0 (Linux; Android 13; SM-S918B) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36 KAKAOTALK 10.3.0")
UA_IPHONE = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_2 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.2 Mobile/15E148 Safari/604.1")
UA_ANDROID = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36")

STANDALONE_PATCH = """(() => {
  const m = window.matchMedia.bind(window);
  window.matchMedia = (q) => (String(q).indexOf('display-mode: standalone') >= 0)
    ? { matches: true, media: q, onchange: null, addEventListener(){}, removeEventListener(){}, addListener(){}, removeListener(){} }
    : m(q);
})();"""

# 브라우저가 보내는 설치 신호를 흉내 냅니다(크롬 계열에서 실제로 오는 이벤트).
FAKE_BIP = """(() => {
  const ev = new Event('beforeinstallprompt');
  ev.prompt = function(){ window.__prompted = (window.__prompted || 0) + 1; };
  ev.userChoice = Promise.resolve({ outcome: 'accepted', platform: 'web' });
  window.dispatchEvent(ev);
})();"""

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


def make_page(browser, errors, ua=None, init=None, viewport=(420, 900)):
    kw = {"viewport": {"width": viewport[0], "height": viewport[1]}, "locale": "ko-KR"}
    if ua:
        kw["user_agent"] = ua
    ctx = browser.new_context(**kw)
    ctx.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
    ctx.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
    ctx.route("**/supabase-js*/**", lambda r: r.abort())
    if init:
        ctx.add_init_script(init)
    pg = ctx.new_page()
    pg.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
    pg.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    pg.on("dialog", lambda d: d.accept())
    pg.goto(f"{BASE}/index.html", wait_until="load")
    pg.wait_for_timeout(700)
    return ctx, pg


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()

        # ---------------- A. 홈 배너 자리·문구 ----------------
        ctx, pg = make_page(browser, errors)
        card = pg.locator("#installCtaLot")
        check("A1 홈 — 📲 설치 배너가 보임(로그인 전에도)", card.is_visible())
        card_box = card.bounding_box()
        ev_box = pg.locator("#eventBanner").bounding_box()
        phone_box = pg.locator("#phoneCardGen").bounding_box()
        check("A2 홈 — 🎁 경품 이벤트 칸 위에 자리잡음",
              card_box and ev_box and card_box["y"] < ev_box["y"],
              f"설치 y={(card_box or {}).get('y')} · 경품 y={(ev_box or {}).get('y')}")
        check("A3 경품 칸은 여전히 휴대폰 번호 칸 위",
              ev_box and phone_box and ev_box["y"] < phone_box["y"])
        txt = card.inner_text()
        check("A4 문구 — 「바탕화면에 로또 앱 깔기」", "바탕화면에 로또 앱 깔기" in txt, txt)
        check("A5 문구 — 홈 화면 아이콘·주소창 없이 안내",
              "홈 화면에 아이콘으로 만들어 두고 주소창 없이 편하게 씁니다" in txt, txt)
        check("A6 버튼 — 설치 신호 없으면 「방법 보기」",
              pg.inner_text("#btnInstallLot").strip() == "방법 보기",
              pg.inner_text("#btnInstallLot"))
        check("A7 닫기 ✕ 버튼 있음", pg.locator("#btnInstallLotClose").is_visible())
        pg.screenshot(path=str(SHOTS / "lotto_install_home.png"))
        pg.locator("#installCtaLot").screenshot(path=str(SHOTS / "lotto_install_card.png"))

        # ---------------- B. 방법 보기 → 기기별 안내 ----------------
        pg.click("#btnInstallLot")
        pg.wait_for_timeout(300)
        check("B1 「방법 보기」 → 안내 창 열림",
              pg.locator("#installModal").is_visible())
        steps = pg.locator("#installBody .ins-steps li").count()
        check("B2 안내 — 번호 순서 2개 이상", steps >= 2, steps)
        check("B3 안내 — PC 브라우저 안내", "컴퓨터 브라우저" in pg.inner_text("#installBody"),
              pg.inner_text("#installBody")[:80])
        pg.screenshot(path=str(SHOTS / "lotto_install_guide_desktop.png"))
        pg.click("#btnInstallLater")
        pg.wait_for_timeout(200)
        check("B4 「나중에 할게요」 → 창 닫힘", not pg.locator("#installModal").is_visible())
        check("B5 「나중에」 뒤 이번 세션 배너 숨김", not pg.locator("#installCtaLot").is_visible())
        pg.reload(wait_until="load")
        pg.wait_for_timeout(600)
        check("B6 새로고침해도 이번 세션은 숨김(닫은 기억)", not pg.locator("#installCtaLot").is_visible())
        ctx.close()

        # ---------------- C. ✕ → 이 기기에서 다시 안 보기 ----------------
        ctx, pg = make_page(browser, errors)
        pg.click("#btnInstallLotClose")
        pg.wait_for_timeout(200)
        check("C1 ✕ → 배너 숨김", not pg.locator("#installCtaLot").is_visible())
        check("C2 ✕ → 이 기기에 기억(localStorage)",
              pg.evaluate("localStorage.getItem('lotto_install_hide_v1')") == "1",
              pg.evaluate("localStorage.getItem('lotto_install_hide_v1')"))
        pg.reload(wait_until="load")
        pg.wait_for_timeout(600)
        check("C3 새로고침해도 다시 보이지 않음", not pg.locator("#installCtaLot").is_visible())
        ctx.close()

        # ---------------- D. beforeinstallprompt → 설치 팝업 ----------------
        ctx, pg = make_page(browser, errors)
        pg.evaluate(FAKE_BIP)   # 페이지가 뜬 뒤 브라우저가 설치 신호를 보낸 상황
        pg.wait_for_timeout(300)
        check("D1 설치 신호를 받으면 버튼이 「설치」",
              pg.inner_text("#btnInstallLot").strip() == "설치",
              pg.inner_text("#btnInstallLot"))
        pg.click("#btnInstallLot")
        pg.wait_for_timeout(400)
        check("D2 「설치」 → 브라우저 설치 팝업(prompt) 호출",
              pg.evaluate("window.__prompted || 0") == 1,
              pg.evaluate("window.__prompted || 0"))
        check("D3 수락(accepted) → 배너 사라짐", not pg.locator("#installCtaLot").is_visible())
        check("D4 수락 → 이 기기에 설치 완료로 기억",
              pg.evaluate("localStorage.getItem('lotto_install_hide_v1')") == "1",
              pg.evaluate("localStorage.getItem('lotto_install_hide_v1')"))
        ctx.close()

        # ---------------- E. standalone → 자동 숨김 ----------------
        ctx, pg = make_page(browser, errors, init=STANDALONE_PATCH)
        check("E1 앱(standalone)으로 열림 감지",
              pg.evaluate("window.__lottoInstallInfo().standalone") is True,
              pg.evaluate("window.__lottoInstallInfo()"))
        check("E2 앱으로 열면 배너 자동 숨김", not pg.locator("#installCtaLot").is_visible())
        ctx.close()

        # ---------------- F. 기기 판별 ----------------
        cases = [(UA_KAKAO, "kakao", "카카오톡"), (UA_IPHONE, "ios", "Safari"),
                 (UA_ANDROID, "android", "Chrome")]
        for ua, want, word in cases:
            ctx, pg = make_page(browser, errors, ua=ua)
            got = pg.evaluate("window.__lottoInstallInfo().platform")
            check(f"F {want} — 기기 판별", got == want, got)
            pg.click("#btnInstallLot")
            pg.wait_for_timeout(300)
            body = pg.inner_text("#installBody")
            check(f"F {want} — 안내 글에 {word} 언급", word in body, body[:80])
            pg.screenshot(path=str(SHOTS / f"lotto_install_guide_{want}.png"))
            ctx.close()

        # ---------------- G. manifest · sw.js · 서비스 워커 ----------------
        ctx, pg = make_page(browser, errors)
        mf = pg.evaluate("""async () => {
            const r = await fetch('manifest.json'); const j = await r.json();
            return { ok: r.ok, name: j.name, icons: (j.icons || []).length, display: j.display };
        }""")
        check("G1 manifest.json — 200 · 이름 · 아이콘 2개 · standalone",
              mf.get("ok") and mf.get("name") == "로또 동행수 100" and mf.get("icons") == 2
              and mf.get("display") == "standalone", mf)
        sw = pg.evaluate("""async () => {
            const r = await fetch('sw.js'); const t = await r.text();
            return { ok: r.ok, hasFetch: t.indexOf('fetch') >= 0 };
        }""")
        check("G2 sw.js — 200 · fetch 처리기 있음", sw.get("ok") and sw.get("hasFetch"), sw)
        reg = pg.evaluate("""async () => {
            if (!('serviceWorker' in navigator)) return 'no-sw-api';
            for (let i = 0; i < 40; i++) {
              const r = await navigator.serviceWorker.getRegistration();
              if (r) return r.active ? 'active' : (r.installing || r.waiting ? 'pending' : 'none');
              await new Promise(s => setTimeout(s, 100));
            }
            return 'none';
        }""")
        check("G3 서비스 워커 등록됨", reg in ("active", "pending"), reg)
        ctx.close()

        # ---------------- H. 좁은 화면 ----------------
        ctx, pg = make_page(browser, errors, viewport=(390, 844))
        overflow = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("H1 390px — 가로 넘침 0", overflow <= 0, overflow)
        pg.click("#btnInstallLot")
        pg.wait_for_timeout(300)
        overflow2 = pg.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("H2 390px — 안내 창 열어도 가로 넘침 0", overflow2 <= 0, overflow2)
        pg.screenshot(path=str(SHOTS / "lotto_install_guide_390.png"))
        ctx.close()

        check("콘솔 오류 없음", len(errors) == 0, errors[:4])
        browser.close()

    ok = sum(1 for _, v in results if v)
    print(f"\n=== {ok}/{len(results)} 통과 ===")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
