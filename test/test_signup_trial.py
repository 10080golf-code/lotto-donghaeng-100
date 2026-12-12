#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 🎁 첫 가입 1주일 무료 체험 자동 지급 점검
------------------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)로 화면 흐름을 확인하고,
서버 SQL 파일(supabase_lotto.sql · downloads/로또_가입1주체험.sql)에 자동 지급 규칙이
들어 있는지 함께 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_signup_trial.py

확인하는 것
  · 서버(SQL) — 가입 트리거와 lotto_ensure_profile 이 추천인과 무관하게
                 membership_until = now() + 7일, trial_granted_at = now() 를 넣는다
  · 서버(SQL) — 증분 패치 파일이 한 번 실행으로 안전하게 적용된다(트리거·함수 교체 + 확인 쿼리)
  · 화면     — 첫 1주일 체험 중인 회원은 🎁 '첫 가입 1주일 무료 체험 중 · D-n' 으로 보인다
  · 화면     — 멤버십 창에 '자동 적용' 안내가 뜨고, '무료 체험 7일 시작(테스트)' 버튼이
               중복 노출되지 않는다(대신 '이용 중' 잠금 버튼)
  · 화면     — 초대 코드 없이(유튜브·검색) 가입해도 1주일이 시작된다는 안내가 첫 화면과
               멤버십 창에 보인다
  · 화면     — 체험 중에는 startTrial() 이 로컬 시험권을 덮어쓰지 않는다
  · 화면     — 이용권이 없는 기존 회원은 예전처럼 '무료 체험 7일 시작(테스트)' 버튼을 쓴다
  · 관리자   — 회원 목록에서 1주 체험 회원이 '🎁 1주 체험 중' 으로 구분된다
"""
import http.server
import pathlib
import re
import socketserver
import sys
import threading

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKSPACE = ROOT.parent
PORT = 8919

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


# ---------------------------------------------------------------- SQL 정적 점검
def function_body(sql, name):
    """create or replace function ... <name>( ... ) ... $$ 본문 $$ 를 꺼냅니다."""
    m = re.search(r"create or replace function\s+public\.%s\s*\(.*?\$\$(.*?)\$\$" % re.escape(name),
                  sql, re.S | re.I)
    return m.group(1) if m else ""


def check_sql():
    schema = (ROOT / "supabase_lotto.sql").read_text(encoding="utf-8")
    patch_path = WORKSPACE / "downloads" / "로또_가입1주체험.sql"

    check("SQL — 패치 파일 있음 (downloads/로또_가입1주체험.sql)", patch_path.exists(), str(patch_path))
    patch = patch_path.read_text(encoding="utf-8") if patch_path.exists() else ""

    for label, sql in (("본체", schema), ("패치", patch)):
        trig = function_body(sql, "lotto_handle_new_user")
        ens = function_body(sql, "lotto_ensure_profile")
        check(f"SQL({label}) — 가입 트리거가 7일 부여", "interval '7 days'" in trig, trig[:0] or "")
        check(f"SQL({label}) — 가입 트리거가 trial_granted_at 기록",
              "trial_granted_at" in trig)
        check(f"SQL({label}) — 로그인 시 프로필 생성도 7일 부여", "interval '7 days'" in ens)
        check(f"SQL({label}) — trial_granted_at 열 추가", "trial_granted_at" in sql)
        check(f"SQL({label}) — 추천인과 무관(추천 코드 조건 없이 지급)",
              "referral_code" not in trig.split("now() + interval '7 days'")[0].split("values")[0]
              or "where" not in trig.lower())
    check("SQL(패치) — 한 번 실행으로 끝나는 트랜잭션", patch.lstrip().lower().find("begin;") >= 0
          and "commit;" in patch.lower())
    check("SQL(패치) — 다시 실행해도 안전(함수 교체·트리거 재생성)",
          "create or replace function" in patch and "drop trigger if exists" in patch)

    try:
        import pglast
        for label, sql in (("본체", schema), ("패치", patch)):
            try:
                pglast.parse_sql(sql)
                ok, detail = True, ""
            except Exception as e:  # noqa: BLE001
                ok, detail = False, str(e)
            check(f"SQL({label}) — 문법 검증(pglast)", ok, detail)
    except ImportError:
        print("[SKIP] pglast 없음 — 문법 검증 건너뜀")


def main():
    check_sql()

    # 새 SQL 미실행 서버(42703)에서도 관리자 화면이 열리도록 memRes 를 재할당 가능한 let 으로 받는지
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    check("소스 — refreshAdmin() 의 회원 조회 결과를 let 으로 받음(재할당 가능)",
          "let [statsRes, depRes, memRes]" in html and "const [statsRes, depRes, memRes]" not in html)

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

        # ---------------- 로그인 전 — 첫 가입 안내 ----------------
        page.evaluate("window.__MOCK__.logout()")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(600)
        chip = page.locator("#acctChip").inner_text()
        check("방문자 — 상단에 '첫 가입' 안내", "첫 가입" in chip, chip.replace("\n", " "))
        check("방문자 — 상단에 '1주일 무료' 안내", "1주일" in chip and "무료" in chip, chip.replace("\n", " "))

        page.evaluate("openMembership()")
        page.wait_for_timeout(400)
        body = page.locator("#memberModalBody").inner_text()
        check("방문자 멤버십 — '첫 가입 1주일(7일) 무료 체험 자동 지급'", "첫 가입 1주일(7일) 무료 체험 자동 지급" in body,
              body.replace("\n", " ")[:160])
        check("방문자 멤버십 — 초대 코드 없이도 동일", "추천 코드 없이" in body, body.replace("\n", " ")[:200])
        check("방문자 멤버십 — 이용 상태 줄에도 안내", "1주일 무료 체험" in body, body.replace("\n", " ")[:200])
        page.evaluate("closeMembership()")

        # ---------------- 초대 코드 없이 가입한 신규 회원 (u-3) ----------------
        page.evaluate("window.__MOCK__.reset()")
        page.evaluate("window.__MOCK__.login('u-3')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(900)
        chip = page.locator("#acctChip").inner_text()
        check("신규 회원 — 1주일 체험 중으로 표시", "첫 가입 1주일 무료 체험 중" in chip, chip.replace("\n", " "))
        check("신규 회원 — 남은 일수(D-n) 표시", re.search(r"\(D-[67]\)", chip) is not None, chip.replace("\n", " "))
        check("신규 회원 — 만료일 표시", re.search(r"~\d{4}\.\d{2}\.\d{2}", chip) is not None, chip.replace("\n", " "))

        page.evaluate("openMembership()")
        page.wait_for_timeout(400)
        body = page.locator("#memberModalBody").inner_text()
        check("신규 회원 멤버십 — '자동 적용' 안내 카드", "첫 가입 1주일 무료 체험 자동 적용" in body,
              body.replace("\n", " ")[:160])
        check("신규 회원 멤버십 — 친구 초대하면 +7일 안내", "+7일" in body, body.replace("\n", " ")[:160])
        trial_btns = page.locator("#memberModalBody button", has_text="무료 체험 7일 시작").count()
        check("신규 회원 멤버십 — '무료 체험 7일 시작(테스트)' 버튼 숨김", trial_btns == 0, trial_btns)
        check("신규 회원 멤버십 — '무료 체험 이용 중' 잠금 버튼",
              page.locator("#memberModalBody button", has_text="무료 체험 이용 중").count() == 1)
        check("신규 회원 멤버십 — 상태 줄 '체험 중'", "체험 중" in body, body.replace("\n", " ")[:200])
        page.evaluate("closeMembership()")

        # startTrial() 을 직접 불러도 로컬 시험권을 덮어쓰지 않습니다.
        before = page.evaluate("localStorage.getItem('lotto_member_v1')")
        page.evaluate("startTrial()")
        page.wait_for_timeout(250)
        after = page.evaluate("localStorage.getItem('lotto_member_v1')")
        toast = page.locator("#toast").inner_text()
        check("신규 회원 — startTrial() 이 로컬 시험권을 만들지 않음", before == after, f"{before} → {after}")
        check("신규 회원 — startTrial() 안내 문구", "이미 무료 체험 중" in toast, toast)

        # ---------------- 관리자 회원 목록에서 구분 ----------------
        page.evaluate("window.__MOCK__.login('u-1')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(900)
        page.evaluate("switchTab('admin')")
        page.wait_for_timeout(1400)
        lst = page.locator("#admMemberList").inner_text()
        check("관리자 — 1주 체험 회원 구분 표시", "🎁 1주 체험 중" in lst, lst.replace("\n", " ")[:200])
        check("관리자 — 이용권 없는 회원은 그대로", "🎫 이용권 없음" in lst, lst.replace("\n", " ")[:200])

        # ---------------- 새 SQL 미실행 서버(trial_granted_at 열 없음 · 42703) ----------------
        # 이 경우 refreshAdmin() 은 열을 빼고 회원 목록을 다시 읽어야 합니다.
        # (예전 const 재할당 오류 = "로또관리자 안열려" 가 나던 자리)
        page.evaluate("window.__MOCK__.noTrialColumn = true")
        page.evaluate("refreshAdmin()")
        page.wait_for_timeout(1600)
        admin_body = page.locator("#adminBody").inner_text()
        check("관리자(열 없음) — '불러오지 못했어요' 없이 화면이 열림", "불러오지 못했" not in admin_body,
              admin_body.replace("\n", " ")[:200])
        check("관리자(열 없음) — const 재할당 오류 문구 없음",
              "Assignment to constant" not in admin_body, admin_body.replace("\n", " ")[:200])
        has_list = page.locator("#admMemberList").count() > 0
        lst2 = page.locator("#admMemberList").inner_text() if has_list else ""
        check("관리자(열 없음) — 회원 목록이 그대로 보임", has_list and "청풍" in lst2 and "새싹" in lst2,
              lst2.replace("\n", " ")[:200])
        check("관리자(열 없음) — 1주 체험 표시는 열이 있어야 하므로 '이용 중'으로 안전 표시",
              "🎁 1주 체험 중" not in lst2 and "이용" in lst2, lst2.replace("\n", " ")[:200])
        check("관리자(열 없음) — 전체 회원 수 요약 표시", "전체 회원" in admin_body,
              admin_body.replace("\n", " ")[:200])
        page.evaluate("window.__MOCK__.noTrialColumn = false")

        # ---------------- 이용권 없는 기존 회원 (u-2) ----------------
        page.evaluate("window.__MOCK__.login('u-2')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(900)
        chip = page.locator("#acctChip").inner_text()
        check("기존 회원 — 이용권 없음 안내", "아직 이용권이 없어요" in chip, chip.replace("\n", " "))
        page.evaluate("openMembership()")
        page.wait_for_timeout(400)
        check("기존 회원 멤버십 — '무료 체험 7일 시작(테스트)' 버튼 그대로",
              page.locator("#memberModalBody button", has_text="무료 체험 7일 시작").count() == 1)
        check("기존 회원 멤버십 — 자동 적용 카드는 안 뜸",
              "자동 적용" not in page.locator("#memberModalBody").inner_text())
        page.evaluate("closeMembership()")

        check("콘솔 오류 없음", not errors, str(errors[:3]))
        page.evaluate("window.__MOCK__.login('u-3')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(900)
        page.evaluate("openMembership()")
        page.wait_for_timeout(400)
        page.screenshot(path=str(ROOT / "shots" / "signup_trial_420.png"))
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
