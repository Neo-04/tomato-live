-- Apply once after 001. All functions use invoker rights.
begin;
alter table public.dispatch_jobs add column lease_token uuid,
 add column round_no bigint not null default 1;
alter table public.offers add column round_no bigint not null default 1;
create index dispatch_history on public.offers(order_id,round_no,rider_id);
create index dispatch_deadlines on public.offers(expires_at) where status='PENDING';

-- run_after doubles as the lease deadline. Claims only lock jobs.
create function public.claim_dispatch(batch_size int, lock_seconds int)
returns table(order_id uuid, token uuid, lat float8, lng float8)
language sql set search_path=public,pg_temp as $$
 with due as (
   select j.order_id from dispatch_jobs j where j.run_after<=statement_timestamp()
   order by j.run_after,j.order_id limit batch_size for update skip locked
 ), claimed as (
   update dispatch_jobs j set lease_token=gen_random_uuid(),
     run_after=clock_timestamp()+make_interval(secs=>lock_seconds), attempts=attempts+1
   from due d where j.order_id=d.order_id returning j.order_id,j.lease_token
 )
 select c.order_id,c.lease_token,a.lat,a.lng from claimed c
 join orders o on o.id=c.order_id join actors a on a.id=o.restaurant_id
$$;

create function public.rider_load(driver uuid, ignored uuid default null)
returns bigint language sql stable set search_path=public,pg_temp as $$
 select (select count(*) from assignments where rider_id=driver and finished_at is null)
      + (select count(*) from offers where rider_id=driver and status='PENDING'
         and expires_at>clock_timestamp() and id is distinct from ignored)
$$;

-- A single RPC consumes the whole distance-ordered candidate list.
create function public.dispatch_order(oid uuid, token uuid, candidates uuid[],
 retry_seconds int, timeout_seconds int)
returns text language plpgsql set search_path=public,pg_temp as $$
declare
 o orders; j dispatch_jobs; driver uuid; lim int; deadline timestamptz;
 next_round boolean := false;
begin
 select * into o from orders where id=oid for update;
 select * into j from dispatch_jobs where order_id=oid for update;
 if not found or token is null or j.lease_token is distinct from token
    or j.run_after<=clock_timestamp() then return 'stale'; end if;
 if o.status<>'READY' or o.paid_at is null or exists(select from assignments where order_id=oid) then
   delete from dispatch_jobs where order_id=oid;
   return 'closed';
 end if;

 update offers set status='EXPIRED' where order_id=oid and status='PENDING'
   and expires_at<=clock_timestamp();
 select expires_at into deadline from offers where order_id=oid and status='PENDING';
 if found then
   update dispatch_jobs set run_after=deadline,lease_token=null where order_id=oid;
   return 'pending';
 end if;

 select a.id,a.capacity into driver,lim
 from unnest(candidates) with ordinality as c(id,pos)
 join actors a on a.id=c.id and a.role='rider'
 where not exists(select from offers f where f.order_id=oid
                   and f.round_no=j.round_no and f.rider_id=a.id)
   and rider_load(a.id)<a.capacity
 order by c.pos limit 1 for update of a;

 if driver is null then
   next_round := exists(select from offers where order_id=oid and round_no=j.round_no);
 -- Fresh statement snapshot after waiting for a competing order's rider lock.
 elsif rider_load(driver)<lim then
   deadline := clock_timestamp()+make_interval(secs=>timeout_seconds);
   insert into offers(order_id,rider_id,round_no,created_at,expires_at)
     values(oid,driver,j.round_no,clock_timestamp(),deadline);
   update dispatch_jobs set lease_token=null,run_after=deadline where order_id=oid;
   return 'offered';
 end if;
 -- If a competing job filled this rider, reselect immediately on the next tick.
 update dispatch_jobs set lease_token=null,round_no=round_no+next_round::int,
   run_after=clock_timestamp()+make_interval(secs=>case when driver is null then retry_seconds else 0 end)
 where order_id=oid;
 return 'retry';
end $$;

create function public.expire_offers(batch_size int)
returns int language plpgsql set search_path=public,pg_temp as $$
declare item record; n int := 0;
begin
 for item in
   select o.id,o.status,o.paid_at,f.id as offer_id from offers f join orders o on o.id=f.order_id
   where f.status='PENDING' and f.expires_at<=statement_timestamp()
   order by f.expires_at limit batch_size for update of o skip locked
 loop
   update offers set status='EXPIRED' where id=item.offer_id and status='PENDING'
     and expires_at<=clock_timestamp();
   if found then
     n := n+1;
     if item.status='READY' and item.paid_at is not null
        and not exists(select from assignments where order_id=item.id) then
       insert into dispatch_jobs(order_id) values(item.id)
       on conflict(order_id) do update set run_after=clock_timestamp(),lease_token=null;
     end if;
   end if;
 end loop;
 return n;
end $$;

create or replace function public.accept_offer(r uuid,f uuid)
returns jsonb language plpgsql set search_path=public,pg_temp as $$
declare a offers; lim int; o orders;
begin
 select * into a from offers where id=f and rider_id=r;
 if not found then raise exception 'Offer not found' using errcode='PT404'; end if;
 select * into o from orders where id=a.order_id for update;
 select capacity into lim from actors where id=r and role='rider' for update;
 select * into a from offers where id=f and rider_id=r and order_id=o.id for update;
 if not found or o.status<>'READY' or o.paid_at is null or lim is null or a.status<>'PENDING'
    or exists(select from assignments where order_id=o.id)
    or rider_load(r,f)>=lim or a.expires_at<=clock_timestamp() then
   raise exception 'Expired offer, unavailable order or rider at capacity' using errcode='PT409';
 end if;
 insert into assignments(order_id,rider_id) values(o.id,r);
 update offers set status='ACCEPTED' where id=f;
 delete from dispatch_jobs where order_id=o.id;
 return jsonb_build_object('order_id',o.id,'rider_id',r);
end $$;

do $$
declare fn text;
begin
 foreach fn in array array['claim_dispatch','rider_load','dispatch_order','expire_offers','accept_offer'] loop
   execute format('revoke execute on function public.%I from public, anon, authenticated',fn);
   execute format('grant execute on function public.%I to service_role',fn);
 end loop;
end $$;
notify pgrst, 'reload schema';
commit;
