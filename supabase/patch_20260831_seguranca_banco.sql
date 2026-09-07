-- CortaAI - Patch 01: seguranca, consistencia do banco e creditos por job
-- Execute UMA VEZ no SQL Editor do Supabase.
-- O script e idempotente: pode ser executado novamente se necessario.

begin;

-- ---------------------------------------------------------------------------
-- 1) Perfis: usuario autenticado pode editar somente campos publicos do perfil.
-- role, plan, credits_balance e is_active ficam fora do alcance do cliente.
-- ---------------------------------------------------------------------------
revoke update on table public.profiles from anon;
revoke update on table public.profiles from authenticated;
grant select on table public.profiles to authenticated;
grant update (full_name, avatar_url) on table public.profiles to authenticated;

-- Mantem a RLS de linha: cada usuario ve/edita apenas o proprio perfil.
drop policy if exists "profiles_select_own" on public.profiles;
create policy "profiles_select_own" on public.profiles
for select to authenticated
using (auth.uid() = id);

drop policy if exists "profiles_update_own" on public.profiles;
create policy "profiles_update_own" on public.profiles
for update to authenticated
using (auth.uid() = id)
with check (auth.uid() = id);

-- ---------------------------------------------------------------------------
-- 2) Privilegios minimos para as tabelas manipuladas pelo front-end.
-- O worker usa SERVICE ROLE e continua podendo atualizar o processamento.
-- ---------------------------------------------------------------------------
revoke all on table public.projects from anon;
revoke all on table public.videos from anon;
revoke all on table public.jobs from anon;
revoke all on table public.clips from anon;
revoke all on table public.credit_transactions from anon;

revoke insert, update, delete on table public.videos from authenticated;
revoke insert, update, delete on table public.jobs from authenticated;
revoke insert, update, delete on table public.clips from authenticated;
revoke insert, update, delete on table public.credit_transactions from authenticated;

grant select, insert, update, delete on table public.projects to authenticated;
grant select, insert on table public.videos to authenticated;
grant select, insert on table public.jobs to authenticated;
grant select on table public.clips to authenticated;
grant select on table public.credit_transactions to authenticated;

-- ---------------------------------------------------------------------------
-- 3) RLS consistente entre projeto -> video -> job.
-- Impede relacionar registros do usuario a IDs pertencentes a outra conta.
-- ---------------------------------------------------------------------------
drop policy if exists "projects_own" on public.projects;
create policy "projects_own" on public.projects
for all to authenticated
using (auth.uid() = user_id)
with check (auth.uid() = user_id);

drop policy if exists "videos_own" on public.videos;
drop policy if exists "videos_select_own" on public.videos;
drop policy if exists "videos_insert_own" on public.videos;

create policy "videos_select_own" on public.videos
for select to authenticated
using (auth.uid() = user_id);

create policy "videos_insert_own" on public.videos
for insert to authenticated
with check (
  auth.uid() = user_id
  and exists (
    select 1
    from public.projects p
    where p.id = project_id
      and p.user_id = auth.uid()
  )
);

drop policy if exists "jobs_own" on public.jobs;
drop policy if exists "jobs_select_own" on public.jobs;
drop policy if exists "jobs_insert_own" on public.jobs;

create policy "jobs_select_own" on public.jobs
for select to authenticated
using (auth.uid() = user_id);

create policy "jobs_insert_own" on public.jobs
for insert to authenticated
with check (
  auth.uid() = user_id
  and exists (
    select 1
    from public.projects p
    where p.id = project_id
      and p.user_id = auth.uid()
  )
  and exists (
    select 1
    from public.videos v
    where v.id = video_id
      and v.project_id = project_id
      and v.user_id = auth.uid()
  )
);

-- O cliente so precisa ler clips. Criacao/alteracao de clip e responsabilidade do worker.
drop policy if exists "clips_own" on public.clips;
drop policy if exists "clips_select_own" on public.clips;
create policy "clips_select_own" on public.clips
for select to authenticated
using (auth.uid() = user_id);

-- Transacoes de credito sao somente leitura para o cliente.
drop policy if exists "credit_transactions_select_own" on public.credit_transactions;
create policy "credit_transactions_select_own" on public.credit_transactions
for select to authenticated
using (auth.uid() = user_id);

-- ---------------------------------------------------------------------------
-- 4) Colunas que o Engine atual ja grava em public.clips.
-- ---------------------------------------------------------------------------
alter table public.clips add column if not exists score_base numeric;
alter table public.clips add column if not exists trend_boost numeric;
alter table public.clips add column if not exists hashtags text[];
alter table public.clips add column if not exists trend_status text;
alter table public.clips add column if not exists trend_matches text[];
alter table public.clips add column if not exists trend_checked_at timestamptz;

-- ---------------------------------------------------------------------------
-- 5) Debito idempotente por job. O mesmo job nunca cobra duas vezes.
-- ---------------------------------------------------------------------------
alter table public.credit_transactions
  add column if not exists job_id uuid references public.jobs(id) on delete set null;

create unique index if not exists credit_transactions_one_job_spend
on public.credit_transactions(job_id)
where job_id is not null and transaction_type = 'job_spend';

create or replace function public.spend_credits_for_job(
  p_user_id uuid,
  p_job_id uuid,
  p_amount integer,
  p_description text default 'Uso do CortaAI'
)
returns jsonb
language plpgsql
security definer
set search_path = public
as $$
declare
  p public.profiles%rowtype;
  job_owner uuid;
  previous_amount integer;
begin
  if p_amount < 0 then
    raise exception 'Quantidade invalida';
  end if;

  select j.user_id into job_owner
  from public.jobs j
  where j.id = p_job_id;

  if job_owner is null then
    raise exception 'Job nao encontrado';
  end if;

  if job_owner <> p_user_id then
    raise exception 'Job nao pertence ao usuario informado';
  end if;

  -- Serializa cobrancas do mesmo usuario e protege o saldo contra corrida.
  select * into p
  from public.profiles
  where id = p_user_id
  for update;

  if p.id is null then
    raise exception 'Perfil nao encontrado';
  end if;

  if not p.is_active then
    raise exception 'Conta desativada';
  end if;

  select abs(ct.amount) into previous_amount
  from public.credit_transactions ct
  where ct.job_id = p_job_id
    and ct.transaction_type = 'job_spend'
  limit 1;

  if previous_amount is not null then
    return jsonb_build_object(
      'success', true,
      'charged', previous_amount,
      'balance', p.credits_balance,
      'unlimited', (p.role = 'owner' or p.plan = 'unlimited'),
      'already_charged', true
    );
  end if;

  if p.role = 'owner' or p.plan = 'unlimited' then
    insert into public.credit_transactions(
      user_id, job_id, amount, transaction_type, description
    ) values (
      p_user_id, p_job_id, 0, 'job_spend', p_description
    );

    return jsonb_build_object(
      'success', true,
      'charged', 0,
      'balance', p.credits_balance,
      'unlimited', true,
      'already_charged', false
    );
  end if;

  if p.credits_balance < p_amount then
    raise exception 'Creditos insuficientes';
  end if;

  update public.profiles
  set credits_balance = credits_balance - p_amount
  where id = p_user_id;

  insert into public.credit_transactions(
    user_id, job_id, amount, transaction_type, description
  ) values (
    p_user_id, p_job_id, -p_amount, 'job_spend', p_description
  );

  return jsonb_build_object(
    'success', true,
    'charged', p_amount,
    'balance', p.credits_balance - p_amount,
    'unlimited', false,
    'already_charged', false
  );
end;
$$;

revoke all on function public.spend_credits_for_job(uuid,uuid,integer,text) from public;
revoke all on function public.spend_credits_for_job(uuid,uuid,integer,text) from anon;
revoke all on function public.spend_credits_for_job(uuid,uuid,integer,text) from authenticated;
grant execute on function public.spend_credits_for_job(uuid,uuid,integer,text) to service_role;

commit;
