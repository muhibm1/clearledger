-- What each customer was billed and has paid, in USD, with the invoices and
-- payments behind every figure. paid is what the invoices show as settled; cash_received is the money
-- that actually came in, net of refunds paid back (cash_refunded shows those separately). Invoices dated
-- after the as_of date are not in invoiced or open; invoiced_after_as_of shows what was left out.
-- A party that paid money in but was never invoiced still has a row (billed 0), so its cash is counted.
with inv as (select * from {{ ref('int_invoices') }}),
pay as (
    select customer_key, payment_id, payment_type, amount from {{ ref('int_payments') }}
),
billed as (
    select
        inv.customer_key,
        max(inv.customer_name) as customer_name,
        sum(inv.amount) as invoiced,
        sum(inv.amount_paid) as paid,
        sum(inv.amount_open) as open,
        count(*) as invoice_count,
        array_agg(inv.invoice_id order by inv.invoice_id) as source_invoice_ids
    from inv
    group by inv.customer_key
),
customers as (
    select customer_key, customer_name, invoiced, paid, open, invoice_count, source_invoice_ids from billed
    union all
    select p.customer_key, (select max(c.customer_name) from {{ ref('int_customers') }} c
                            where c.customer_key = p.customer_key),
           0, 0, 0, 0, '{}'::int[]
    from (select distinct customer_key from pay where customer_key is not null) p
    where p.customer_key not in (select customer_key from billed)
)
select
    b.customer_key,
    b.customer_name,
    b.invoiced,
    b.paid,
    coalesce((select sum(amount) from pay where pay.customer_key = b.customer_key), 0) as cash_received,
    coalesce((select -sum(amount) from pay where pay.customer_key = b.customer_key
              and pay.payment_type = 'outbound'), 0) as cash_refunded,
    b.open,
    coalesce((select sum(l.amount) from {{ ref('stg_invoices') }} l
              join {{ ref('int_customers') }} lc on lc.partner_id = l.partner_id
              where lc.customer_key = b.customer_key and l.state = 'posted'
                and l.move_type in ('out_invoice', 'out_refund')
                and l.invoice_date > '{{ var("as_of") }}'::date), 0) as invoiced_after_as_of,
    b.invoice_count,
    b.source_invoice_ids,
    (select array_agg(payment_id order by payment_id) from pay where pay.customer_key = b.customer_key) as source_payment_ids
from customers b
