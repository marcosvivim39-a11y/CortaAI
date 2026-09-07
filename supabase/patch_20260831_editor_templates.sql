-- CortaAI PATCH 09 - Templates reutilizaveis por usuario
-- Execute no Supabase SQL Editor.

create table if not exists public.editor_templates (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null references auth.users(id) on delete cascade,
  name text not null check (char_length(trim(name)) between 1 and 60),
  settings jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists editor_templates_user_updated_idx
  on public.editor_templates (user_id, updated_at desc);

alter table public.editor_templates enable row level security;

drop policy if exists "editor_templates_select_own" on public.editor_templates;
create policy "editor_templates_select_own" on public.editor_templates
for select to authenticated using (auth.uid() = user_id);

drop policy if exists "editor_templates_insert_own" on public.editor_templates;
create policy "editor_templates_insert_own" on public.editor_templates
for insert to authenticated with check (auth.uid() = user_id);

drop policy if exists "editor_templates_update_own" on public.editor_templates;
create policy "editor_templates_update_own" on public.editor_templates
for update to authenticated using (auth.uid() = user_id) with check (auth.uid() = user_id);

drop policy if exists "editor_templates_delete_own" on public.editor_templates;
create policy "editor_templates_delete_own" on public.editor_templates
for delete to authenticated using (auth.uid() = user_id);

create or replace function public.cortaai_set_editor_template_updated_at()
returns trigger
language plpgsql
set search_path = public
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists editor_templates_set_updated_at on public.editor_templates;
create trigger editor_templates_set_updated_at
before update on public.editor_templates
for each row execute function public.cortaai_set_editor_template_updated_at();

select 'PATCH 09 SQL OK' as status;
