-- ============================================================================
--  🎱 로또 동행수 100 · Supabase 서버 스키마 (supabase_lotto.sql)
--  ---------------------------------------------------------------------------
--  Supabase 대시보드 > SQL Editor 에 이 파일 전체를 붙여 넣고 Run 하세요.
--  여러 번 실행해도 안전하도록 만들었습니다 (if not exists / drop policy if exists).
--
--  만드는 것
--    1) 표        : lotto_profiles(회원), lotto_deposit_requests(입금확인),
--                   lotto_saved_sets(저장 번호·회차·찜 동기화)
--    2) 보안(RLS) : 내 기록은 나만, 입금 캡처는 나와 관리자만,
--                   관리자(is_admin)만 회원·입금 전체 열람·승인
--    3) 사진 저장소: lotto-proofs(비공개) — 내 폴더(auth.uid()/*)에만 업로드
--    4) 서버 함수 : register_referral(?ref= 추천인 등록 + 추천인 7일 적립),
--                   approve_deposit_request(30일 무제한 승인),
--                   reject_deposit_request, lotto_admin_stats,
--                   lotto_my_summary, lotto_ensure_profile, grant_membership
--    5) 프로모션  : 🎁 첫 가입 시 1주일(7일) 무료 체험 자동 지급
--                   (추천코드 ?ref= 없이 유튜브·검색으로 가입해도 똑같이 7일)
--                   ~2027-02-28 까지 실제 가입 1명당 추천인 7일 무제한 적립
--                   (5명 이상 소개 시 2027-02-28 23:59:59 까지 100% 무료)
--
--  실행 뒤 할 일
--    · Project Settings > API 에서 URL · anon(또는 publishable) 키를 config.js 에 넣기
--    · Authentication > Providers > Kakao 켜기 (DEPLOY_GUIDE.md 4단계)
--    · Authentication > URL Configuration 에 GitHub Pages 주소 등록
--    · 관리자 계정 지정 (맨 아래 「관리자 지정」 참고)
-- ============================================================================

create extension if not exists pgcrypto;

-- ============================================================================
--  1. 회원 프로필 (auth.users 와 1:1)
-- ============================================================================
create table if not exists public.lotto_profiles (
  id               uuid primary key references auth.users(id) on delete cascade,
  email            text,
  nickname         text not null default '',
  referral_code    text unique,
  referred_by      uuid references public.lotto_profiles(id) on delete set null,
  membership_until timestamptz,
  trial_granted_at timestamptz,
  is_admin         boolean not null default false,
  created_at       timestamptz not null default now()
);

-- 이미 만들어진 표를 다시 실행해도 열이 빠지지 않도록 보강합니다.
alter table public.lotto_profiles add column if not exists email            text;
alter table public.lotto_profiles add column if not exists nickname         text not null default '';
alter table public.lotto_profiles add column if not exists referral_code    text;
alter table public.lotto_profiles add column if not exists referred_by      uuid references public.lotto_profiles(id) on delete set null;
alter table public.lotto_profiles add column if not exists membership_until timestamptz;
-- 🎁 첫 가입 1주일 무료 체험을 지급한 시각 (한 회원당 한 번만 기록)
alter table public.lotto_profiles add column if not exists trial_granted_at timestamptz;
alter table public.lotto_profiles add column if not exists is_admin         boolean not null default false;
alter table public.lotto_profiles add column if not exists created_at       timestamptz not null default now();

create unique index if not exists lotto_profiles_referral_code_key on public.lotto_profiles (referral_code);
create index if not exists lotto_profiles_referred_by_idx on public.lotto_profiles (referred_by);
create index if not exists lotto_profiles_membership_idx on public.lotto_profiles (membership_until);

-- 5자리 추천 코드 만들기 (앞 영문 1자 + 뒤 숫자 4자리, 예: A1234)
create or replace function public.lotto_gen_code()
returns text
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  letters text := 'ABCDEFGHJKLMNPQRSTUVWXYZ';
  digits  text := '0123456789';
  code    text := '';
  i       int;
begin
  loop
    code := substr(letters, 1 + floor(random() * length(letters))::int, 1);
    for i in 1..4 loop
      code := code || substr(digits, 1 + floor(random() * length(digits))::int, 1);
    end loop;
    exit when not exists (select 1 from public.lotto_profiles where referral_code = code);
  end loop;
  return code;
end;
$$;

-- 카카오 로그인으로 새 회원이 생기면 프로필을 자동 생성합니다.
create or replace function public.lotto_handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public, pg_temp
as $$
begin
  /* 🎁 첫 가입 1주일 무료 체험 — 초대 코드(?ref=)로 들어왔든, 유튜브·검색·주소로
     들어왔든 똑같이 7일을 자동으로 줍니다. 추천인 혜택은 이 위에 따로 쌓입니다. */
  insert into public.lotto_profiles (id, email, nickname, referral_code, membership_until, trial_granted_at)
  values (
    new.id,
    new.email,
    coalesce(
      nullif(new.raw_user_meta_data ->> 'nickname', ''),
      nullif(new.raw_user_meta_data ->> 'name', ''),
      nullif(new.raw_user_meta_data ->> 'full_name', ''),
      nullif(split_part(coalesce(new.email, ''), '@', 1), ''),
      '회원'
    ),
    public.lotto_gen_code(),
    now() + interval '7 days',
    now()
  )
  on conflict (id) do nothing;
  return new;
end;
$$;

drop trigger if exists lotto_on_auth_user_created on auth.users;
create trigger lotto_on_auth_user_created
  after insert on auth.users
  for each row execute function public.lotto_handle_new_user();

-- 이 SQL 을 넣기 전에 이미 가입해 있던 회원도 프로필을 채워 둡니다.
--   · 이용권(membership_until)은 건드리지 않습니다. 체험 이력이 없는 기존 회원은
--     다음 로그인 때 lotto_ensure_profile() 이 딱 한 번 7일 체험을 드립니다.
do $$
declare
  r record;
begin
  for r in
    select u.id, u.email
    from auth.users u
    left join public.lotto_profiles p on p.id = u.id
    where p.id is null
  loop
    insert into public.lotto_profiles (id, email, nickname, referral_code)
    values (
      r.id,
      r.email,
      coalesce(nullif(split_part(coalesce(r.email, ''), '@', 1), ''), '회원'),
      public.lotto_gen_code()
    )
    on conflict (id) do nothing;
  end loop;
end;
$$;

-- 관리자 여부 확인 (RLS 정책·서버 함수에서 공통으로 씁니다)
create or replace function public.lotto_is_admin()
returns boolean
language sql
stable
security definer
set search_path = public, pg_temp
as $$
  select coalesce((select is_admin from public.lotto_profiles where id = auth.uid()), false);
$$;

-- 로그인은 했는데 프로필이 없는 경우(트리거 이전 가입 등) 스스로 한 번 만들 수 있게 합니다.
create or replace function public.lotto_ensure_profile()
returns public.lotto_profiles
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_me  public.lotto_profiles;
  v_uid uuid := auth.uid();
begin
  if v_uid is null then
    raise exception 'auth_required';
  end if;
  select * into v_me from public.lotto_profiles where id = v_uid;
  if v_me.id is null then
    /* 트리거 이전 가입 등 — 프로필을 만들며 🎁 1주일 무료 체험도 함께 줍니다. */
    insert into public.lotto_profiles (id, email, nickname, referral_code, membership_until, trial_granted_at)
    values (
      v_uid,
      (select email from auth.users where id = v_uid),
      '회원',
      public.lotto_gen_code(),
      now() + interval '7 days',
      now()
    )
    on conflict (id) do nothing;
    select * into v_me from public.lotto_profiles where id = v_uid;
  elsif v_me.membership_until is null and v_me.trial_granted_at is null then
    /* 🎁 아직 체험을 한 번도 받지 않은 기존 회원 — 이 한 번만 7일
       (조건을 다시 확인하므로 동시에 두 번 들어와도 중복 지급되지 않습니다) */
    update public.lotto_profiles
       set membership_until = now() + interval '7 days',
           trial_granted_at = now()
     where id = v_uid
       and membership_until is null
       and trial_granted_at is null;
    select * into v_me from public.lotto_profiles where id = v_uid;
  end if;
  return v_me;
end;
$$;

-- 닉네임 바꾸기 (본인 것만, 관리자 열은 건드리지 못합니다)
create or replace function public.lotto_set_nickname(new_nickname text)
returns public.lotto_profiles
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_me public.lotto_profiles;
begin
  if auth.uid() is null then
    raise exception 'auth_required';
  end if;
  update public.lotto_profiles
     set nickname = left(coalesce(nullif(trim(new_nickname), ''), '회원'), 24)
   where id = auth.uid()
   returning * into v_me;
  return v_me;
end;
$$;

-- ============================================================================
--  2. 입금확인 신청 (계좌이체·카카오페이 송금 캡처 업로드 → 관리자 승인)
-- ============================================================================
create table if not exists public.lotto_deposit_requests (
  id             uuid primary key default gen_random_uuid(),
  user_id        uuid not null references public.lotto_profiles(id) on delete cascade,
  depositor_name text not null,
  amount         int  not null default 4900,
  proof_path     text,
  status         text not null default 'pending',
  memo           text,
  reviewed_at    timestamptz,
  reviewed_by    uuid,
  created_at     timestamptz not null default now()
);

alter table public.lotto_deposit_requests add column if not exists depositor_name text;
alter table public.lotto_deposit_requests add column if not exists amount         int not null default 4900;
alter table public.lotto_deposit_requests add column if not exists proof_path     text;
alter table public.lotto_deposit_requests add column if not exists status         text not null default 'pending';
alter table public.lotto_deposit_requests add column if not exists memo           text;
alter table public.lotto_deposit_requests add column if not exists reviewed_at    timestamptz;
alter table public.lotto_deposit_requests add column if not exists reviewed_by    uuid;
alter table public.lotto_deposit_requests add column if not exists created_at     timestamptz not null default now();

do $$
begin
  if not exists (select 1 from pg_constraint where conname = 'lotto_deposit_status_chk') then
    alter table public.lotto_deposit_requests
      add constraint lotto_deposit_status_chk check (status in ('pending', 'approved', 'rejected'));
  end if;
  if not exists (select 1 from pg_constraint where conname = 'lotto_deposit_amount_chk') then
    alter table public.lotto_deposit_requests
      add constraint lotto_deposit_amount_chk check (amount > 0 and amount <= 1000000);
  end if;
end;
$$;

create index if not exists lotto_deposit_user_idx   on public.lotto_deposit_requests (user_id, created_at desc);
create index if not exists lotto_deposit_status_idx on public.lotto_deposit_requests (status, created_at asc);

-- ============================================================================
--  3. 저장 번호·회차·찜 동기화 (선택 — 기기와 서버를 맞출 때 씁니다)
-- ============================================================================
create table if not exists public.lotto_saved_sets (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references auth.users(id) on delete cascade,
  kind         text not null default 'set',   -- 'star' | 'set' | 'download'
  client_key   text not null,                  -- 기기 저장소 항목을 구분하는 열쇠
  label        text,
  round_target int,
  games        jsonb not null default '[]'::jsonb,
  snapshot     jsonb not null default '{}'::jsonb,
  created_at   timestamptz not null default now(),
  updated_at   timestamptz not null default now()
);

alter table public.lotto_saved_sets add column if not exists kind         text not null default 'set';
alter table public.lotto_saved_sets add column if not exists client_key   text;
alter table public.lotto_saved_sets add column if not exists label        text;
alter table public.lotto_saved_sets add column if not exists round_target int;
alter table public.lotto_saved_sets add column if not exists games        jsonb not null default '[]'::jsonb;
alter table public.lotto_saved_sets add column if not exists snapshot     jsonb not null default '{}'::jsonb;
alter table public.lotto_saved_sets add column if not exists created_at   timestamptz not null default now();
alter table public.lotto_saved_sets add column if not exists updated_at   timestamptz not null default now();

create unique index if not exists lotto_saved_sets_user_client_key on public.lotto_saved_sets (user_id, client_key);

-- ============================================================================
--  4. 보안(RLS) — 행마다 누가 읽고 쓸 수 있는지
-- ============================================================================
alter table public.lotto_profiles         enable row level security;
alter table public.lotto_deposit_requests enable row level security;
alter table public.lotto_saved_sets       enable row level security;

-- 프로필: 내 것(또는 관리자)만 읽기. 쓰기는 닉네임 열만(아래 열 권한).
drop policy if exists lotto_profiles_read on public.lotto_profiles;
create policy lotto_profiles_read on public.lotto_profiles
  for select to authenticated
  using (id = auth.uid() or public.lotto_is_admin());

drop policy if exists lotto_profiles_update_own on public.lotto_profiles;
create policy lotto_profiles_update_own on public.lotto_profiles
  for update to authenticated
  using (id = auth.uid())
  with check (id = auth.uid());

-- 입금확인: 내 신청은 내가 만들고 보고, 관리는 관리자만.
drop policy if exists lotto_deposit_insert_own on public.lotto_deposit_requests;
create policy lotto_deposit_insert_own on public.lotto_deposit_requests
  for insert to authenticated
  with check (user_id = auth.uid() and status = 'pending');

drop policy if exists lotto_deposit_read on public.lotto_deposit_requests;
create policy lotto_deposit_read on public.lotto_deposit_requests
  for select to authenticated
  using (user_id = auth.uid() or public.lotto_is_admin());

drop policy if exists lotto_deposit_admin_update on public.lotto_deposit_requests;
create policy lotto_deposit_admin_update on public.lotto_deposit_requests
  for update to authenticated
  using (public.lotto_is_admin())
  with check (public.lotto_is_admin());

-- 저장 번호: 내 것만 읽고 쓰기.
drop policy if exists lotto_saved_read on public.lotto_saved_sets;
create policy lotto_saved_read on public.lotto_saved_sets
  for select to authenticated using (user_id = auth.uid() or public.lotto_is_admin());

drop policy if exists lotto_saved_insert on public.lotto_saved_sets;
create policy lotto_saved_insert on public.lotto_saved_sets
  for insert to authenticated with check (user_id = auth.uid());

drop policy if exists lotto_saved_update on public.lotto_saved_sets;
create policy lotto_saved_update on public.lotto_saved_sets
  for update to authenticated
  using (user_id = auth.uid()) with check (user_id = auth.uid());

drop policy if exists lotto_saved_delete on public.lotto_saved_sets;
create policy lotto_saved_delete on public.lotto_saved_sets
  for delete to authenticated using (user_id = auth.uid());

-- ============================================================================
--  5. 표·열 권한 (스스로 관리자·이용권을 바꾸지 못하게 열을 좁힙니다)
-- ============================================================================
revoke all on public.lotto_profiles from anon, authenticated;
grant select on public.lotto_profiles to authenticated;
grant update (nickname) on public.lotto_profiles to authenticated;

revoke all on public.lotto_deposit_requests from anon, authenticated;
grant select on public.lotto_deposit_requests to authenticated;
grant insert (user_id, depositor_name, amount, proof_path, memo) on public.lotto_deposit_requests to authenticated;
grant update (status, memo, reviewed_at, reviewed_by) on public.lotto_deposit_requests to authenticated;

revoke all on public.lotto_saved_sets from anon, authenticated;
grant select, insert, update, delete on public.lotto_saved_sets to authenticated;

grant execute on function public.lotto_gen_code() to authenticated;
grant execute on function public.lotto_is_admin() to authenticated;
grant execute on function public.lotto_ensure_profile() to authenticated;
grant execute on function public.lotto_set_nickname(text) to authenticated;

-- ============================================================================
--  6. 서버 함수 — 친구소개 적립 · 입금 승인 · 관리자 통계
-- ============================================================================

-- 6-1. 친구소개(?ref=코드) 등록
--   · 이미 추천인이 있으면 다시 적립하지 않습니다 (한 사람 한 번).
--   · 자기 코드는 등록되지 않습니다.
--   · 2027-02-28 까지: 추천인 이용권을 (지금 또는 기존 만료일 중 늦은 시각) + 7일.
--     · 추천인이 첫 가입 1주일 체험 중이면 그 체험 위에 7일이 더해집니다 (14일).
--   · 친구 5명 이상 소개되면 추천인 이용권을 2027-02-28 23:59:59 까지로 연장.
create or replace function public.register_referral(ref_code text)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_me        public.lotto_profiles;
  v_ref       public.lotto_profiles;
  v_code      text := upper(trim(coalesce(ref_code, '')));
  v_now       timestamptz := now();
  v_promo_end timestamptz := timestamptz '2027-03-01 00:00:00+09';
  v_extended  boolean := false;
  v_updated   uuid;
begin
  if auth.uid() is null then
    return jsonb_build_object('ok', false, 'reason', 'auth_required');
  end if;

  select * into v_me from public.lotto_profiles where id = auth.uid();
  if v_me.id is null then
    return jsonb_build_object('ok', false, 'reason', 'profile_missing');
  end if;

  if v_code = '' then
    return jsonb_build_object('ok', false, 'reason', 'code_empty');
  end if;

  if v_me.referred_by is not null then
    return jsonb_build_object('ok', false, 'reason', 'already_referred');
  end if;

  if v_me.referral_code is not null and v_code = upper(v_me.referral_code) then
    return jsonb_build_object('ok', false, 'reason', 'self_referral');
  end if;

  select * into v_ref from public.lotto_profiles where referral_code = v_code;
  if v_ref.id is null then
    return jsonb_build_object('ok', false, 'reason', 'not_found');
  end if;

  if v_ref.id = v_me.id then
    return jsonb_build_object('ok', false, 'reason', 'self_referral');
  end if;

  -- 동시에 두 번 들어와도 한 번만 적립되도록, 추천인이 비어 있을 때만 씁니다.
  update public.lotto_profiles
     set referred_by = v_ref.id
   where id = v_me.id
     and referred_by is null
   returning id into v_updated;

  if v_updated is null then
    return jsonb_build_object('ok', false, 'reason', 'already_referred');
  end if;

  if v_now < v_promo_end then
    declare
      v_ref_cnt int;
    begin
      select count(*)::int into v_ref_cnt from public.lotto_profiles where referred_by = v_ref.id;
      if v_ref_cnt >= 5 then
        update public.lotto_profiles
           set membership_until = greatest(coalesce(membership_until, v_now), v_now, timestamptz '2027-02-28 23:59:59+09')
         where id = v_ref.id;
      else
        update public.lotto_profiles
           set membership_until = greatest(coalesce(membership_until, v_now), v_now) + interval '7 days'
         where id = v_ref.id;
      end if;
    end;
    v_extended := true;
  end if;

  return jsonb_build_object(
    'ok', true,
    'extended', v_extended,
    'referrer_nickname', v_ref.nickname,
    'promo_until', '2027-02-28'
  );
end;
$$;

-- 6-2. 입금확인 승인 — 관리자만. 대기(pending) 건만 30일 무제한으로 엽니다.
--   · 이미 승인/반려된 요청을 다시 승인하면 기간이 두 번 늘지 않습니다.
create or replace function public.approve_deposit_request(req_id uuid, days int default 30)
returns public.lotto_deposit_requests
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_req  public.lotto_deposit_requests;
  v_days int := greatest(1, least(coalesce(days, 30), 3660));
begin
  if not public.lotto_is_admin() then
    raise exception 'not_admin';
  end if;

  update public.lotto_deposit_requests
     set status      = 'approved',
         reviewed_at = now(),
         reviewed_by = auth.uid()
   where id = req_id
     and status = 'pending'
   returning * into v_req;

  if v_req.id is null then
    raise exception 'request_not_pending';
  end if;

  update public.lotto_profiles
     set membership_until = greatest(coalesce(membership_until, now()), now()) + make_interval(days => v_days)
   where id = v_req.user_id;

  return v_req;
end;
$$;

-- 6-3. 입금확인 반려 — 관리자만.
create or replace function public.reject_deposit_request(req_id uuid, reason text default null)
returns public.lotto_deposit_requests
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_req public.lotto_deposit_requests;
begin
  if not public.lotto_is_admin() then
    raise exception 'not_admin';
  end if;

  update public.lotto_deposit_requests
     set status      = 'rejected',
         memo        = coalesce(nullif(reason, ''), memo),
         reviewed_at = now(),
         reviewed_by = auth.uid()
   where id = req_id
     and status = 'pending'
   returning * into v_req;

  if v_req.id is null then
    raise exception 'request_not_pending';
  end if;
  return v_req;
end;
$$;

-- 6-4. 관리자 통계 — 신규 가입자 수, 추천인 TOP 랭킹, 대기 입금 건수
create or replace function public.lotto_admin_stats()
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_out jsonb;
begin
  if not public.lotto_is_admin() then
    raise exception 'not_admin';
  end if;

  select jsonb_build_object(
    'total_users',       (select count(*) from public.lotto_profiles),
    'new_7d',            (select count(*) from public.lotto_profiles where created_at >= now() - interval '7 days'),
    'new_30d',           (select count(*) from public.lotto_profiles where created_at >= now() - interval '30 days'),
    'active_members',    (select count(*) from public.lotto_profiles where membership_until is not null and membership_until > now()),
    'total_referrals',   (select count(*) from public.lotto_profiles where referred_by is not null),
    'pending_deposits',  (select count(*) from public.lotto_deposit_requests where status = 'pending'),
    'approved_deposits', (select count(*) from public.lotto_deposit_requests where status = 'approved'),
    'top_referrers', coalesce((
      select jsonb_agg(jsonb_build_object(
               'id', x.id,
               'nickname', x.nickname,
               'referral_code', x.referral_code,
               'count', x.cnt
             ) order by x.cnt desc, x.nickname)
      from (
        select p.id, p.nickname, p.referral_code, count(c.id) as cnt
        from public.lotto_profiles p
        join public.lotto_profiles c on c.referred_by = p.id
        group by p.id, p.nickname, p.referral_code
        order by count(c.id) desc
        limit 10
      ) x
    ), '[]'::jsonb),
    'qualified_count', (
      select count(*) from (
        select referred_by
        from public.lotto_profiles
        where referred_by is not null
        group by referred_by
        having count(*) >= 10
      ) q
    ),
    'generated_at', now()
  ) into v_out;

  return v_out;
end;
$$;

-- 6-5. 내 요약 — 내 프로필 · 내가 소개한 친구 수 · 대기 입금 건수
create or replace function public.lotto_my_summary()
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_me public.lotto_profiles;
begin
  if auth.uid() is null then
    return jsonb_build_object('ok', false, 'reason', 'auth_required');
  end if;

  select * into v_me from public.lotto_profiles where id = auth.uid();
  if v_me.id is null then
    return jsonb_build_object('ok', false, 'reason', 'profile_missing');
  end if;

  return jsonb_build_object(
    'ok', true,
    'profile', jsonb_build_object(
      'id', v_me.id,
      'nickname', v_me.nickname,
      'email', v_me.email,
      'referral_code', v_me.referral_code,
      'referred_by', v_me.referred_by,
      'membership_until', v_me.membership_until,
      'trial_granted_at', v_me.trial_granted_at,
      'is_admin', v_me.is_admin,
      'created_at', v_me.created_at
    ),
    'referral_count', (select count(*) from public.lotto_profiles where referred_by = v_me.id),
    'pending_deposits', (select count(*) from public.lotto_deposit_requests where user_id = v_me.id and status = 'pending'),
    'approved_deposits', (select count(*) from public.lotto_deposit_requests where user_id = v_me.id and status = 'approved')
  );
end;
$$;

-- 6-6. 이용권 직접 부여 — 관리자만 (TOP 10 1년 무제한 · 문의 보상 등)
create or replace function public.grant_membership(target_user uuid, days int)
returns public.lotto_profiles
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_row  public.lotto_profiles;
  v_days int := greatest(1, least(coalesce(days, 30), 3660));
begin
  if not public.lotto_is_admin() then
    raise exception 'not_admin';
  end if;

  update public.lotto_profiles
     set membership_until = greatest(coalesce(membership_until, now()), now()) + make_interval(days => v_days)
   where id = target_user
   returning * into v_row;

  if v_row.id is null then
    raise exception 'user_not_found';
  end if;
  return v_row;
end;
$$;

grant execute on function public.register_referral(text) to authenticated;
grant execute on function public.approve_deposit_request(uuid, int) to authenticated;
grant execute on function public.reject_deposit_request(uuid, text) to authenticated;
grant execute on function public.lotto_admin_stats() to authenticated;
grant execute on function public.lotto_my_summary() to authenticated;
grant execute on function public.grant_membership(uuid, int) to authenticated;

-- 6-7. 관리자 지목·해제 — 관리자만 (한 번 눌러 다른 회원을 관리자로 바꿉니다)
--   · 지목된 관리자도 is_admin = true 이므로 화면에서 ♾️ 평생 무료로 동작합니다.
--   · 내 관리자 권한은 스스로 해제할 수 없습니다 (잠금 방지).
create or replace function public.lotto_admin_set_admin(target_user uuid, make_admin boolean)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_admin boolean := coalesce(make_admin, false);
  v_row   public.lotto_profiles;
begin
  if not public.lotto_is_admin() then
    raise exception 'not_admin';
  end if;

  if target_user = auth.uid() and not v_admin then
    raise exception 'cannot_demote_self';
  end if;

  update public.lotto_profiles
     set is_admin = v_admin
   where id = target_user
   returning * into v_row;

  if v_row.id is null then
    raise exception 'user_not_found';
  end if;

  return jsonb_build_object(
    'ok', true,
    'id', v_row.id,
    'nickname', v_row.nickname,
    'is_admin', v_row.is_admin
  );
end;
$$;

-- 6-8. 이용권 직접 부여 — 관리자만 (관리자 탭의 회원 관리 버튼)
--   days > 0 : 그 일수만큼 연장 (최대 10년 3660일)
--   days = 0 : 평생 무료 (2099-12-31 23:59:59+09 까지)
--   days < 0 : 이용권 해제 (membership_until = null)
create or replace function public.lotto_admin_grant(target_user uuid, days int)
returns jsonb
language plpgsql
security definer
set search_path = public, pg_temp
as $$
declare
  v_days int := coalesce(days, 0);
  v_row  public.lotto_profiles;
begin
  if not public.lotto_is_admin() then
    raise exception 'not_admin';
  end if;

  if v_days < 0 then
    update public.lotto_profiles
       set membership_until = null
     where id = target_user
     returning * into v_row;
  elsif v_days = 0 then
    update public.lotto_profiles
       set membership_until = timestamptz '2099-12-31 23:59:59+09'
     where id = target_user
     returning * into v_row;
  else
    update public.lotto_profiles
       set membership_until = greatest(coalesce(membership_until, now()), now())
                              + make_interval(days => least(v_days, 3660))
     where id = target_user
     returning * into v_row;
  end if;

  if v_row.id is null then
    raise exception 'user_not_found';
  end if;

  return jsonb_build_object(
    'ok', true,
    'id', v_row.id,
    'nickname', v_row.nickname,
    'is_admin', v_row.is_admin,
    'membership_until', v_row.membership_until
  );
end;
$$;

grant execute on function public.lotto_admin_set_admin(uuid, boolean) to authenticated;
grant execute on function public.lotto_admin_grant(uuid, int) to authenticated;

-- ============================================================================
--  7. 사진 저장소 — lotto-proofs (비공개)
--     · 인증한 회원이 자기 폴더(auth.uid()/*)에만 올립니다.
--     · 보기는 올린 본인과 관리자만 (서명 URL).
-- ============================================================================
insert into storage.buckets (id, name, public)
values ('lotto-proofs', 'lotto-proofs', false)
on conflict (id) do update
  set public = false,
      file_size_limit = 10485760,
      allowed_mime_types = array['image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif'];

drop policy if exists "lotto proofs owner read" on storage.objects;
create policy "lotto proofs owner read" on storage.objects
  for select to authenticated
  using (bucket_id = 'lotto-proofs' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "lotto proofs admin read" on storage.objects;
create policy "lotto proofs admin read" on storage.objects
  for select to authenticated
  using (bucket_id = 'lotto-proofs' and public.lotto_is_admin());

drop policy if exists "lotto proofs owner write" on storage.objects;
create policy "lotto proofs owner write" on storage.objects
  for insert to authenticated
  with check (bucket_id = 'lotto-proofs' and (storage.foldername(name))[1] = auth.uid()::text);

drop policy if exists "lotto proofs owner delete" on storage.objects;
create policy "lotto proofs owner delete" on storage.objects
  for delete to authenticated
  using (bucket_id = 'lotto-proofs' and (storage.foldername(name))[1] = auth.uid()::text);

-- ============================================================================
--  8. 관리자 지정 (한 번만 실행)
--     가입한 뒤 아래 주석을 풀고 본인 이메일로 바꿔 Run 하세요.
--     예) update public.lotto_profiles set is_admin = true where email = '6415980@naver.com';
--     · 이렇게 지정한 계정은 화면에서 ♾️ 관리자 · 평생 무료로 동작합니다.
--     · 이후에는 앱의 [관리자] 탭 → 👥 회원 관리에서 버튼으로 다른 회원을
--       관리자로 지정/해제하거나 무료 이용권(♾️ 평생 무료)을 줄 수 있습니다.
--       (그 버튼들은 6-7·6-8 함수가 있어야 동작합니다.)
-- ============================================================================
-- update public.lotto_profiles set is_admin = true where email = '6415980@naver.com';

-- 확인용 (관리자 지정 뒤 실행하면 1명 이상이 나옵니다)
-- select nickname, email, referral_code, is_admin, membership_until from public.lotto_profiles order by created_at;

-- ============================================================================
--  9. (선택) 기존 회원 추천코드를 5자리로 다시 만들기
--     · 5자리 규칙(A1234) 적용 전에 가입한 회원만 해당됩니다. 지금은 1명 정도입니다.
--     · 아래 한 줄을 주석 해제하고 Run 하면 모든 기존 회원 코드가 5자리로 바뀝니다.
--     · 바뀐 뒤에는 그 회원이 예전에 보낸 초대 링크(?ref=옛코드)는 동작하지 않습니다.
-- ============================================================================
-- update public.lotto_profiles set referral_code = public.lotto_gen_code();

-- ============================================================================
--  10. 🎁 경품 이벤트 참여 게시판 (2026-12-10 추가 · 다시 실행해도 안전)
--      · 증분 파일: downloads/로또_경품이벤트_게시판.sql 과 같은 내용입니다.
--      · 이미 표·버킷이 있으면 그대로 두고 정책·권한만 다시 맞춥니다.
-- ============================================================================
create table if not exists public.lotto_event_posts (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references auth.users (id) on delete cascade,
  author_name text not null default '회원',
  content     text not null default '',
  image_url   text,
  created_at  timestamptz not null default now(),
  constraint lotto_event_posts_content_len check (char_length(content) <= 1000)
);

create index if not exists lotto_event_posts_created_at_idx
  on public.lotto_event_posts (created_at desc);

alter table public.lotto_event_posts enable row level security;

drop policy if exists lotto_event_posts_read on public.lotto_event_posts;
create policy lotto_event_posts_read on public.lotto_event_posts
  for select using (true);

drop policy if exists lotto_event_posts_insert on public.lotto_event_posts;
create policy lotto_event_posts_insert on public.lotto_event_posts
  for insert to authenticated with check (user_id = auth.uid());

drop policy if exists lotto_event_posts_delete on public.lotto_event_posts;
create policy lotto_event_posts_delete on public.lotto_event_posts
  for delete to authenticated
  using (user_id = auth.uid() or public.lotto_is_admin());

revoke all on public.lotto_event_posts from anon, authenticated;
grant select on public.lotto_event_posts to anon, authenticated;
grant insert (user_id, author_name, content, image_url) on public.lotto_event_posts to authenticated;
grant delete on public.lotto_event_posts to authenticated;

insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values (
  'lotto-event-photos', 'lotto-event-photos', true, 5242880,
  array['image/jpeg', 'image/png', 'image/webp', 'image/gif']
)
on conflict (id) do update
  set public = true,
      file_size_limit = 5242880,
      allowed_mime_types = array['image/jpeg', 'image/png', 'image/webp', 'image/gif'];

drop policy if exists "lotto event photos read" on storage.objects;
create policy "lotto event photos read" on storage.objects
  for select using (bucket_id = 'lotto-event-photos');

drop policy if exists "lotto event photos insert" on storage.objects;
create policy "lotto event photos insert" on storage.objects
  for insert to authenticated
  with check (
    bucket_id = 'lotto-event-photos'
    and (storage.foldername(name))[1] = auth.uid()::text
  );

drop policy if exists "lotto event photos delete" on storage.objects;
create policy "lotto event photos delete" on storage.objects
  for delete to authenticated
  using (
    bucket_id = 'lotto-event-photos'
    and ((storage.foldername(name))[1] = auth.uid()::text or public.lotto_is_admin())
  );
