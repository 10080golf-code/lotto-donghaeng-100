#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 🎁 경품 이벤트 칸 + 참여 게시판(글·사진) 점검
------------------------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)를 끼워 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_event_banner.py

확인하는 것
  · 홈(번호 생성 화면) 맨 위, 「📱 내 휴대폰 번호 저장」 위에 🎁 경품 이벤트 칸이 보인다
  · 기본 문구: 배지 「🎁 경품 이벤트」 · 기간 「진행 예정」 · 제목 「오픈 기념 경품 이벤트」
    · 설명(동행수 100과 함께하는 특별 경품 이벤트…) · 「눌러서 경품 이벤트 보기 →」
  · 누르면 경품 이벤트 상세 안내창이 열리고 경품 · 기간 · 참여 방법 + 참여 게시판이 보인다
  · Enter 키(버튼 기본 동작)로도 열리고, Escape·닫기로 닫힌다
  · 비로그인: 「카카오 로그인 후 글·사진을 올릴 수 있어요」 + 로그인 버튼, 작성칸은 없다
  · 로그인: 글 + 사진 올리기 → 목록에 닉네임·내용·사진이 나오고 Storage 업로드 경로가 내 uid 폴더다
  · 내 글 삭제 · 관리자는 남의 글도 「관리자 삭제」
  · 게시판 표가 아직 없는 서버(SQL 미실행)에서는 안내만 보이고 콘솔 오류가 없다
  · 관리자 탭: 🎁 경품 이벤트 배너 카드에서 켜기/끄기 · 제목·기간·설명 수정이 홈에 바로 반영된다
  · 390px 가로 넘침 0 · 콘솔 오류 0
"""
import base64
import http.server
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8923

# 서버 키를 채운 상태(가짜) — 카카오 로그인·게시판 흐름을 봅니다.
CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

# 1x1 빨간 PNG — 사진 첨부 시험용
PNG_1PX = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 420, "height": 900}, locale="ko-KR")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
        page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
        page.on("dialog", lambda d: d.accept())
        page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
        page.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
        page.route("**/supabase-js*/**", lambda r: r.abort())
        page.route("**/public.test/**", lambda r: r.fulfill(status=200, content_type="image/png", body=PNG_1PX))
        page.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
        page.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
        page.wait_for_timeout(700)
        page.evaluate("try{localStorage.removeItem('lotto_giveaway_event_v1')}catch(e){}")
        page.evaluate("window.__MOCK__.logout(); refreshAccount();")
        page.wait_for_timeout(500)
        page.evaluate("renderGiveawayBanner()")

        # ---------------- 1. 홈 이벤트 칸 ----------------
        card = page.locator("#eventBanner")
        check("홈 — 🎁 경품 이벤트 칸이 보임", card.is_visible())
        card_box = card.bounding_box()
        phone_box = page.locator("#phoneCardGen").bounding_box()
        check("홈 — 「내 휴대폰 번호 저장」 위에 자리잡음",
              card_box and phone_box and card_box["y"] < phone_box["y"],
              f"카드 y={(card_box or {}).get('y')} · 번호칸 y={(phone_box or {}).get('y')}")
        check("홈 — 배지 「🎁 경품 이벤트」", page.inner_text("#evBadge").strip() == "🎁 경품 이벤트",
              page.inner_text("#evBadge"))
        check("홈 — 기간 「진행 예정」", page.inner_text("#evPeriod").strip() == "진행 예정",
              page.inner_text("#evPeriod"))
        check("홈 — 제목 「오픈 기념 경품 이벤트」", page.inner_text("#evTitle").strip() == "오픈 기념 경품 이벤트",
              page.inner_text("#evTitle"))
        body_txt = page.inner_text("#evBody")
        check("홈 — 설명에 특별 경품 이벤트·추첨 안내",
              "특별 경품 이벤트" in body_txt and "추첨" in body_txt and "곧 공개" in body_txt, body_txt)
        check("홈 — 안내 «눌러서 경품 이벤트 보기 →»", "눌러서 경품 이벤트 보기" in page.inner_text("#eventBanner"))
        check("홈 — 친구 초대 문구가 아니다",
              "친구" not in page.inner_text("#eventBanner").replace("친구 초대하기", ""))

        # ---------------- 2. 상세 안내창 ----------------
        card.click()
        page.wait_for_selector("#giveawayModal", state="visible")
        modal = page.locator("#giveawayModal")
        mtext = modal.inner_text()
        check("상세창 — 열림", modal.is_visible())
        check("상세창 — 제목", "오픈 기념 경품 이벤트" in mtext)
        check("상세창 — 경품 항목", "🎁 경품" in mtext)
        check("상세창 — 기간 항목", "📅 기간" in mtext and "진행 예정" in mtext)
        check("상세창 — 참여 방법 항목", "🙋 참여 방법" in mtext)
        check("상세창 — 참여 게시판 자리", page.locator("#evBoard").count() == 1)

        # ---------------- 3. 비로그인 게시판 ----------------
        page.wait_for_timeout(400)
        board = page.inner_text("#evBoard")
        check("게시판(비로그인) — 카카오 로그인 안내", "카카오 로그인 후 글·사진을 올릴 수 있어요" in board, board[:80])
        check("게시판(비로그인) — 로그인 버튼", page.locator("#evBoard .ev-login-btn").count() == 1)
        check("게시판(비로그인) — 작성칸 없음", page.locator("#evPostText").count() == 0)
        check("게시판 — 비로그인도 글 목록은 읽힘(빈 목록 안내)", "아직 올라온 글이 없어요" in board, board[:80])

        # ---------------- 4. Escape / Enter ----------------
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)
        check("상세창 — Escape 로 닫힘", not modal.is_visible())
        page.locator("#eventBanner").focus()
        page.keyboard.press("Enter")
        page.wait_for_timeout(200)
        check("상세창 — Enter 키로 열림", modal.is_visible())
        page.locator("#giveawayModal .modal-head .chip").click()
        page.wait_for_timeout(150)
        check("상세창 — 닫기 버튼", not modal.is_visible())

        # ---------------- 5. 로그인 후 글·사진 올리기 ----------------
        page.evaluate("window.__MOCK__.login('u-1')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(700)
        page.evaluate("openGiveaway()")
        page.wait_for_selector("#evPostText", state="visible")
        check("게시판(로그인) — 작성칸이 보임", page.locator("#evPostText").count() == 1)
        check("게시판(로그인) — 로그인 안내는 사라짐", page.locator("#evBoard .ev-login-btn").count() == 0)

        page.fill("#evPostText", "첫 참여! 이번 주 3끝수로 5게임 담았어요 🍀")
        page.set_input_files("#evPostPhoto", {"name": "luck.png", "mimeType": "image/png", "buffer": PNG_1PX})
        page.wait_for_selector("#evPhotoPreview img", timeout=5000)
        check("사진 — 미리보기가 뜸", page.locator("#evPhotoPreview img").count() == 1)
        preview_src = page.get_attribute("#evPhotoPreview img", "src") or ""
        check("사진 — 브라우저에서 줄인 blob 미리보기", preview_src.startswith("blob:"), preview_src[:20])

        page.click("#evPostSubmit")
        page.wait_for_timeout(900)
        posts_txt = page.inner_text("#evBoard")
        check("올리기 — 목록에 내 글 내용", "이번 주 3끝수로 5게임" in posts_txt, posts_txt[:120])
        check("올리기 — 목록에 닉네임", "청풍" in posts_txt)
        check("올리기 — 사진이 글에 붙음", page.locator(".ev-post-img").count() == 1)
        check("올리기 — 작성칸이 비워짐", page.input_value("#evPostText") == "")
        uploads = page.evaluate("(window.__MOCK__.calls||[]).filter(c=>c.upload).map(c=>c.upload)")
        check("올리기 — Storage 업로드 경로가 내 uid 폴더", any(str(u).startswith("u-1/") for u in uploads), uploads)
        posts = page.evaluate("window.__MOCK__.DB.posts")
        check("올리기 — 표에 user_id·author_name·image_url 저장",
              bool(posts) and posts[-1].get("user_id") == "u-1" and posts[-1].get("author_name") == "청풍"
              and str(posts[-1].get("image_url", "")).startswith("https://public.test/"), posts[-1] if posts else None)

        # ---------------- 6. 삭제 ----------------
        page.click(".ev-post-del")
        page.wait_for_timeout(700)
        check("삭제 — 내 글 지움", "이번 주 3끝수로 5게임" not in page.inner_text("#evBoard"))
        check("삭제 — 서버 표에서도 지움",
              page.evaluate("(window.__MOCK__.DB.posts||[]).filter(p=>String(p.content||'').indexOf('3끝수')>=0).length") == 0)

        # ---------------- 7. 관리자는 남의 글도 삭제 ----------------
        page.evaluate("""() => {
          window.__MOCK__.DB.posts.push({id:'p-other', user_id:'u-2', author_name:'나그네',
            content:'저도 참여합니다', image_url:null, created_at:'2026-12-09T03:00:00.000Z'});
        }""")
        page.evaluate("openGiveaway()")
        page.wait_for_timeout(600)
        check("관리자 — 남의 글에도 「관리자 삭제」 버튼",
              "나그네" in page.inner_text("#evBoard") and "관리자 삭제" in page.inner_text("#evBoard"))
        page.locator(".ev-post-del").first.click()
        page.wait_for_timeout(700)
        check("관리자 — 남의 글 삭제됨", "나그네" not in page.inner_text("#evBoard"))

        # ---------------- 8. SQL 미실행(표 없음) 대비 ----------------
        page.evaluate("window.__MOCK__.noPostsTable = true")
        page.evaluate("openGiveaway()")
        page.wait_for_timeout(600)
        board2 = page.inner_text("#evBoard")
        check("SQL 미실행 — 안내만 보임", "게시판이 아직 준비되지 않았어요" in board2, board2[:80])
        check("SQL 미실행 — 페이지는 그대로(제목·버튼 보임)",
              "오픈 기념 경품 이벤트" in page.inner_text("#giveawayModalBody"))
        page.evaluate("window.__MOCK__.noPostsTable = false")
        page.keyboard.press("Escape")

        # ---------------- 9. 관리자 탭 켜기/끄기·문구 수정 ----------------
        page.evaluate("switchTab('admin'); refreshAdmin();")
        page.wait_for_timeout(900)
        check("관리자 — 🎁 경품 이벤트 배너 카드", page.locator("#admGiveawayCard").count() == 1)
        check("관리자 — 기본값은 ON(보임)", page.is_checked("#evAdminOn"))

        page.uncheck("#evAdminOn")
        page.wait_for_timeout(500)
        check("관리자 — 끄면 홈 이벤트 칸 숨김", not page.locator("#eventBanner").is_visible())
        page.evaluate("switchTab('gen')")
        page.wait_for_timeout(200)
        check("관리자 — 끈 상태는 홈에서도 유지", not page.locator("#eventBanner").is_visible())
        page.evaluate("switchTab('admin')")
        page.wait_for_timeout(300)
        page.check("#evAdminOn")
        page.wait_for_timeout(500)
        page.evaluate("switchTab('gen')")
        page.wait_for_timeout(200)
        check("관리자 — 다시 켜면 홈 이벤트 칸 보임", page.locator("#eventBanner").is_visible())
        page.evaluate("switchTab('admin')")
        page.wait_for_timeout(300)

        page.fill("#evAdminTitle", "12월 경품 이벤트")
        page.fill("#evAdminPeriod", "~12.31까지")
        page.fill("#evAdminBody", "12월 한 달, 참여 사진을 올려 주신 분께 추첨으로 경품을 드려요!")
        page.click("#admGiveawayCard .adm-mini.adm")
        page.wait_for_timeout(500)
        check("관리자 — 제목 수정 반영", page.inner_text("#evTitle").strip() == "12월 경품 이벤트", page.inner_text("#evTitle"))
        check("관리자 — 기간 수정 반영", page.inner_text("#evPeriod").strip() == "~12.31까지", page.inner_text("#evPeriod"))
        check("관리자 — 설명 수정 반영", "12월 한 달" in page.inner_text("#evBody"))
        page.evaluate("openGiveaway()")
        page.wait_for_timeout(400)
        check("관리자 — 상세창에도 수정 문구", "12월 경품 이벤트" in page.inner_text("#giveawayModalBody"))
        page.keyboard.press("Escape")

        page.evaluate("switchTab('admin')")
        page.wait_for_timeout(300)
        page.click("#admGiveawayCard .adm-mini:not(.adm)")
        page.wait_for_timeout(400)
        check("관리자 — 기본 문구로 되돌리기", page.inner_text("#evTitle").strip() == "오픈 기념 경품 이벤트",
              page.inner_text("#evTitle"))

        # ---------------- 10. 좁은 화면 ----------------
        narrow = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR")
        np = narrow.new_page()
        np.on("pageerror", lambda e: errors.append("pageerror(narrow):" + str(e)))
        np.on("console", lambda m: errors.append("console(narrow):" + m.text) if m.type == "error" else None)
        np.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
        np.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
        np.route("**/supabase-js*/**", lambda r: r.abort())
        np.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
        np.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
        np.wait_for_timeout(700)
        overflow = np.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 가로 넘침 0", overflow <= 0, overflow)
        np.click("#eventBanner")
        np.wait_for_timeout(600)
        overflow2 = np.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 상세창 열어도 가로 넘침 0", overflow2 <= 0, overflow2)
        narrow.close()

        check("콘솔 오류 없음", len(errors) == 0, errors[:4])
        browser.close()

    ok = sum(1 for _, v in results if v)
    print(f"\n=== {ok}/{len(results)} 통과 ===")
    return 0 if ok == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
