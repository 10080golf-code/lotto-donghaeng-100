#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 닉네임 수정 + 관리자 회원 목록 이동 점검
------------------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)를 끼워 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_nickname.py

확인하는 것
  · 상단 닉네임 옆 「✏️ 수정」 · 내 정보(멤버십) 모달의 「✏️ 수정」이 같은 창을 연다
  · 빈 값·20자 초과는 저장되지 않고 안내가 뜬다
  · 저장하면 서버 함수 lotto_set_nickname(new_nickname)을 부르고 상단·모달 닉네임이 바로 바뀐다
  · 새로고침(서버에서 다시 읽기) 뒤에도 새 닉네임이 남는다
  · 함수가 없는 예전 서버(PGRST202)면 내 행만 직접 update(nickname) 로 저장한다 (is_admin 은 그대로)
  · 관리자 화면 「전체 회원」 요약을 누르면 회원 관리 목록으로 이동하고 검색칸에 초점이 간다
"""
import http.server
import pathlib
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8917

CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://mock.supabase.co',
  SUPABASE_ANON_KEY: 'mock-anon-key',
  KAKAO_JS_KEY: '',
  BANK_NAME: '', BANK_ACCOUNT: '', BANK_HOLDER: '', KAKAO_PAY_LINK: ''
};"""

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
        page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
        page.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
        page.route("**/supabase-js*/**", lambda r: r.abort())
        page.add_init_script(path=str(ROOT / "test" / "mock_supabase.js"))
        page.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
        page.wait_for_timeout(800)

        # ---------------- 로그인 (가짜 세션) ----------------
        page.evaluate("window.__MOCK__.login('u-1')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(900)
        chip = page.locator("#acctChip").inner_text()
        check("로그인 — 상단에 닉네임", "청풍" in chip, chip.replace("\n", " "))
        check("로그인 — 닉네임 옆 ✏️ 수정 버튼", page.locator("#acctChip .nick-edit").count() == 1, chip)
        check("로그인 — 관리자 배지", "관리자" in chip, chip)

        # ---------------- 창 열기 ----------------
        page.click("#acctChip .nick-edit")
        page.wait_for_timeout(300)
        check("닉네임 창 — 열림", page.evaluate("getComputedStyle(document.getElementById('nickModal')).display") == "flex")
        check("닉네임 창 — 지금 값 채움", page.input_value("#nickInput") == "청풍", page.input_value("#nickInput"))
        page.click("#nickModal .chip")
        page.wait_for_timeout(200)

        # 내 정보(멤버십) 모달의 「✏️ 수정」
        page.evaluate("openMembership()")
        page.wait_for_timeout(400)
        check("멤버십 — 로그인 줄에 ✏️ 수정", page.locator("#memberModalBody .nick-edit").count() == 1)
        page.click("#memberModalBody .nick-edit")
        page.wait_for_timeout(300)
        check("멤버십 ✏️ — 같은 창 열림",
              page.evaluate("getComputedStyle(document.getElementById('nickModal')).display") == "flex")

        # ---------------- 빈 값 · 20자 초과 ----------------
        page.fill("#nickInput", "   ")
        page.click("#nickSaveBtn")
        page.wait_for_timeout(250)
        check("빈 값 — 저장 안 됨 + 안내", "적어 주세요" in page.locator("#nickHint").inner_text(),
              page.locator("#nickHint").inner_text())
        # maxlength(20) 는 붙여넣기·스크립트로 우회될 수 있으니 저장 단계에서도 한 번 더 막습니다.
        page.evaluate("document.getElementById('nickInput').value = '가'.repeat(21)")
        page.click("#nickSaveBtn")
        page.wait_for_timeout(250)
        check("20자 초과 — 저장 안 됨 + 안내", "20자" in page.locator("#nickHint").inner_text(),
              page.locator("#nickHint").inner_text())

        # ---------------- 저장 (RPC) ----------------
        page.fill("#nickInput", "  별빛청풍  ")
        page.click("#nickSaveBtn")
        page.wait_for_timeout(700)
        calls = page.evaluate("window.__MOCK__.calls")
        nick_calls = [c for c in calls if c.get("rpc") == "lotto_set_nickname"]
        check("저장 — lotto_set_nickname 호출", len(nick_calls) == 1, str(nick_calls[:1])[:200])
        check("저장 — 앞뒤 공백 정리해 전달",
              bool(nick_calls) and nick_calls[-1]["args"].get("new_nickname") == "별빛청풍",
              str(nick_calls[-1]["args"]) if nick_calls else "")
        check("저장 — 창 닫힘", page.evaluate("getComputedStyle(document.getElementById('nickModal')).display") == "none")
        chip = page.locator("#acctChip").inner_text()
        check("저장 — 상단 닉네임 바로 반영", "별빛청풍" in chip, chip.replace("\n", " "))
        saved = page.evaluate("window.__MOCK__.me().nickname")
        check("저장 — 서버(모의 DB) 닉네임", saved == "별빛청풍", saved)
        check("저장 — 관리자 권한 그대로", page.evaluate("window.__MOCK__.me().is_admin") is True)
        check("저장 — 모달 다시 열면 새 이름", (page.evaluate("openMembership()") or True)
              and "별빛청풍" in page.locator("#memberModalBody").inner_text())
        page.evaluate("closeMembership()")

        # ---------------- 새로고침 뒤에도 유지 ----------------
        page.reload(wait_until="load")
        page.wait_for_timeout(1400)
        chip = page.locator("#acctChip").inner_text()
        check("새로고침 — 새 닉네임 유지(서버에서 다시 읽음)", "별빛청풍" in chip, chip.replace("\n", " "))

        # ---------------- 관리자 회원 목록으로 바로 ----------------
        page.evaluate("switchTab('admin')")
        page.wait_for_timeout(1200)
        check("관리자 — 회원 관리 카드", page.locator("#admMemberCard").count() == 1)
        check("관리자 — 전체 회원 요약이 누를 수 있음", page.locator(".adm-box.jump").count() == 1)
        check("관리자 — 「회원 닉네임 목록 보기 ›」 힌트",
              "회원 닉네임 목록 보기" in page.locator(".adm-jump-line").inner_text(),
              page.locator(".adm-jump-line").inner_text().replace("\n", " "))
        check("관리자 — 줄 힌트도 같은 동작", page.locator(".adm-jump-line").count() == 1)
        page.click(".adm-jump-line")
        page.wait_for_timeout(600)
        check("관리자 — 줄 힌트를 눌러도 검색칸 초점",
              page.evaluate("document.activeElement && document.activeElement.id") == "admMemberSearch",
              page.evaluate("document.activeElement && document.activeElement.id"))
        page.click(".adm-box.jump")
        page.wait_for_timeout(800)
        check("관리자 — 검색칸에 초점", page.evaluate("document.activeElement && document.activeElement.id") == "admMemberSearch",
              page.evaluate("document.activeElement && document.activeElement.id"))
        box = page.locator("#admMemberCard").bounding_box()
        check("관리자 — 회원 관리 카드가 화면에 보임", box is not None and box["y"] < 900, box)
        check("관리자 — 회원 닉네임 목록 보임",
              "나그네" in page.locator("#admMemberList").inner_text(),
              page.locator("#admMemberList").inner_text().replace("\n", " ")[:90])
        check("관리자 — 새 닉네임도 목록에 반영",
              "별빛청풍" in page.locator("#admMemberList").inner_text(),
              page.locator("#admMemberList").inner_text().replace("\n", " ")[:90])

        # ---------------- 예전 서버(함수 없음) — 열 권한으로 직접 update ----------------
        page.evaluate("window.__MOCK__.noNickRpc = true")
        page.evaluate("openNickEdit()")
        page.wait_for_timeout(300)
        page.fill("#nickInput", "옛서버닉")
        before = len(page.evaluate("window.__MOCK__.calls"))
        page.click("#nickSaveBtn")
        page.wait_for_timeout(700)
        new_calls = page.evaluate("window.__MOCK__.calls")[before:]
        ups = [c for c in new_calls if c.get("table") == "lotto_profiles" and c.get("mode") == "update"]
        check("예전 서버 — lotto_profiles update 호출", len(ups) == 1, str(ups[:1])[:200])
        check("예전 서버 — nickname 만 바꿈(권한 열 없음)",
              bool(ups) and list(ups[0]["payload"].keys()) == ["nickname"], str(ups[:1])[:200])
        check("예전 서버 — 화면 반영", "옛서버닉" in page.locator("#acctChip").inner_text(),
              page.locator("#acctChip").inner_text().replace("\n", " "))

        check("콘솔 오류 없음", not errors, str(errors[:3]))
        page.screenshot(path=str(ROOT / "shots" / "nickname_edit_420.png"))
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
