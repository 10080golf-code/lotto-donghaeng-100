/* 테스트용 가짜 Supabase 클라이언트 — 실제 서버 없이 '서버 로그인' 화면 흐름을 확인합니다.
   (배포 파일이 아니라 시험용입니다. test/test_nickname.py 가 주입합니다.)

   · 회원(lotto_profiles) · 입금확인 · 저장번호 표를 흉내 냅니다.
   · rpc: lotto_ensure_profile · lotto_my_summary · lotto_set_nickname · lotto_admin_stats
   · __MOCK__.login(...) 로 로그인 상태를 만들고, 닉네임·세션은 localStorage 에 남겨
     새로고침해도 서버에서 다시 읽은 것처럼 이어집니다. */
(function () {
  'use strict';
  var KEY = '__MOCK_LOTTO__';

  function seed() {
    /* 🎁 첫 가입 1주일 무료 체험 — 서버가 가입 즉시 넣는 값(membership_until = +7일,
       trial_granted_at = 가입시각)을 그대로 흉내 냅니다. */
    var nowMs = Date.now();
    var trialStart = new Date(nowMs - 60 * 1000).toISOString();           /* 방금 가입 */
    var trialEnd = new Date(nowMs - 60 * 1000 + 7 * 86400000).toISOString();
    return {
      user: { id: 'u-1', email: 'a@test.kr', user_metadata: { nickname: '청풍' } },
      members: [
        { id: 'u-1', nickname: '청풍', email: 'a@test.kr', referral_code: 'A1234', is_admin: true,
          membership_until: null, trial_granted_at: null, created_at: '2026-11-05T01:00:00.000Z' },
        { id: 'u-2', nickname: '나그네', email: 'b@test.kr', referral_code: 'B2345', is_admin: false,
          membership_until: null, trial_granted_at: null, created_at: '2026-12-01T02:00:00.000Z' },
        /* u-3 · 초대 코드 없이(유튜브·검색) 가입해 첫 1주일 체험을 받은 신규 회원 */
        { id: 'u-3', nickname: '새싹', email: 'c@test.kr', referral_code: 'C3456', is_admin: false,
          membership_until: trialEnd, trial_granted_at: trialStart, created_at: trialStart }
      ],
      deposits: [],
      posts: [],
      saved: [],
      globalWins: []        /* 🌐 전 회원 누적 당첨(lotto_global_wins) 흉내 */
    };
  }
  var DB = seed();
  try {
    var saved = localStorage.getItem(KEY);
    if (saved) DB = JSON.parse(saved);
  } catch (e) {}
  function save() {
    try { localStorage.setItem(KEY, JSON.stringify(DB)); } catch (e) {}
  }

  var state = {
    DB: DB, calls: [], user: DB.user, noNickRpc: false, noPostsTable: false,
    /* 새 SQL(downloads/로또_가입1주체험.sql)을 아직 실행하지 않은 서버 —
       lotto_profiles 에 trial_granted_at 열이 없어(42703) 그 열을 고르면 오류가 납니다. */
    noTrialColumn: false,
    /* 🌐 전 회원 누적 당첨 SQL(downloads/로또_전회원_누적당첨.sql)을 아직 실행하지 않은 서버 */
    noGlobalRpc: false,
    /* 서버 합산을 일부러 실패시키기(오프라인 흉내) */
    globalNetFail: false,
    save: save,
    login: function (id) {
      var m = DB.members.filter(function (x) { return x.id === (id || 'u-1'); })[0];
      state.user = { id: m.id, email: m.email, user_metadata: { nickname: m.nickname } };
      DB.user = state.user; save();
      return state.user;
    },
    logout: function () { state.user = null; DB.user = null; save(); },
    me: function () {
      var uid = state.user && state.user.id;
      return DB.members.filter(function (x) { return x.id === uid; })[0] || null;
    },
    reset: function () { DB = seed(); state.DB = DB; state.user = null; save(); }
  };

  function sameRow(row, filters) {
    return filters.every(function (f) {
      var col = f[0], val = f[1];
      if (String(col).indexOf('gte:') === 0) {
        var c2 = String(col).slice(4);
        return String(row[c2] == null ? '' : row[c2]) >= String(val);
      }
      if (Array.isArray(val)) return val.indexOf(row[col]) >= 0;
      return row[col] === val;
    });
  }

  function table(name) {
    if (name === 'lotto_profiles') return DB.members;
    if (name === 'lotto_deposit_requests') return DB.deposits;
    if (name === 'lotto_event_posts') return DB.posts;
    if (name === 'lotto_saved_sets') return DB.saved || (DB.saved = []);
    return [];
  }

  function query(name) {
    var q = { table: name, filters: [], mode: 'select', payload: null, opts: null, lim: null, cols: null, orderBy: null };
    var api = {
      select: function (cols, opts) { q.cols = cols; q.opts = opts || null; return api; },
      eq: function (c, v) { q.filters.push([c, v]); return api; },
      in: function (c, v) { q.filters.push([c, v]); return api; },
      gte: function (c, v) { q.filters.push(['gte:' + c, v]); return api; },
      order: function (c, o) { q.orderBy = [c, o && o.ascending === false]; return api; },
      limit: function (n) { q.lim = n; return api; },
      maybeSingle: function () { q.single = 'maybe'; return api; },
      single: function () { q.single = 'one'; return api; },
      insert: function (rows) { q.mode = 'insert'; q.payload = rows; return api; },
      upsert: function (rows, opts) { q.mode = 'upsert'; q.payload = rows; q.upsertOpts = opts || null; return api; },
      update: function (obj) { q.mode = 'update'; q.payload = obj; return api; },
      delete: function () { q.mode = 'delete'; return api; },
      then: function (ok, bad) {
        var copy = { table: name, mode: q.mode, filters: q.filters, payload: q.payload };
        state.calls.push(copy);
        var out;
        try { out = run(q); } catch (e) { return Promise.reject(e).then(ok, bad); }
        return Promise.resolve(out).then(ok, bad);
      }
    };
    return api;
  }

  function run(q) {
    /* trial_granted_at 열이 아직 없는 서버(새 SQL 미실행)를 흉내 냅니다 — __MOCK__.noTrialColumn = true
       실제 PostgREST 응답과 같은 code 42703 · message 를 돌려줍니다. */
    if (q.table === 'lotto_profiles' && state.noTrialColumn && q.mode === 'select'
        && !(q.opts && q.opts.head) && String(q.cols || '').indexOf('trial_granted_at') >= 0) {
      return { data: null, count: null, error: {
        code: '42703',
        message: 'column lotto_profiles.trial_granted_at does not exist',
        details: null, hint: null
      } };
    }
    /* 경품 게시판 표가 아직 없는 서버(SQL 미실행)를 흉내 냅니다 — __MOCK__.noPostsTable = true */
    if (q.table === 'lotto_event_posts' && state.noPostsTable) {
      return { data: null, count: null, error: {
        code: 'PGRST205',
        message: "Could not find the table 'public.lotto_event_posts' in the schema cache"
      } };
    }
    var list = table(q.table).filter(function (r) { return sameRow(r, q.filters); });
    /* 열이 없는 서버에서는 PostgREST 처럼 그 열이 빠진 채로 돌아옵니다. */
    if (q.table === 'lotto_profiles' && state.noTrialColumn) {
      list = list.map(function (r) { var o = Object.assign({}, r); delete o.trial_granted_at; return o; });
    }
    if (q.opts && q.opts.head) return { data: null, count: list.length, error: null };
    if (q.mode === 'update') {
      var changed = 0;
      table(q.table).forEach(function (r) {
        if (!sameRow(r, q.filters)) return;
        Object.keys(q.payload).forEach(function (k) { r[k] = q.payload[k]; });
        changed++;
      });
      save();
      return { data: null, count: changed, error: null };
    }
    if (q.mode === 'insert') {
      var rows = Array.isArray(q.payload) ? q.payload : [q.payload];
      var made = rows.map(function (row) {
        return Object.assign({
          id: 'mock-' + (table(q.table).length + 1) + '-' + Date.now() + '-' + Math.random().toString(36).slice(2, 6),
          created_at: new Date().toISOString()
        }, row || {});
      });
      made.forEach(function (r) { table(q.table).push(r); });
      save();
      return { data: made.length === 1 ? made[0] : made, error: null };
    }
    if (q.mode === 'upsert') {
      var incoming = Array.isArray(q.payload) ? q.payload : [q.payload];
      var saved = [];
      incoming.forEach(function (row) {
        var arr = table(q.table);
        var hit = null;
        for (var i = 0; i < arr.length; i++) {
          if (String(arr[i].user_id) === String(row.user_id) && String(arr[i].client_key) === String(row.client_key)) { hit = arr[i]; break; }
        }
        if (hit) {
          Object.keys(row).forEach(function (k) { hit[k] = row[k]; });
          hit.updated_at = new Date().toISOString();
          saved.push(hit);
        } else {
          var fresh = Object.assign({
            id: 'mock-' + (arr.length + 1) + '-' + Date.now() + '-' + Math.random().toString(36).slice(2, 6),
            created_at: new Date().toISOString(),
            updated_at: new Date().toISOString()
          }, row || {});
          arr.push(fresh);
          saved.push(fresh);
        }
      });
      save();
      return { data: saved, error: null };
    }
    if (q.mode === 'delete') {
      var target = table(q.table);
      for (var d = target.length - 1; d >= 0; d--) {
        if (sameRow(target[d], q.filters)) target.splice(d, 1);
      }
      save();
      return { data: null, error: null };
    }
    if (q.orderBy) {
      var c = q.orderBy[0], desc = q.orderBy[1];
      list = list.slice().sort(function (a, b) {
        return (String(a[c]) > String(b[c]) ? 1 : String(a[c]) < String(b[c]) ? -1 : 0) * (desc ? -1 : 1);
      });
    }
    if (q.lim) list = list.slice(0, q.lim);
    if (q.single) return { data: list[0] || null, error: null };
    return { data: list, error: null };
  }

  function rpc(name, args) {
    state.calls.push({ rpc: name, args: args });
    var me = state.me();
    switch (name) {
      case 'lotto_ensure_profile':
        return Promise.resolve({ data: me, error: null });
      case 'lotto_my_summary':
        return Promise.resolve({ data: { ok: true, profile: me, referral_count: 0 }, error: null });
      case 'lotto_set_nickname': {
        if (state.noNickRpc) {
          /* 예전 서버 — 함수가 아직 없는 경우(PGRST202)를 흉내 냅니다. */
          return Promise.resolve({ data: null, error: {
            code: 'PGRST202',
            message: 'Could not find the function public.lotto_set_nickname(new_nickname) in the schema cache'
          } });
        }
        if (!state.user) return Promise.resolve({ data: null, error: { code: 'P0001', message: 'auth_required' } });
        var row = state.me();
        if (!row) return Promise.resolve({ data: null, error: { code: 'P0001', message: 'profile_not_found' } });
        row.nickname = String(args && args.new_nickname || '').trim().slice(0, 24);
        save();
        return Promise.resolve({ data: row, error: null });
      }
      case 'lotto_admin_stats':
        return Promise.resolve({ data: {
          total_users: DB.members.length, new_7d: 1, new_30d: 2, active_members: 0,
          total_referrals: 0, qualified_count: 0, top_referrers: []
        }, error: null });
      case 'register_referral':
        return Promise.resolve({ data: { ok: false, reason: 'not_found' }, error: null });
      /* 🌐 전 회원 누적 당첨 — 실제 SQL(record_lotto_wins · get_lotto_global_wins)과 같은 규칙 */
      case 'record_lotto_wins':
      case 'get_lotto_global_wins':
        if (state.noGlobalRpc) {
          return Promise.resolve({ data: null, error: {
            code: 'PGRST202',
            message: 'Could not find the function public.' + name + ' in the schema cache'
          } });
        }
        if (state.globalNetFail) return Promise.reject(new Error('Failed to fetch'));
        if (name === 'record_lotto_wins') return Promise.resolve({ data: recordWins(args), error: null });
        return Promise.resolve(getWins(args));
      default:
        return Promise.resolve({ data: null, error: { code: 'PGRST202', message: 'not_implemented:' + name } });
    }
  }

  function globalRows() {
    if (!Array.isArray(DB.globalWins)) DB.globalWins = [];
    return DB.globalWins;
  }

  function recordWins(args) {
    var items = args && Array.isArray(args.p_items) ? args.p_items : [];
    var client = args && args.p_client_id ? String(args.p_client_id).trim().slice(0, 64) : '';
    var uid = state.user ? state.user.id : null;
    if (!uid && !client) return { ok: false, reason: 'actor_required' };
    if (items.length > 300) return { ok: false, reason: 'too_many_items' };
    var actor = uid ? ('u:' + uid) : ('c:' + client);
    var rows = globalRows();
    var inserted = 0, skipped = 0, invalid = 0;
    items.forEach(function (it) {
      var draw = Number(it && it.draw_no), rank = Number(it && it.rank);
      var key = String((it && it.win_key) || '').trim();
      var okKey = /^[0-9]{1,4}\|([0-9]{1,2},){5}[0-9]{1,2}$/.test(key);
      if (!(draw >= 1 && draw <= 2000) || !(rank >= 1 && rank <= 5) || !okKey
          || Number(key.split('|')[0]) !== draw) { invalid++; return; }
      var nums = key.split('|')[1].split(',').map(Number);
      for (var n = 0; n < nums.length; n++) {
        if (!(nums[n] >= 1 && nums[n] <= 45)) { invalid++; return; }
      }
      /* 로그인 회원이면 이 기기에서 익명으로 올린 같은 당첨은 회원 기록으로 옮김 */
      if (uid && client) {
        for (var d = rows.length - 1; d >= 0; d--) {
          if (rows[d].actor_key === 'c:' + client && Number(rows[d].draw_no) === draw && rows[d].win_key === key) {
            rows.splice(d, 1);
          }
        }
      }
      var hit = null;
      for (var i = 0; i < rows.length; i++) {
        if (Number(rows[i].draw_no) === draw && rows[i].win_key === key && rows[i].actor_key === actor) { hit = rows[i]; break; }
      }
      if (hit) {
        if (Number(hit.rank) > rank) hit.rank = rank;
        skipped++;
      } else {
        rows.push({
          id: 'gw-' + (rows.length + 1), draw_no: draw, rank: rank, win_key: key,
          user_id: uid, client_id: client || null, actor_key: actor,
          created_at: new Date().toISOString()
        });
        inserted++;
      }
    });
    save();
    return { ok: true, inserted: inserted, skipped: skipped, invalid: invalid };
  }

  function getWins(args) {
    var draw = args && args.p_draw_no != null ? Number(args.p_draw_no) : null;
    var rows = globalRows().filter(function (r) { return draw == null || Number(r.draw_no) === draw; });
    var counts = { 1: 0, 2: 0, 3: 0, 4: 0, 5: 0 };
    var byRound = {};
    rows.forEach(function (r) {
      var rk = Number(r.rank);
      if (rk >= 1 && rk <= 5) counts[rk]++;
      byRound[r.draw_no] = (byRound[r.draw_no] || 0) + 1;
    });
    var rounds = Object.keys(byRound).map(function (k) { return { draw_no: Number(k), wins: byRound[k] }; })
      .sort(function (a, b) { return b.draw_no - a.draw_no; }).slice(0, 60);
    return { data: {
      ok: true, draw_no: draw,
      rank1: counts[1], rank2: counts[2], rank3: counts[3], rank4: counts[4], rank5: counts[5],
      total: counts[1] + counts[2] + counts[3] + counts[4] + counts[5],
      rounds: rounds
    }, error: null };
  }

  function bucket() {
    return {
      upload: function (p) { state.calls.push({ upload: p }); return Promise.resolve({ data: { path: p }, error: null }); },
      createSignedUrl: function (p) { return Promise.resolve({ data: { signedUrl: 'https://signed.test/' + p }, error: null }); },
      createSignedUrls: function (ps) {
        return Promise.resolve({ data: (ps || []).map(function (p) { return { path: p, signedUrl: 'https://signed.test/' + p }; }), error: null });
      },
      getPublicUrl: function (p) { return { data: { publicUrl: 'https://public.test/' + p } }; },
      list: function () { return Promise.resolve({ data: [], error: null }); },
      remove: function () { return Promise.resolve({ data: [], error: null }); }
    };
  }

  window.__MOCK__ = state;
  window.supabase = {
    createClient: function () {
      return {
        auth: {
          getSession: function () { return Promise.resolve({ data: { session: state.user ? { user: state.user } : null } }); },
          getUser: function () { return Promise.resolve({ data: { user: state.user }, error: null }); },
          onAuthStateChange: function () { return { data: { subscription: {} } }; },
          signInWithOAuth: function () { state.login(); return Promise.resolve({ data: {}, error: null }); },
          signOut: function () { state.logout(); return Promise.resolve({ error: null }); }
        },
        from: query,
        rpc: rpc,
        storage: { from: bucket }
      };
    }
  };
})();
