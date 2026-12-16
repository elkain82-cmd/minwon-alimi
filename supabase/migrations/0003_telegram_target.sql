-- 텔레그램 발송 대상 추가
-- 텔레그램은 카카오 나에게 보내기처럼 Actions에서 바로 보내고, 중복 방지 기록만 큐 테이블에 남긴다.
-- 공기계 봇(claim_notifications)은 messenger_bot_r 행만 가져가므로 함수는 바꾸지 않는다.

alter table public.notification_queue
    drop constraint if exists notification_queue_target_type_check;

alter table public.notification_queue
    add constraint notification_queue_target_type_check
    check (target_type in ('messenger_bot_r', 'kakao_memo', 'telegram'));
