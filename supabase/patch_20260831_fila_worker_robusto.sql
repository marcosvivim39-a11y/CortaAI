-- CortaAI PATCH 07 - fila/worker robusto
-- Execute no Supabase SQL Editor.

alter table public.jobs
  add column if not exists worker_id text;

alter table public.jobs
  add column if not exists heartbeat_at timestamptz;

create index if not exists jobs_status_created_at_idx
  on public.jobs (status, created_at);

create index if not exists jobs_worker_heartbeat_idx
  on public.jobs (worker_id, heartbeat_at)
  where worker_id is not null;

create or replace function public.cortaai_claim_next_job(p_worker_id text)
returns setof public.jobs
language plpgsql
security definer
set search_path = public
as $$
declare
  v_job public.jobs%rowtype;
begin
  select *
    into v_job
  from public.jobs
  where status = 'queued'
  order by created_at asc
  for update skip locked
  limit 1;

  if not found then
    return;
  end if;

  update public.jobs
  set
    status = 'preparing',
    progress = greatest(coalesce(progress, 0), 1),
    current_step = 'Worker conectado. Preparando processamento.',
    worker_id = p_worker_id,
    heartbeat_at = now(),
    updated_at = now(),
    error_message = null
  where id = v_job.id
  returning * into v_job;

  return next v_job;
end;
$$;

revoke all on function public.cortaai_claim_next_job(text)
  from public, anon, authenticated;
grant execute on function public.cortaai_claim_next_job(text)
  to service_role;

create or replace function public.cortaai_requeue_stale_jobs(
  p_stale_seconds integer default 120
)
returns integer
language plpgsql
security definer
set search_path = public
as $$
declare
  v_count integer := 0;
  v_seconds integer := greatest(coalesce(p_stale_seconds, 120), 60);
begin
  update public.jobs
  set
    status = 'queued',
    progress = 0,
    current_step = 'Worker anterior desconectou. Retornando a fila.',
    worker_id = null,
    heartbeat_at = null,
    error_message = null,
    updated_at = now()
  where status in ('preparing', 'transcribing', 'analyzing', 'rendering')
    and worker_id is not null
    and heartbeat_at is not null
    and heartbeat_at < now() - make_interval(secs => v_seconds);

  get diagnostics v_count = row_count;
  return v_count;
end;
$$;

revoke all on function public.cortaai_requeue_stale_jobs(integer)
  from public, anon, authenticated;
grant execute on function public.cortaai_requeue_stale_jobs(integer)
  to service_role;

select 'PATCH 07 SQL OK' as status;
