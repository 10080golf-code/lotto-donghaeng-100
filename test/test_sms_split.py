#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 문자 7장(35게임)씩 나눠 보내기 점검
------------------------------------------------------
로또 1장 = 5게임입니다. 문자 앱이 8장(40게임)까지는 들어가고 9장부터 잘리므로,
한 통에 7장(35게임)씩 나눠 보내는지 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_sms_split.py

확인하는 것
  · 100게임(20장) → 「문자 7장씩 3번 나눠 보내기 (20장 · 100게임)」 버튼 · 1차 미리보기는 1~7장 35게임
  · 나눠 보내기 창: 1차 1~7장(35) · 2차 8~14장(35) · 3차 15~20장(30) · 번호가 1번부터 이어짐
  · 한 통 본문이 35게임·1,000자 이하(8장에서 잘리던 40게임보다 짧게)
  · 50게임(10장) → 2통 (1~7장 · 8~10장)
  · 내 저장번호 40개 체크 → 2통(35 + 5) · 35개·20개 체크 → 나누지 않고 한 통
  · 5게임(1장)은 나누지 않고 한 번에 · 3끝수·1끝수 문자도 그대로 한 통
  · 보낸 통은 ✓ 보냄으로 남고 창을 다시 열어도 유지
  · 아이폰은 sms:번호&body=, 안드로이드는 sms:번호?body=
  · 콘솔 오류 0 · 390px 가로 넘침 0
"""
import http.server
import json
import pathlib
import socketserver
import sys
import threading
from urllib.parse import unquote

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
PORT = 8919
PHONE = "01037710880"
CHUNK = 35  # 한 통 = 7장 = 35게임

# 서버 키를 비운 정적 모드로 엽니다(외부 CDN 실패로 생기는 콘솔 잡음 방지).
CONFIG_JS = """window.LOTTO_CONFIG = {
  SUPABASE_URL: '', SUPABASE_ANON_KEY: '', KAKAO_JS_KEY: '',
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


def sms_body(href):
    """sms:01012345678?body=... / sms:01012345678&body=... 에서 본문만 꺼냅니다."""
    if "body=" not in href:
        return ""
    return unquote(href.split("body=", 1)[1])


def body_games(body):
    """본문 첫 줄(머리말)을 빼고 '1: 03 11 ...' 형태의 게임 줄만 숫자 목록으로."""
    lines = [l for l in body.split("\n")[1:] if l.strip()]
    out = []
    for l in lines:
        nums = [int(x) for x in l.split(":", 1)[1].split()]
        out.append(nums)
    return out


def gen_games(n):
    """1~45 안에서 서로 다른 6개짜리 게임 n개 (화면·저장용 시험 데이터)."""
    out = []
    for i in range(n):
        nums = sorted({((i * 3 + k * 7) % 45) + 1 for k in range(6)})
        out.append(nums)
    return out


def wait_ready(page):
    page.wait_for_function("typeof CURRENT_GAMES !== 'undefined' && CURRENT_GAMES.length > 0", timeout=15000)
    page.wait_for_timeout(300)


def seed_storage(page, storage):
    page.goto(f"http://127.0.0.1:{PORT}/index.html", wait_until="load")
    page.evaluate(
        """(data) => {
             localStorage.clear();
             for (const [k, v] of Object.entries(data)) localStorage.setItem(k, v);
           }""",
        storage,
    )
    page.reload(wait_until="load")
    wait_ready(page)


def rows_info(page):
    return page.evaluate(
        """() => [...document.querySelectorAll('#smsSplitList .sms-chunk-row')].map(r => ({
             no: Number(r.dataset.chunk),
             label: r.querySelector('a').innerText.replace(/\\n/g, ' '),
             href: r.querySelector('a').getAttribute('href'),
             onclick: r.querySelector('a').getAttribute('onclick')
           }))"""
    )


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    saved40 = gen_games(40)
    saved_games_js = json.dumps(
        [{"nums": n, "roundTarget": 1254, "at": "2026-12-10"} for n in saved40],
        ensure_ascii=False,
    )

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        ctx = browser.new_context(viewport={"width": 390, "height": 900}, locale="ko-KR")
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))
        page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
        page.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
        page.route("**/supabase-js*/**", lambda r: r.abort())
        page.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
        seed_storage(page, {"lotto_sms_phone_v1": PHONE, "lotto_saved_games_v1": saved_games_js})
        NR = page.evaluate("STATS.latest.r + 1")   # 머리말에 쓰는 다음 회차

        # ---------------- 100게임(20장) 기본 화면 ----------------
        label = page.locator("#smsSendLink").inner_text()
        check("100게임 — 버튼이 '7장씩 3번 · 20장 · 100게임' 안내",
              "7장씩" in label and "3번" in label and "20장" in label and "100게임" in label, label)
        href = page.get_attribute("#smsSendLink", "href")
        check("100게임 — 안드로이드 sms:01037710880?body=", href.startswith(f"sms:{PHONE}?body="), href[:40])
        first_body = sms_body(href)
        first = body_games(first_body)
        check("100게임 — 1차 미리보기 본문은 35게임(7장)", len(first) == 35, len(first))
        check(f"100게임 — 1차 머리말이 '[동행수100 {NR}회 1~7장]'",
              first_body.split("\n")[0] == f"[동행수100 {NR}회 1~7장]", first_body.split("\n")[0])
        check("100게임 — 1차는 1번부터", first_body.split("\n")[1].startswith("1: "), first_body.split("\n")[1])

        page.click("#smsSendLink")
        page.wait_for_timeout(400)
        check("나눠 보내기 창 — 열림",
              page.evaluate("getComputedStyle(document.getElementById('smsSplitModal')).display") == "flex")
        rows = page.locator("#smsSplitList .sms-chunk-row")
        check("나눠 보내기 창 — 100게임이면 3통", rows.count() == 3, rows.count())
        title = page.locator("#smsSplitTitle").inner_text()
        check("나눠 보내기 창 — 제목 '📱 20장 · 7장씩 3번 나눠 보내기'",
              "20장" in title and "7장씩" in title and "3번" in title, title)

        games = page.evaluate("CURRENT_GAMES.map(g => g.nums)")
        row_info = rows_info(page)
        sizes = [len(body_games(sms_body(r["href"]))) for r in row_info]
        check("나눠 보내기 창 — 통마다 35게임(7장) 이하", max(sizes) <= CHUNK, sizes)
        check("나눠 보내기 창 — 35 / 35 / 30게임", sizes == [35, 35, 30], sizes)

        # 본문 번호가 실제 게임과 1:1로 맞는지 (모든 통)
        ok_nums, detail = True, ""
        for r in row_info:
            got = body_games(sms_body(r["href"]))
            start = (r["no"] - 1) * CHUNK
            if got != games[start:start + CHUNK]:
                ok_nums, detail = False, f"{r['no']}차 불일치"
                break
        check("나눠 보내기 창 — 통별 번호가 화면 번호와 일치", ok_nums, detail)

        # 번호가 1번부터 이어지는지
        idx_ok = True
        for r in row_info:
            lines = [l for l in sms_body(r["href"]).split("\n")[1:] if l.strip()]
            start = (r["no"] - 1) * CHUNK + 1
            want = [f"{start + i}: " for i in range(len(lines))]
            got = [l[:len(w)] for l, w in zip(lines, want)]
            if got != want:
                idx_ok = False
                break
        check("나눠 보내기 창 — 번호가 1번부터 이어짐", idx_ok, row_info[1]["href"][:60])

        bodies = [sms_body(r["href"]) for r in row_info]
        longest = max(len(b) for b in bodies)
        check("나눠 보내기 창 — 한 통 본문 1,000자 이하(40게임에서 잘리던 분량보다 짧게)",
              longest <= 1000, longest)
        check(f"나눠 보내기 창 — 3차 머리말 '[동행수100 {NR}회 15~20장]'",
              bodies[2].split("\n")[0] == f"[동행수100 {NR}회 15~20장]", bodies[2].split("\n")[0])
        check("나눠 보내기 창 — 라벨 1차 1~7장 35게임",
              "1차" in row_info[0]["label"] and "1~7장" in row_info[0]["label"] and "35게임" in row_info[0]["label"],
              row_info[0]["label"])
        check("나눠 보내기 창 — 라벨 2차 8~14장 35게임",
              "2차" in row_info[1]["label"] and "8~14장" in row_info[1]["label"] and "35게임" in row_info[1]["label"],
              row_info[1]["label"])
        check("나눠 보내기 창 — 라벨 3차 15~20장 30게임",
              "3차" in row_info[2]["label"] and "15~20장" in row_info[2]["label"] and "30게임" in row_info[2]["label"],
              row_info[2]["label"])
        check("나눠 보내기 창 — 버튼마다 보냄 표시 연결",
              all("markSmsChunkSent" in r["onclick"] for r in row_info), row_info[0]["onclick"])

        # ---------------- 보낸 통 ✓ 표시 ----------------
        page.evaluate("markSmsChunkSent(1)")
        page.wait_for_timeout(200)
        state1 = page.locator('#smsSplitList [data-chunk="1"] .chunk-state').inner_text()
        check("보낸 통 — ✓ 보냄 표시", "보냄" in state1, state1)
        rec = page.evaluate("JSON.parse(localStorage.getItem('lotto_sms_sent_chunks_v1'))")
        check("보낸 통 — 이 기기에만 기록(1차)", rec and rec.get("sent") == [1], rec)
        page.click("#smsSplitModal .chip")
        page.wait_for_timeout(300)
        page.click("#smsSendLink")
        page.wait_for_timeout(300)
        state1b = page.locator('#smsSplitList [data-chunk="1"] .chunk-state').inner_text()
        state2b = page.locator('#smsSplitList [data-chunk="2"] .chunk-state').inner_text()
        check("보낸 통 — 창을 다시 열어도 ✓ 유지", "보냄" in state1b and "보냄" not in state2b, f"{state1b} / {state2b}")
        page.evaluate("closeSmsSplit()")

        # ---------------- 50게임(10장) → 2통 ----------------
        page.evaluate("setSheets(10)")
        page.wait_for_timeout(500)
        label50 = page.locator("#smsSendLink").inner_text()
        check("50게임 — 버튼이 '7장씩 2번 · 10장 · 50게임'",
              "7장씩" in label50 and "2번" in label50 and "10장" in label50 and "50게임" in label50, label50)
        page.click("#smsSendLink")
        page.wait_for_timeout(400)
        info50 = rows_info(page)
        check("50게임 — 2통", len(info50) == 2, len(info50))
        sizes50 = [len(body_games(sms_body(r["href"]))) for r in info50]
        check("50게임 — 35 / 15게임", sizes50 == [35, 15], sizes50)
        check("50게임 — 2차 라벨 8~10장 15게임",
              "8~10장" in info50[1]["label"] and "15게임" in info50[1]["label"], info50[1]["label"])
        page.evaluate("closeSmsSplit()")

        # ---------------- 내 저장번호 40개 체크 → 2통 ----------------
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(400)
        pick_label = page.locator("#shareSavedPickLink").inner_text()
        check("저장번호 40개 — 버튼 '2번 나눠'", "2번" in pick_label and "40게임" in pick_label, pick_label)
        page.click("#shareSavedPickLink")
        page.wait_for_timeout(400)
        rows40 = rows_info(page)
        check("저장번호 40개 — 정확히 2통", len(rows40) == 2, len(rows40))
        cnts40 = [len(body_games(sms_body(r["href"]))) for r in rows40]
        check("저장번호 40개 — 본문 게임 수 35 / 5", cnts40 == [35, 5], cnts40)
        nums40 = [body_games(sms_body(r["href"])) for r in rows40]
        check("저장번호 40개 — 본문 번호가 저장번호 순서와 일치",
              nums40[0] == saved40[:35] and nums40[1] == saved40[35:], nums40[1][-1])
        check("저장번호 40개 — 2차 라벨 8장 5게임",
              "8장" in rows40[1]["label"] and "5게임" in rows40[1]["label"], rows40[1]["label"])
        page.evaluate("closeSmsSplit()")

        # 35개만 체크 → 나누지 않고 한 통 (경계값)
        page.evaluate(
            """() => {
                 document.querySelectorAll('.saved-pick-chk').forEach((el, i) => { el.checked = i < 35; });
                 updateSavedPickBtn();
               }"""
        )
        page.wait_for_timeout(200)
        label35 = page.locator("#shareSavedPickLink").inner_text()
        body35 = sms_body(page.get_attribute("#shareSavedPickLink", "href"))
        check("저장번호 35개 — 나눔 안내 없이 한 통", "나눠" not in label35 and "35게임" in label35, label35)
        check("저장번호 35개 — 본문 35게임 한 통", len(body_games(body35)) == 35, len(body_games(body35)))
        check("저장번호 35개 — 머리말 '[동행수100 선택 1~7장]'",
              body35.split("\n")[0] == "[동행수100 선택 1~7장]", body35.split("\n")[0])

        # 20개만 체크 → 한 통
        page.evaluate(
            """() => {
                 document.querySelectorAll('.saved-pick-chk').forEach((el, i) => { el.checked = i < 20; });
                 updateSavedPickBtn();
               }"""
        )
        page.wait_for_timeout(200)
        label20 = page.locator("#shareSavedPickLink").inner_text()
        body20 = sms_body(page.get_attribute("#shareSavedPickLink", "href"))
        check("저장번호 20개 — 나눔 안내 없이 한 통", "나눠" not in label20 and "20게임" in label20, label20)
        check("저장번호 20개 — 본문 20게임 한 통", len(body_games(body20)) == 20, len(body_games(body20)))
        check("저장번호 20개 — 머리말 '[동행수100 선택 1~4장]'",
              body20.split("\n")[0] == "[동행수100 선택 1~4장]", body20.split("\n")[0])
        check("저장번호 20개 — 나눠 보내기 창이 열리지 않음",
              page.evaluate("getComputedStyle(document.getElementById('smsSplitModal')).display") == "none")

        # 끝수 5게임짜리 세트(1장)는 한 통
        page.evaluate(
            """() => {
                 document.querySelectorAll('.saved-pick-chk').forEach((el, i) => { el.checked = i < 5; });
                 updateSavedPickBtn();
               }"""
        )
        page.wait_for_timeout(200)
        label5 = page.locator("#shareSavedPickLink").inner_text()
        body5 = sms_body(page.get_attribute("#shareSavedPickLink", "href"))
        check("저장번호 5개(1장) — 나눔 없이 한 통", "나눠" not in label5 and len(body_games(body5)) == 5, label5)

        # ---------------- 5게임(1장)은 한 통으로 ----------------
        page.evaluate("switchTab('gen')")
        page.evaluate("setSheets(1)")
        page.wait_for_timeout(500)
        one_label = page.locator("#smsSendLink").inner_text()
        check("5게임 — 버튼이 나눔 안내 없이 기본", "나눠" not in one_label, one_label)
        one_body = sms_body(page.get_attribute("#smsSendLink", "href"))
        check("5게임 — 본문 5게임 한 통", len(body_games(one_body)) == 5, one_body.count("\n"))
        check(f"5게임 — 머리말 '[동행수100 {NR}회 1장]'",
              one_body.split("\n")[0] == f"[동행수100 {NR}회 1장]", one_body.split("\n")[0])

        # ---------------- 3끝수·1끝수는 그대로 한 통 ----------------
        three = sms_body(page.get_attribute("#smsThreeLink", "href"))
        one_end = sms_body(page.get_attribute("#smsOneLink", "href"))
        check("3끝수 문자 — 5게임 한 통", len(body_games(three)) == 5, three.split("\n")[0])
        check("1끝수 문자 — 5게임 한 통", len(body_games(one_end)) == 5, one_end.split("\n")[0])

        # ---------------- 390px 가로 넘침 ----------------
        page.evaluate("setSheets(20)")
        page.wait_for_timeout(500)
        page.click("#smsSendLink")
        page.wait_for_timeout(400)
        over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 가로 넘침 0", over <= 0, over)
        list_scroll = page.evaluate(
            "() => { const el = document.getElementById('smsSplitList'); return el.scrollHeight > 0; }")
        check("나눠 보내기 창 — 목록 스크롤 가능", list_scroll, list_scroll)
        page.screenshot(path=str(ROOT / "shots" / "sms_split_390.png"))

        check("콘솔 오류 없음", not errors, str(errors[:3]))
        ctx.close()

        # ---------------- 아이폰(UA) — &body= ----------------
        ios_errors = []
        ctx2 = browser.new_context(
            viewport={"width": 390, "height": 844},
            locale="ko-KR",
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1",
        )
        page2 = ctx2.new_page()
        page2.on("pageerror", lambda e: ios_errors.append("pageerror:" + str(e)))
        page2.route("**//cdn.jsdelivr.net/**", lambda r: r.abort())
        page2.route("**/supabase-js*/**", lambda r: r.abort())
        page2.route("**/config.js", lambda r: r.fulfill(status=200, content_type="application/javascript", body=CONFIG_JS))
        seed_storage(page2, {"lotto_sms_phone_v1": PHONE})
        ios_label = page2.locator("#smsSendLink").inner_text()
        check("아이폰 — 버튼이 '7장씩 3번' 안내", "7장씩" in ios_label and "3번" in ios_label, ios_label)
        ios_href = page2.get_attribute("#smsSendLink", "href")
        check("아이폰 — sms:01037710880&body=", ios_href.startswith(f"sms:{PHONE}&body="), ios_href[:40])
        page2.click("#smsSendLink")
        page2.wait_for_timeout(400)
        ios_row = page2.get_attribute('#smsSplitList [data-chunk="2"] a', "href")
        check("아이폰 — 2차 버튼도 &body=", ios_row.startswith(f"sms:{PHONE}&body="), ios_row[:40])
        ios_body = sms_body(ios_row)
        check("아이폰 — 2차 본문 36~70번 35게임",
              len(body_games(ios_body)) == 35 and ios_body.split("\n")[1].startswith("36: ")
              and ios_body.split("\n")[0] == f"[동행수100 {NR}회 8~14장]",
              ios_body[:60])
        check("아이폰 — 콘솔 오류 없음", not ios_errors, str(ios_errors[:3]))
        page2.screenshot(path=str(ROOT / "shots" / "sms_split_ios_390.png"))
        ctx2.close()
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
