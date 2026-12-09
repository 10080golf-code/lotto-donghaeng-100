#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 문자 7게임씩 나눠 보내기 점검
------------------------------------------------
문자 앱이 긴 본문을 자르는 문제(20게임 중 8게임까지만 전달)를 7게임 단위 분할로 해결했는지 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_sms_split.py

확인하는 것
  · 100게임(20장) → 「문자 7게임씩 15번 나눠 보내기」 버튼 · 1차 본문은 1~7번만
  · 나눠 보내기 창: 통마다 7게임(마지막은 나머지) · 번호가 1번부터 이어짐 · 실제 번호 일치
  · 한 통 본문 길이가 220자 이하(문자 앱이 자르지 않는 범위)
  · 20게임(내 저장번호 20개 체크) → 1~7 / 8~14 / 15~20 세 통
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


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    saved20 = {
        "nums": [[i, i + 7, i + 14, i + 21, i + 28, i + 35] for i in range(1, 21)]
    }
    saved_games_js = json.dumps(
        [{"nums": n, "roundTarget": 1254, "at": "2026-12-10"} for n in saved20["nums"]],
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

        # ---------------- 100게임(20장) 기본 화면 ----------------
        label = page.locator("#smsSendLink").inner_text()
        check("100게임 — 버튼이 '7게임씩 15번' 안내", "15번" in label and "100게임" in label, label)
        href = page.get_attribute("#smsSendLink", "href")
        check("100게임 — 안드로이드 sms:01037710880?body=", href.startswith(f"sms:{PHONE}?body="), href[:40])
        first = body_games(sms_body(href))
        check("100게임 — 1차 미리보기 본문은 7게임", len(first) == 7, len(first))
        check("100게임 — 1차는 1번부터", sms_body(href).split("\n")[1].startswith("1: "), sms_body(href)[:60])

        page.click("#smsSendLink")
        page.wait_for_timeout(400)
        check("나눠 보내기 창 — 열림",
              page.evaluate("getComputedStyle(document.getElementById('smsSplitModal')).display") == "flex")
        rows = page.locator("#smsSplitList .sms-chunk-row")
        check("나눠 보내기 창 — 100게임이면 15통", rows.count() == 15, rows.count())
        check("나눠 보내기 창 — 제목에 15번",
              "15번" in page.locator("#smsSplitTitle").inner_text(),
              page.locator("#smsSplitTitle").inner_text())

        games = page.evaluate("CURRENT_GAMES.map(g => g.nums)")
        row_info = page.evaluate(
            """() => [...document.querySelectorAll('#smsSplitList .sms-chunk-row')].map(r => ({
                 no: Number(r.dataset.chunk),
                 label: r.querySelector('a').innerText.replace(/\\n/g, ' '),
                 href: r.querySelector('a').getAttribute('href'),
                 onclick: r.querySelector('a').getAttribute('onclick')
               }))"""
        )
        sizes = [len(body_games(sms_body(r["href"]))) for r in row_info]
        check("나눠 보내기 창 — 통마다 7게임 이하", max(sizes) <= 7, sizes[:5])
        check("나눠 보내기 창 — 앞 14통은 7게임, 마지막은 2게임",
              sizes[:14] == [7] * 14 and sizes[14] == 2, sizes)

        # 본문 번호가 실제 게임과 1:1로 맞는지 (1차·2차·8차·마지막)
        ok_nums = True
        detail = ""
        for r in row_info:
            got = body_games(sms_body(r["href"]))
            start = (r["no"] - 1) * 7
            if got != games[start:start + 7]:
                ok_nums = False
                detail = f"{r['no']}차 불일치"
                break
        check("나눠 보내기 창 — 통별 번호가 화면 번호와 일치", ok_nums, detail)

        # 번호가 1번부터 이어지는지
        idx_ok = True
        for r in row_info:
            lines = [l for l in sms_body(r["href"]).split("\n")[1:] if l.strip()]
            start = (r["no"] - 1) * 7 + 1
            want = [f"{start + i}: " for i in range(len(lines))]
            got = [l[:len(w):] for l, w in zip(lines, want)]
            if got != want:
                idx_ok = False
                break
        check("나눠 보내기 창 — 번호가 1번부터 이어짐", idx_ok, row_info[1]["href"][:60])

        longest = max(len(b) for b in (sms_body(r["href"]) for r in row_info))
        check("나눠 보내기 창 — 한 통 본문 220자 이하", longest <= 220, longest)
        check("나눠 보내기 창 — 라벨 1차 1~7번 7게임",
              "1차" in row_info[0]["label"] and "1~7번" in row_info[0]["label"] and "7게임" in row_info[0]["label"],
              row_info[0]["label"])
        check("나눠 보내기 창 — 라벨 2차 8~14번",
              "8~14번" in row_info[1]["label"], row_info[1]["label"])
        check("나눠 보내기 창 — 라벨 15차 99~100번 2게임",
              "99~100번" in row_info[14]["label"] and "2게임" in row_info[14]["label"],
              row_info[14]["label"])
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

        # ---------------- 20게임(저장번호 20개 체크) ----------------
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(400)
        pick_label = page.locator("#shareSavedPickLink").inner_text()
        check("20게임 — 저장번호 화면 버튼 '3번 나눠'", "3번" in pick_label and "20게임" in pick_label, pick_label)
        page.click("#shareSavedPickLink")
        page.wait_for_timeout(400)
        rows20 = page.evaluate(
            """() => [...document.querySelectorAll('#smsSplitList .sms-chunk-row')].map(r => ({
                 label: r.querySelector('a').innerText.replace(/\\n/g, ' '),
                 body: decodeURIComponent(r.querySelector('a').getAttribute('href').split('body=')[1])
               }))"""
        )
        check("20게임 — 정확히 3통", len(rows20) == 3, len(rows20))
        check("20게임 — 1차 1~7번 7게임", "1~7번" in rows20[0]["label"] and "7게임" in rows20[0]["label"], rows20[0]["label"])
        check("20게임 — 2차 8~14번 7게임", "8~14번" in rows20[1]["label"] and "7게임" in rows20[1]["label"], rows20[1]["label"])
        check("20게임 — 3차 15~20번 6게임", "15~20번" in rows20[2]["label"] and "6게임" in rows20[2]["label"], rows20[2]["label"])
        cnts = [len(body_games(r["body"])) for r in rows20]
        check("20게임 — 본문 게임 수 7/7/6", cnts == [7, 7, 6], cnts)
        nums20 = [body_games(r["body"]) for r in rows20]
        check("20게임 — 본문 번호가 저장번호 순서와 일치",
              nums20[0] == saved20["nums"][:7] and nums20[1] == saved20["nums"][7:14] and nums20[2] == saved20["nums"][14:],
              nums20[2][-1])
        page.evaluate("closeSmsSplit()")

        # ---------------- 5게임(1장)은 한 통으로 ----------------
        page.evaluate("setSheets(1)")
        page.wait_for_timeout(500)
        one_label = page.locator("#smsSendLink").inner_text()
        check("5게임 — 버튼이 나눔 안내 없이 기본", "나눠" not in one_label, one_label)
        one_body = sms_body(page.get_attribute("#smsSendLink", "href"))
        check("5게임 — 본문 5게임 한 통", len(body_games(one_body)) == 5, one_body.count("\n"))

        # ---------------- 3끝수·1끝수는 그대로 한 통 ----------------
        three = sms_body(page.get_attribute("#smsThreeLink", "href"))
        one_end = sms_body(page.get_attribute("#smsOneLink", "href"))
        check("3끝수 문자 — 5게임 한 통", len(body_games(three)) == 5, three.split("\n")[0])
        check("1끝수 문자 — 5게임 한 통", len(body_games(one_end)) == 5, one_end.split("\n")[0])

        # ---------------- 390px 가로 넘침 ----------------
        page.evaluate("setSheets(20)")
        page.wait_for_timeout(500)
        page.evaluate("switchTab('gen')")
        page.wait_for_timeout(300)
        page.click("#smsSendLink")
        page.wait_for_timeout(400)
        over = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 가로 넘침 0", over <= 0, over)
        page.eval_on_selector("#smsSplitModal > div", "el => el.scrollHeight <= el.clientHeight + 1")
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
        check("아이폰 — 버튼이 '15번' 안내", "15번" in ios_label, ios_label)
        ios_href = page2.get_attribute("#smsSendLink", "href")
        check("아이폰 — sms:01037710880&body=", ios_href.startswith(f"sms:{PHONE}&body="), ios_href[:40])
        page2.click("#smsSendLink")
        page2.wait_for_timeout(400)
        ios_row = page2.get_attribute('#smsSplitList [data-chunk="3"] a', "href")
        check("아이폰 — 3차 버튼도 &body=", ios_row.startswith(f"sms:{PHONE}&body="), ios_row[:40])
        ios_body = sms_body(ios_row)
        check("아이폰 — 3차 본문 15~21번 7게임", len(body_games(ios_body)) == 7 and ios_body.split("\n")[1].startswith("15: "),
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
