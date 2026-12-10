#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
로또 동행수 100 · 보관 세트 방식(균형·이월·다출·3끝수·1끝수) 구분·분리 보기 점검
--------------------------------------------------------------------------------
실제 Supabase 없이 가짜 클라이언트(test/mock_supabase.js)를 끼워 확인합니다.

    LD_LIBRARY_PATH=/workspace/.libs python3 test/test_set_modes.py

확인하는 것
  · 보관 세트 카드 제목 앞에 뽑은 방식이 배지로 붙는다
      ⚖️ 균형 추천 / 🔁 이월+동행 집중 / 🔥 다출현+최강궁합 / 3️⃣ 3끝수 3개 조합 / 1️⃣ 1끝수 3개 조합
  · 방식이 없는 예전 기록은 🗂️ 기존 저장으로 안전하게 표시된다
  · 보관 세트 위에 전체·균형·이월·다출·3끝수·1끝수 칩이 건수와 함께 보이고, 누르면 그 방식만 남는다
  · 방식이 하나도 없는 칩을 누르면 안내 + 「전체 보기」가 나온다
  · 방식별로 걸러 본 상태에서 삭제해도 그 세트만 지워지고 다른 세트는 그대로다
  · 세트·다운로드 기록의 snapshot에 mode·modeLabel이, 서버 label에 방식 이름이 함께 실린다
  · 세트를 저장하면 그때 고른 방식(균형/이월/다출)이 기록된다
  · 🎯 당첨확인 대상 목록에도 방식 이름이 보인다
  · 390px 가로 넘침 0 · 콘솔 오류 0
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

LABELS = {
    "balanced": "⚖️ 균형 추천",
    "carry": "🔁 이월+동행 집중",
    "hotpair": "🔥 다출현+최강궁합",
    "three": "3️⃣ 3끝수 3개 조합",
    "one": "1️⃣ 1끝수 3개 조합",
    "etc": "🗂️ 기존 저장",
}

results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(("[PASS] " if cond else "[FAIL] ") + name + (("  — " + str(detail)) if detail else ""))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(ROOT), **kw)

    def log_message(self, *a):
        pass


def new_page(browser, errors, width=420):
    ctx = browser.new_context(viewport={"width": width, "height": 900}, locale="ko-KR")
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


def local_sets(page):
    return page.evaluate("JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]')")


def local_dls(page):
    return page.evaluate("JSON.parse(localStorage.getItem('lotto_downloaded_sets_v1') || '[]')")


def server_rows(page):
    return page.evaluate("window.__MOCK__.DB.saved || []")


def card_titles(page):
    return page.evaluate(
        "Array.from(document.querySelectorAll('#savedSetsList .saved-item')).map(e => e.innerText.replace(/\\n/g, ' '))")


def chip_texts(page):
    return page.evaluate(
        "Array.from(document.querySelectorAll('#setFilterChips .set-filter-chip')).map(e => e.innerText.replace(/\\n/g, ' ').trim())")


def click_chip(page, key):
    page.evaluate(f"setSavedSetFilter('{key}')")
    page.wait_for_timeout(200)


def main():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = new_page(browser, errors)
        page.evaluate("(() => { const ls = localStorage; " +
                      "".join([f"ls.removeItem('{k}'); " for k in APP_KEYS]) + "})()")
        page.reload(wait_until="load")
        page.wait_for_timeout(1200)

        # ---------------- 0) 로그인 전 — 첫 세트 저장(균형) ----------------
        page.evaluate("setMode('balanced'); saveCurrentSet();")
        page.wait_for_timeout(400)
        sets = local_sets(page)
        check("균형 저장 — mode·modeLabel 기록", bool(sets) and sets[0].get("mode") == "balanced"
              and sets[0].get("modeLabel") == "균형 추천", [(s.get("mode"), s.get("modeLabel")) for s in sets])

        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(500)
        titles = card_titles(page)
        check("카드 제목 — ⚖️ 균형 추천 · 1254회 대비 · 20장 (100게임)",
              bool(titles) and titles[0].startswith("⚖️ 균형 추천") and "회 대비 · 20장 (100게임)" in titles[0], titles)
        check("칩 — 전체·균형·이월·다출·3끝수·1끝수 6개", len(chip_texts(page)) == 6, chip_texts(page))
        check("칩 — 건수 표시(전체 (1) · 균형 (1) · 이월 (0))",
              "전체 (1)" in chip_texts(page)[0] and "균형 (1)" in chip_texts(page)[1]
              and "이월 (0)" in chip_texts(page)[2], chip_texts(page))

        # ---------------- 1) 세트 없는 방식은 안내 + 전체 보기 ----------------
        click_chip(page, "carry")
        box = page.locator("#savedSetsList").inner_text()
        check("칩 이월(0) — 안내 문구", "이월+동행 집중 방식으로 보관한 세트가 아직 없어요" in box, box)
        check("칩 이월(0) — 「전체 보기」 버튼", page.locator("#savedSetsList button", has_text="전체 보기").count() == 1)
        check("칩 이월(0) — 카드 0개", len(card_titles(page)) == 0, card_titles(page))
        click_chip(page, "all")
        check("전체로 돌아오면 카드 1개", len(card_titles(page)) == 1, card_titles(page))

        # ---------------- 2) 방식마다 하나씩 저장 (균형은 두 번) ----------------
        page.evaluate("""
          setMode('carry'); saveCurrentSet();
          setMode('hotpair'); saveCurrentSet();
          saveThreeEndSet(); saveOneEndSet();
          setMode('balanced'); generateAndRender(); saveCurrentSet();
        """)
        page.wait_for_timeout(500)
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(500)
        sets = local_sets(page)
        brief = [(s.get("mode"), s.get("modeKey")) for s in sets]
        check("다섯 방식 저장 — 6개", len(sets) == 6, len(sets))
        check("3끝수 세트 — modeKey three", any(s.get("modeKey") == "three" for s in sets), brief)
        check("1끝수 세트 — modeKey one", any(s.get("modeKey") == "one" for s in sets), brief)

        titles = card_titles(page)
        for key in ("balanced", "carry", "hotpair", "three", "one"):
            check(f"카드 제목 — {LABELS[key]}", any(t.startswith(LABELS[key]) for t in titles), titles)

        chips = chip_texts(page)
        check("칩 건수 — 균형(2)·이월(1)·다출(1)·3끝수(1)·1끝수(1)",
              "균형 (2)" in " ".join(chips) and "이월 (1)" in " ".join(chips)
              and "다출 (1)" in " ".join(chips) and "3끝수 (1)" in " ".join(chips)
              and "1끝수 (1)" in " ".join(chips) and "전체 (6)" in chips[0], chips)
        check("예전 기록 없음 — 기존 칩은 숨김", not any("기존" in c for c in chips), chips)

        # ---------------- 3) 방식별 분리 보기 ----------------
        for key, want, label in (("carry", 1, LABELS["carry"]), ("hotpair", 1, LABELS["hotpair"]),
                                 ("three", 1, LABELS["three"]), ("one", 1, LABELS["one"]),
                                 ("balanced", 2, LABELS["balanced"])):
            click_chip(page, key)
            ts = card_titles(page)
            check(f"칩 {key} — {want}개만 보임", len(ts) == want and all(t.startswith(label) for t in ts), ts)
        click_chip(page, "all")
        check("전체 — 다시 6개", len(card_titles(page)) == 6, len(card_titles(page)))
        check("칩 active 표시", page.evaluate(
            "document.querySelector('#setFilterChips .set-filter-chip[data-mf=\"all\"]').classList.contains('active')"))

        # ---------------- 4) 예전 기록(방식 없음)은 기존 저장 ----------------
        page.evaluate("""
          (() => {
            const sets = JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]');
            sets.push({ id: 999999, roundTarget: 1254, sheets: 1, games: [[1,2,3,4,5,6]],
                        at: '12. 01. 오후 01:00' });
            localStorage.setItem('lotto_saved_sets_v1', JSON.stringify(sets));
          })()
        """)
        page.evaluate("renderSaved()")
        page.wait_for_timeout(300)
        titles = card_titles(page)
        check("예전 기록 — 🗂️ 기존 저장", any(t.startswith(LABELS["etc"]) for t in titles), titles)
        check("예전 기록 — 기존 칩 등장", any("기존 (1)" in c for c in chip_texts(page)), chip_texts(page))
        check("예전 기록 — 전체 7개", "전체 (7)" in chip_texts(page)[0], chip_texts(page))
        click_chip(page, "etc")
        check("기존 칩 — 그 기록만", len(card_titles(page)) == 1 and card_titles(page)[0].startswith(LABELS["etc"]),
              card_titles(page))

        # ---------------- 5) 걸러 본 상태에서 삭제 — 그 세트만 ----------------
        click_chip(page, "carry")
        before = len(local_sets(page))
        carry_idx = page.evaluate(
            "JSON.parse(localStorage.getItem('lotto_saved_sets_v1') || '[]').findIndex(s => s.mode === 'carry')")
        check("분리 보기 — 이월 세트 위치 확인", carry_idx >= 0, carry_idx)
        page.evaluate(f"removeSavedSet({carry_idx})")   # 보이는 카드의 원래 순번
        page.wait_for_timeout(400)
        after = local_sets(page)
        check("분리 보기 삭제 — 그 세트만 지워짐", len(after) == before - 1, (before, len(after)))
        check("분리 보기 삭제 — 이월 세트가 사라짐", not any(s.get("mode") == "carry" for s in after),
              [(s.get("mode"), s.get("modeKey")) for s in after])
        check("분리 보기 삭제 — 다른 방식은 그대로", sum(1 for s in after if s.get("mode") == "balanced") == 2
              and any(s.get("modeKey") == "three" for s in after) and any(s.get("modeKey") == "one" for s in after),
              [(s.get("mode"), s.get("modeKey")) for s in after])
        check("분리 보기 삭제 — 이월 칩 0개로", "이월 (0)" in " ".join(chip_texts(page)), chip_texts(page))
        click_chip(page, "all")

        # ---------------- 6) 서버 동기화 — snapshot·label에 방식 ----------------
        page.evaluate("window.__MOCK__.login('u-1')")
        page.evaluate("refreshAccount()")
        page.wait_for_timeout(2600)
        rows = [r for r in server_rows(page) if r.get("kind") == "set"]
        check("서버 — 세트 행 업로드", len(rows) >= 4, len(rows))
        by_mode = {}
        for r in rows:
            snap = r.get("snapshot") or {}
            by_mode[snap.get("modeKey") or snap.get("mode")] = r
        check("서버 snapshot — mode·modeLabel 함께",
              bool(by_mode.get("balanced")) and by_mode["balanced"]["snapshot"].get("modeLabel") == "균형 추천"
              and by_mode["balanced"]["snapshot"].get("mode") == "balanced", by_mode.get("balanced"))
        check("서버 label — 다출현+최강궁합", bool(by_mode.get("hotpair")) and by_mode["hotpair"].get("label") == "다출현+최강궁합",
              by_mode.get("hotpair", {}).get("label"))
        check("서버 snapshot — 3끝수 modeLabel",
              bool(by_mode.get("three")) and by_mode["three"]["snapshot"].get("modeLabel") == "3끝수 3개 조합"
              and by_mode["three"].get("label") == "3끝수 3개 조합", by_mode.get("three", {}).get("label"))
        check("서버 snapshot — 1끝수 modeKey one",
              bool(by_mode.get("one")) and by_mode["one"]["snapshot"].get("modeKey") == "one", by_mode.get("one", {}).get("label"))

        # ---------------- 7) 다운로드 기록에도 방식 ----------------
        page.evaluate("setMode('hotpair'); generateAndRender(); recordDownloadedSet();")
        page.wait_for_timeout(600)
        dls = local_dls(page)
        check("다운로드 기록 — mode hotpair", bool(dls) and dls[0].get("mode") == "hotpair", dls[:1])
        check("다운로드 기록 — modeLabel 다출현+최강궁합", bool(dls) and dls[0].get("modeLabel") == "다출현+최강궁합", dls[:1])
        dl_rows = [r for r in server_rows(page) if r.get("kind") == "download"]
        check("다운로드 서버 행 — label에 방식", bool(dl_rows) and dl_rows[0].get("label") == "다운로드 · 다출현+최강궁합",
              dl_rows[:1])
        check("다운로드 서버 행 — snapshot.modeLabel", bool(dl_rows) and (dl_rows[0].get("snapshot") or {}).get("modeLabel") == "다출현+최강궁합")

        # ---------------- 8) 당첨확인 목록에도 방식 ----------------
        page.evaluate("populateCheckSelectors()")
        page.wait_for_timeout(300)
        opts = page.evaluate("Array.from(document.querySelectorAll('#checkTargetSel option')).map(o => o.textContent)")
        check("당첨확인 목록 — 방식 이름 포함", any("⚖️ 균형 추천 · 보관 세트" in o for o in opts), opts[:4])

        # ---------------- 9) 새로고침해도 그대로 ----------------
        page.reload(wait_until="load")
        page.wait_for_timeout(2200)
        page.evaluate("switchTab('saved')")
        page.wait_for_timeout(600)
        chips = chip_texts(page)
        check("새로고침 뒤 — 칩 그대로", any("균형 (2)" in c for c in chips), chips)
        check("새로고침 뒤 — 제목 그대로", any(t.startswith(LABELS["three"]) for t in card_titles(page)), card_titles(page))

        # ---------------- 10) 390px 가로 넘침 ----------------
        page.set_viewport_size({"width": 390, "height": 900})
        page.emulate_media(color_scheme="dark")
        page.wait_for_timeout(400)
        page.evaluate("document.getElementById('setFilterChips').scrollIntoView({block: 'start'}); window.scrollBy(0, -70)")
        page.wait_for_timeout(300)
        overflow = page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
        check("390px — 가로 넘침 0", overflow <= 0, overflow)
        chip_overflow = page.evaluate(
            "(() => { const el = document.getElementById('setFilterChips');"
            " return el.scrollWidth - el.clientWidth; })()")
        check("390px — 칩 줄 넘침 0", chip_overflow <= 0, chip_overflow)
        page.screenshot(path=str(ROOT / "shots" / "set_modes_390.png"))

        page.set_viewport_size({"width": 1280, "height": 900})
        page.wait_for_timeout(400)
        page.screenshot(path=str(ROOT / "shots" / "set_modes_desktop.png"))

        check("콘솔 오류 없음", not errors, str(errors[:3]))
        browser.close()

    httpd.shutdown()
    failed = [n for n, ok in results if not ok]
    print("\n=== %d/%d 통과 ===" % (len(results) - len(failed), len(results)))
    if failed:
        print("실패:", ", ".join(failed))
        sys.exit(1)


if __name__ == "__main__":
    main()
