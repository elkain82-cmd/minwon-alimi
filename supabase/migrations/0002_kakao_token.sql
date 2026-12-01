-- 카카오 "나에게 보내기" 토큰 저장소
-- 리프레시 토큰은 갱신될 때마다 바뀌므로 GitHub Secret에 고정해 둘 수 없어 DB에 둔다.
-- 행은 하나만 존재한다 (id = 1). Actions(service_role)만 접근하고 공기계(anon)는 접근할 수 없다.

create table if not exists public.kakao_token (
    id                  smallint    primary key default 1 check (id = 1),
    access_token        text        not null,
    access_expires_at   timestamptz not null,
    refresh_token       text        not null,
    refresh_expires_at  timestamptz,
    updated_at          timestamptz not null default now()
);

alter table public.kakao_token enable row level security;
revoke all on public.kakao_token from anon, authenticated;
