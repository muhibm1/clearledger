-- One row per money or status field that changed between two loaded versions of a record: invoices and
-- credit notes, sales orders, CRM deals, payments and contacts. The raw tables keep every version the
-- loader saw, so an order re-priced after it was invoiced, a deal moved out of a won stage, or a customer
-- archived while it still owes money shows here. after_confirmed is true when the earlier version was
-- already committed: an invoice posted, an order confirmed, a payment posted, a deal won or lost, any
-- contact. Values are as Odoo sends them; a link shows its display name.
with versions as (
    select 'invoice' as kind, odoo_id, write_date, payload,
           lag(payload) over w as prev, lag(write_date) over w as prev_at
    from {{ source('odoo', 'account_move') }}
    where payload->>'move_type' in ('out_invoice', 'out_refund')
    window w as (partition by odoo_id order by write_date)
    union all
    select 'order', odoo_id, write_date, payload, lag(payload) over w, lag(write_date) over w
    from {{ source('odoo', 'sale_order') }}
    window w as (partition by odoo_id order by write_date)
    union all
    select 'deal', odoo_id, write_date, payload, lag(payload) over w, lag(write_date) over w
    from {{ source('odoo', 'crm_lead') }}
    where payload->>'type' = 'opportunity'
    window w as (partition by odoo_id order by write_date)
    union all
    select 'payment', odoo_id, write_date, payload, lag(payload) over w, lag(write_date) over w
    from {{ source('odoo', 'account_payment') }}
    window w as (partition by odoo_id order by write_date)
    union all
    select 'partner', odoo_id, write_date, payload, lag(payload) over w, lag(write_date) over w
    from {{ source('odoo', 'res_partner') }}
    window w as (partition by odoo_id order by write_date)
),
fields (kind, field) as (
    values ('invoice', 'amount_total'), ('invoice', 'state'), ('invoice', 'partner_id'),
           ('invoice', 'invoice_date'), ('invoice', 'invoice_date_due'), ('invoice', 'currency_id'),
           ('order', 'amount_total'), ('order', 'state'), ('order', 'partner_id'), ('order', 'date_order'),
           ('order', 'opportunity_id'), ('order', 'currency_id'),
           ('deal', 'expected_revenue'), ('deal', 'stage_id'), ('deal', 'active'), ('deal', 'probability'),
           ('deal', 'partner_id'), ('deal', 'date_closed'), ('deal', 'name'),
           ('payment', 'amount'), ('payment', 'amount_company_currency_signed'), ('payment', 'state'),
           ('payment', 'partner_id'), ('payment', 'date'), ('payment', 'currency_id'),
           ('partner', 'active'), ('partner', 'name'), ('partner', 'commercial_partner_id')
),
stages as ({{ latest('crm_stage', 'crm.stage') }})
select
    v.kind,
    v.odoo_id as record_id,
    v.payload->>'name' as reference,
    f.field,
    case jsonb_typeof(v.prev->f.field) when 'array' then v.prev->f.field->>1 when 'null' then null
         else v.prev->f.field #>> '{}' end as old_value,
    case jsonb_typeof(v.payload->f.field) when 'array' then v.payload->f.field->>1 when 'null' then null
         else v.payload->f.field #>> '{}' end as new_value,
    v.prev_at as old_version_at,
    v.write_date as new_version_at,
    case v.kind when 'deal' then v.prev->'stage_id'->>1 when 'partner' then v.prev->>'active'
         else v.prev->>'state' end as old_state,
    case v.kind
        when 'invoice' then v.prev->>'state' = 'posted'
        when 'order' then v.prev->>'state' in ('sale', 'done')
        when 'payment' then v.prev->>'state' in ('posted', 'paid', 'in_process')
        when 'deal' then coalesce((s.payload->>'is_won')::boolean, false) or v.prev->>'active' = 'false'
        else true end as after_confirmed
from versions v
join fields f on f.kind = v.kind
left join stages s on v.kind = 'deal'
    and s.odoo_id = (case when jsonb_typeof(v.prev->'stage_id') = 'array' then (v.prev->'stage_id'->>0)::int end)
where v.prev is not null
  and (v.payload->f.field) is distinct from (v.prev->f.field)
