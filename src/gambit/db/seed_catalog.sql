-- Reference data for the consulting catalog. Safe to run repeatedly: rows that already
-- exist are left alone. Add new services here, not in schema.sql.

INSERT INTO service_categories (id, name) VALUES
    ('marketing_customer_acquisition', 'Marketing & Customer Acquisition'),
    ('customer_retention',             'Customer Retention'),
    ('revenue_growth',                 'Revenue Growth'),
    ('operational_efficiency',         'Operational Efficiency'),
    ('demand_forecasting',             'Demand Forecasting'),
    ('pricing_optimization',           'Pricing Optimization')
ON CONFLICT (id) DO NOTHING;

-- The one service approved for MVP v1. It uses public information only.
INSERT INTO services (id, category_id, name, description, status) VALUES
    ('website_conversion_readiness',
     'marketing_customer_acquisition',
     'Website conversion-readiness assessment',
     'Assess objectively observable public website signals, such as unavailable inquiry pages, broken booking links and barriers to contacting a business. Possible effects on conversions or revenue are unverified hypotheses.',
     'active')
ON CONFLICT (id) DO NOTHING;
