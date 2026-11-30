-- 민원알리미 초기 스키마
-- Supabase 대시보드 > SQL Editor에 전체를 붙여넣고 Run 한다. 여러 번 실행해도 안전하다.
--
-- 권한 원칙
--   * GitHub Actions(secret key, service_role)는 RLS를 우회해 모든 테이블에 접근한다.
--   * 공기계(publishable key, anon)는 테이블에 직접 접근할 수 없고 아래 RPC 3개만 호출할 수 있다.
--     키가 유출되어도 큐 내용을 통째로 읽거나 지우지 못하게 하기 위함이다.

-- ---------------------------------------------------------------------------
-- 테이블
-- ---------------------------------------------------------------------------
create table if not exists public.notification_queue (
    id           bigint generated always as identity primary key,
    dedup_key    text        not null unique,
    target_id    text        not null,
    target_type  text        not null check (target_type in ('messenger_bot_r', 'kakao_memo')),
    room         text,
    message      text        not null,
    status       text        not null default 'PENDING'
                             check (status in ('PENDING', 'PROCESSING', 'SENT', 'FAILED')),
    retry_count  int         not null default 0,
    locked_at    timestamptz,
    sent_at      timestamptz,
    last_error   text,
    created_at   timestamptz not null default now()
);

create index if not exists notification_queue_active_idx
    on public.notification_queue (status, created_at)
    where status in ('PENDING', 'PROCESSING');

create table if not exists public.collector_state (
    source      text        primary key,
    seen_ids    text[]      not null default '{}',
    updated_at  timestamptz not null default now()
);

create table if not exists public.bot_heartbeat (
    device_id     text        primary key,
    last_seen_at  timestamptz not null default now(),
    app_info      text
);

create table if not exists public.error_alert_log (
    alert_key        text        primary key,
    last_alerted_at  timestamptz not null default now(),
    occurrences      int         not null default 1,
    resolved_at      timestamptz
);

-- ---------------------------------------------------------------------------
-- RLS: 정책을 하나도 만들지 않아 anon/authenticated의 직접 접근을 모두 막는다
-- ---------------------------------------------------------------------------
alter table public.notification_queue enable row level security;
alter table public.collector_state    enable row level security;
alter table public.bot_heartbeat      enable row level security;
alter table public.error_alert_log    enable row level security;

revoke all on public.notification_queue from anon, authenticated;
revoke all on public.collector_state    from anon, authenticated;
revoke all on public.bot_heartbeat      from anon, authenticated;
revoke all on public.error_alert_log    from anon, authenticated;

-- ---------------------------------------------------------------------------
-- 공기계용 RPC
-- ---------------------------------------------------------------------------

-- 발송할 메시지를 선점한다. FOR UPDATE SKIP LOCKED로 동시에 호출돼도 같은 행을 두 번 주지 않는다.
-- 봇이 발송 도중 죽어 PROCESSING에 오래 머문 행은 재시도 대상으로 되돌리되,
-- 이미 발송됐을 수 있으므로 retry_count를 올리고 한도를 넘으면 FAILED로 둔다.
create or replace function public.claim_notifications(
    p_limit          int default 5,
    p_stale_minutes  int default 10,
    p_max_retries    int default 3
)
returns table (id bigint, room text, message text)
language plpgsql
security definer
set search_path = public
as $$
#variable_conflict use_column
begin
    update notification_queue q
       set status      = case when q.retry_count + 1 >= p_max_retries then 'FAILED' else 'PENDING' end,
           retry_count = q.retry_count + 1,
           locked_at   = null,
           last_error  = 'stale PROCESSING lock recovered'
     where q.status = 'PROCESSING'
       and q.locked_at < now() - make_interval(mins => p_stale_minutes);

    return query
    update notification_queue q
       set status = 'PROCESSING', locked_at = now()
     where q.id in (
           select c.id
             from notification_queue c
            where c.status = 'PENDING'
              and c.target_type = 'messenger_bot_r'
            order by c.created_at
            limit least(greatest(p_limit, 1), 20)
            for update skip locked
     )
    returning q.id, q.room, q.message;
end;
$$;

-- 발송 결과를 기록한다. PROCESSING 상태인 행만 바꿔서 늦게 도착한 중복 보고를 무시한다.
create or replace function public.complete_notification(
    p_id           bigint,
    p_success      boolean,
    p_error        text default null,
    p_max_retries  int  default 3
)
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
    if p_success then
        update notification_queue
           set status = 'SENT', sent_at = now(), locked_at = null, last_error = null
         where id = p_id and status = 'PROCESSING';
    else
        update notification_queue
           set status      = case when retry_count + 1 >= p_max_retries then 'FAILED' else 'PENDING' end,
               retry_count = retry_count + 1,
               locked_at   = null,
               last_error  = left(p_error, 500)
         where id = p_id and status = 'PROCESSING';
    end if;
end;
$$;

-- 공기계 생존 신호. 수집기가 이 값이 오래되면 관리자에게 알린다.
create or replace function public.record_heartbeat(
    p_device_id  text,
    p_app_info   text default null
)
returns void
language sql
security definer
set search_path = public
as $$
    insert into bot_heartbeat (device_id, last_seen_at, app_info)
    values (left(p_device_id, 50), now(), left(p_app_info, 200))
    on conflict (device_id)
    do update set last_seen_at = excluded.last_seen_at, app_info = excluded.app_info;
$$;

-- 함수 실행 권한은 PUBLIC과 Supabase 기본 권한(authenticated 등)으로 열려 있으므로
-- 먼저 모두 회수한 뒤 필요한 역할에만 준다
revoke execute on function public.claim_notifications(int, int, int)
    from public, anon, authenticated;
revoke execute on function public.complete_notification(bigint, boolean, text, int)
    from public, anon, authenticated;
revoke execute on function public.record_heartbeat(text, text)
    from public, anon, authenticated;

grant execute on function public.claim_notifications(int, int, int)            to anon, service_role;
grant execute on function public.complete_notification(bigint, boolean, text, int) to anon, service_role;
grant execute on function public.record_heartbeat(text, text)                   to anon, service_role;
