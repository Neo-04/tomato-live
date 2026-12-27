-- Run once in a fresh Supabase project, as the SQL editor owner.
begin;
create table public.actors (
 id uuid primary key default gen_random_uuid(),
 role text not null check(role in ('customer','restaurant','rider','admin')),
 email text unique, password_hash text,
 is_eval boolean not null default false,
 lat double precision check(lat between -90 and 90),
 lng double precision check(lng between -180 and 180),
 capacity int check(capacity > 0),
 created_at timestamptz not null default now(),
 check ((role='rider') = (capacity is not null)),
 check ((lat is null) = (lng is null)),
 check (role <> 'restaurant' or lat is not null),
 check ((is_eval and email is null and password_hash is null) or
        (not is_eval and email is not null and password_hash is not null))
);
create table public.orders (
 id uuid primary key default gen_random_uuid(),
 customer_id uuid not null references public.actors,
 restaurant_id uuid not null references public.actors,
 total numeric(12,2) not null check(total>0),
 delivery_lat double precision not null check(delivery_lat between -90 and 90),
 delivery_lng double precision not null check(delivery_lng between -180 and 180),
 status text not null default 'PLACED' check(status in
 ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')),
 paid_at timestamptz,
 idempotency_key text not null check(length(idempotency_key) between 1 and 128),
 created_at timestamptz not null default now(),
 unique(customer_id,idempotency_key),
 check(status in ('PLACED','CANCELLED') or paid_at is not null)
);
create index restaurant_orders on public.orders(restaurant_id,status);
create table public.payments (
 event_id text primary key, order_id uuid unique not null references public.orders,
 amount numeric(12,2) not null check(amount>0),
 processed_at timestamptz not null default now()
);
create table public.offers (
 id uuid primary key default gen_random_uuid(),
 order_id uuid not null references public.orders,
 rider_id uuid not null references public.actors,
 status text not null default 'PENDING' check(status in ('PENDING','ACCEPTED','EXPIRED','CANCELLED')),
 created_at timestamptz not null default now(),
 expires_at timestamptz not null default now()+interval '30 seconds'
);
create unique index open_offer on public.offers(order_id) where status='PENDING';
create index rider_inbox on public.offers(rider_id,status,expires_at);
create table public.assignments (
 order_id uuid primary key references public.orders,
 rider_id uuid not null references public.actors,
 assigned_at timestamptz not null default now(), finished_at timestamptz
);
create index current_load on public.assignments(rider_id) where finished_at is null;
create table public.order_status_history (
 id bigint generated always as identity primary key,
 order_id uuid not null references public.orders, status text not null,
 actor_id uuid not null references public.actors,
 changed_at timestamptz not null default now()
);
create index history_by_order on public.order_status_history(order_id,changed_at);
create table public.dispatch_jobs (
 order_id uuid primary key references public.orders,
 run_after timestamptz not null default now(), attempts int not null default 0
);
create index due_jobs on public.dispatch_jobs(run_after);
-- Write and check the key in one transaction, even across API instances.
create function public.place_order(c uuid,r uuid,amount numeric,latitude float8,longitude float8,k text)
returns jsonb language plpgsql set search_path=public,pg_temp as $$
declare o orders;
begin
 if not exists(select from actors where id=r and role='restaurant') or
    not exists(select from actors where id=c and role='customer') then
   raise exception 'Invalid customer or restaurant' using errcode='PT422';
 end if;
 insert into orders(customer_id,restaurant_id,total,delivery_lat,delivery_lng,idempotency_key)
 values(c,r,amount,latitude,longitude,k) on conflict(customer_id,idempotency_key) do nothing returning * into o;
 if found then
   insert into order_status_history(order_id,status,actor_id) values(o.id,o.status,c);
 else
   select * into strict o from orders where customer_id=c and idempotency_key=k;
   if (o.restaurant_id,o.total,o.delivery_lat,o.delivery_lng) is distinct from (r,amount,latitude,longitude) then
     raise exception 'Key already used for a different order' using errcode='PT409';
   end if;
 end if;
 return to_jsonb(o)-'idempotency_key';
end $$;

create function public.accept_offer(r uuid,f uuid) returns jsonb language plpgsql set search_path=public,pg_temp as $$
declare a offers; lim int; state text;
begin
 select * into a from offers where id=f and rider_id=r;
 if not found then raise exception 'Offer not found' using errcode='PT404'; end if;
 -- All writers should lock in this order. Check wall time AFTER waiting.
 select status into state from orders where id=a.order_id for update;
 select capacity into lim from actors where id=r and role='rider' for update;
 select * into a from offers where id=f for update;
 if state<>'READY' or lim is null or a.status<>'PENDING' or a.expires_at<=clock_timestamp()
 or exists(select from assignments where order_id=a.order_id)
 or (select count(*) from assignments where rider_id=r and finished_at is null)>=lim then
   raise exception 'Expired offer, unavailable order or rider at capacity' using errcode='PT409';
 end if;
 insert into assignments(order_id,rider_id) values(a.order_id,r);
 update offers set status='ACCEPTED' where id=f;
 delete from dispatch_jobs where order_id=a.order_id;
 return jsonb_build_object('order_id',a.order_id,'rider_id',r);
end $$;
create function public.set_status(u uuid,oid uuid,s text) returns jsonb language plpgsql set search_path=public,pg_temp as $$
declare o orders; driver uuid;
begin
 select * into o from orders where id=oid for update;
 if not found then raise exception 'Order not found' using errcode='PT404'; end if;
 select rider_id into driver from assignments where order_id=oid;
 if not coalesce(
   (u=o.restaurant_id and ((o.status='PLACED' and o.paid_at is not null and s='ACCEPTED')
                         or (o.status='ACCEPTED' and s='READY')))
   or (u=driver and ((o.status='READY' and s='PICKED_UP') or (o.status='PICKED_UP' and s='DELIVERED')))
   or (u in (o.customer_id,o.restaurant_id) and o.status='PLACED' and s='CANCELLED'),false)
 then raise exception 'Transition unavailable for this actor or order' using errcode='PT409'; end if;
 update orders set status=s where id=oid returning * into o;
 insert into order_status_history(order_id,status,actor_id) values(oid,s,u);
 if s='READY' then insert into dispatch_jobs(order_id) values(oid); end if;
 if s='DELIVERED' then update assignments set finished_at=now() where order_id=oid; end if;
 return to_jsonb(o)-'idempotency_key';
end $$;
create function public.record_payment(e text,oid uuid,amt numeric) returns jsonb language plpgsql set search_path=public,pg_temp as $$
begin
 update orders set paid_at=now() where id=oid and total=amt and paid_at is null and status='PLACED';
 if not found then raise exception 'Invalid or repeated payment' using errcode='PT409'; end if;
 insert into payments(event_id,order_id,amount) values(e,oid,amt);
 return jsonb_build_object('paid',true);
end $$;
-- The API owns access control. No direct browser access or RPC invocation.
do $$
declare t text;
begin
 foreach t in array array['actors','orders','payments','offers','assignments','order_status_history','dispatch_jobs'] loop
   execute format('alter table public.%I enable row level security',t);
   execute format('revoke all on public.%I from public, anon, authenticated',t);
   execute format('grant select,insert,update,delete on public.%I to service_role',t);
 end loop;
 foreach t in array array['place_order','set_status','record_payment','accept_offer'] loop
   execute format('revoke execute on function public.%I from public, anon, authenticated',t);
   execute format('grant execute on function public.%I to service_role',t);
 end loop;
end $$;
commit;
