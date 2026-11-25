-- Solwise waitlist (2026-10-20). Paste once into Supabase: SQL Editor -> New query -> Run. Safe to run again.
-- Anyone may ADD themselves (the app uses only the public key); nobody can READ, change or delete rows through the API.
-- Read the list in the dashboard: Table Editor -> waitlist (the dashboard is not limited by these rules).
create table if not exists public.waitlist (
  email     text primary key
            check (char_length(email) between 3 and 254 and email = lower(email) and position('@' in email) > 1),
  source    text not null default 'landing' check (source in ('landing', 'signup', 'local copy')),
  user_id   uuid references auth.users (id) on delete set null,  -- the account, when they signed up first
  joined_at timestamptz not null default now()
);

alter table public.waitlist enable row level security;

revoke all on public.waitlist from anon, authenticated;
grant insert (email, source, user_id) on public.waitlist to anon, authenticated;

drop policy if exists "Anyone can join the waitlist" on public.waitlist;
create policy "Anyone can join the waitlist" on public.waitlist
  for insert to anon, authenticated with check (true);
