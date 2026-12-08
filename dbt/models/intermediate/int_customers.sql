-- One customer per real-world company. Odoo can hold the same company twice
-- (a second rep, a new spelling, "Inc." added), so partners are grouped by a
-- normalized email or a normalized name, and the oldest record is the key.
-- A contact rolls up into the company Odoo files it under, unless its own email domain says it
-- belongs elsewhere: a contact on another company's domain goes to that company, and one on a
-- domain no company uses stands as its own customer (a client filed by mistake as a contact of an
-- unrelated firm). Personal mailboxes and contacts without an email follow Odoo.
with s as (
    select s.*,
        nullif(split_part(s.email, '@', 2), '') as email_domain,
        split_part(regexp_replace(split_part(s.email, '@', 2), '^(mail|email|accounts|billing|finance|ap|info)\.', ''),
                   '.', 1) as domain_core
    from {{ ref('stg_partners') }} s
),
own_domain as (
    select domain_core, min(partner_id) as company_id
    from s where coalesce(commercial_partner_id, partner_id) = partner_id and email_domain is not null
    group by domain_core
),
p as (
    select s.*,
        case when s.commercial_partner_id is null or s.commercial_partner_id = s.partner_id then s.partner_id
             when s.email_domain is null
                  or s.email_domain ~ '(^|\.)(gmail|googlemail|yahoo|hotmail|outlook|live|msn|icloud|me|mac|aol|proton|protonmail|gmx|mail|yandex|zoho|fastmail|comcast|verizon|att|btinternet|sky)\.'
                  or parent.email is null
                  or s.domain_core = split_part(regexp_replace(split_part(parent.email, '@', 2),
                                                 '^(mail|email|accounts|billing|finance|ap|info)\.', ''), '.', 1)
                then s.commercial_partner_id
             else coalesce(d.company_id, s.partner_id) end as company_id,
        trim(regexp_replace(regexp_replace(lower(s.partner_name), '[^a-z0-9 ]', ' ', 'g'),
             '\m(inc|llc|ltd|co|corp|corporation|company)\M', '', 'g')) as name_norm
    from s
    left join {{ ref('stg_partners') }} parent on parent.partner_id = s.commercial_partner_id
    left join own_domain d on d.domain_core = s.domain_core and d.company_id <> s.commercial_partner_id
),
companies as (
    select partner_id as company_id, partner_name, email, country,
        regexp_replace(name_norm, '\s+', ' ', 'g') as name_norm
    from p where partner_id = company_id
),
keyed as (
    select c.*,
        least(
            -- Same name is the same company only when the emails do not disagree: two
            -- restaurants called "Rustic Table" and "Rustic Table LLC" with different
            -- addresses stay two customers (and duplicate_customers lists them for a person).
            min(company_id) over (partition by name_norm, coalesce(email, '')),
            -- A missing email is not a match: Postgres would put every partner
            -- without one in the same window and merge them. A shared email alone is not
            -- a match either (a bookkeeper's mailbox serves several clients): the names must
            -- also start the same way.
            case when email is null then company_id
                 else min(company_id) over (partition by email, split_part(name_norm, ' ', 1)) end
        ) as customer_key
    from companies c
)
select
    p.partner_id,
    k.customer_key,
    key_row.partner_name as customer_name,
    key_row.country as customer_country,
    count(*) over (partition by k.customer_key) > 1 and p.partner_id = p.company_id
        and k.customer_key <> p.partner_id as merged_into_other
from p
join keyed k on k.company_id = p.company_id
join companies key_row on key_row.company_id = k.customer_key
