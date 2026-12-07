/* ============================================================
   로또 동행수 100 · 서버 설정 (config.js)
   ------------------------------------------------------------
   아래 두 값을 채우면 카카오 로그인 · 친구소개 적립 · 입금확인 ·
   관리자 승인이 실제 서버(Supabase)에 저장됩니다.
   비워 두면 지금처럼 이 브라우저에만 저장되는 정적 모드로 동작합니다.

   1) SUPABASE_URL      Supabase 프로젝트 주소
   2) SUPABASE_ANON_KEY Supabase > Project Settings > API 의 anon(또는 publishable) 키
                        ※ 공개되어도 되는 키입니다. 실제 보안은 supabase_lotto.sql 의 RLS 가 합니다.
                        ※ service_role(비밀 키)는 절대 넣지 마세요.

   3) KAKAO_JS_KEY      카카오 Developers > 내 애플리케이션 > JavaScript 키
   4) BANK_* (선택)     입금확인 창에 표시할 입금 계좌 안내. 비워 두면 문의 이메일 안내가 나옵니다.
   ============================================================ */
window.LOTTO_CONFIG = {
  SUPABASE_URL: 'https://tgibbgbympdmvyvjamci.supabase.co',
  SUPABASE_ANON_KEY: 'sb_publishable_7DL0SfekR8A0jjgbKwn3YQ_H-rIL_oA',
  KAKAO_JS_KEY: '236438121e50c3f9082e552d9c86851a',

  /* ↓ 입금 안내(선택). 값을 채우면 「🔐 입금확인」 창에 그대로 표시됩니다. */
  BANK_NAME: '',
  BANK_ACCOUNT: '',
  BANK_HOLDER: '',
  KAKAO_PAY_LINK: ''
};
