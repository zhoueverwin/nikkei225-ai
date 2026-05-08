-- Pre-migration integrity audit (run against SQLite source DB).
-- Postgres will reject FK violations during import; SQLite tolerates them.
-- Run: sqlite3 data/nikkei225ai.db < migrations/integrity_audit.sql

.headers on
.mode column

SELECT '=== orphaned documents (company_id missing) ===' AS section;
SELECT id, company_id, doc_type, filing_date
FROM documents
WHERE company_id NOT IN (SELECT id FROM companies)
LIMIT 20;
SELECT count(*) AS orphan_documents FROM documents WHERE company_id NOT IN (SELECT id FROM companies);

SELECT '=== orphaned financial_data (company_id missing) ===' AS section;
SELECT count(*) AS orphan_financial_data FROM financial_data WHERE company_id NOT IN (SELECT id FROM companies);

SELECT '=== financial_data with broken document_id ===' AS section;
SELECT count(*) AS broken_doc_ref FROM financial_data
WHERE document_id IS NOT NULL AND document_id NOT IN (SELECT id FROM documents);

SELECT '=== orphaned reports (company_id missing) ===' AS section;
SELECT count(*) AS orphan_reports_company FROM reports WHERE company_id NOT IN (SELECT id FROM companies);

SELECT '=== reports with broken document_id ===' AS section;
SELECT count(*) AS orphan_reports_doc FROM reports WHERE document_id NOT IN (SELECT id FROM documents);

SELECT '=== orphaned stock_prices ===' AS section;
SELECT count(*) AS orphan_stock_prices FROM stock_prices WHERE company_id NOT IN (SELECT id FROM companies);

SELECT '=== orphaned earnings_calendar ===' AS section;
SELECT count(*) AS orphan_earnings FROM earnings_calendar WHERE company_id NOT IN (SELECT id FROM companies);

SELECT '=== orphaned watchlist ===' AS section;
SELECT count(*) AS orphan_watchlist FROM watchlist WHERE company_id NOT IN (SELECT id FROM companies);

SELECT '=== invalid date strings (filing_date) ===' AS section;
SELECT count(*) AS bad_filing_dates FROM documents
WHERE filing_date IS NOT NULL AND filing_date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*';

SELECT '=== invalid stock_prices.date ===' AS section;
SELECT count(*) AS bad_price_dates FROM stock_prices
WHERE date NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]*';

SELECT '=== JSON validity: financial_data.data ===' AS section;
SELECT count(*) AS bad_json_financial FROM financial_data
WHERE json_valid(data) = 0;

SELECT '=== JSON validity: reports.report_data ===' AS section;
SELECT count(*) AS bad_json_reports FROM reports
WHERE report_data IS NOT NULL AND json_valid(report_data) = 0;

SELECT '=== JSON validity: documents.metadata ===' AS section;
SELECT count(*) AS bad_json_doc_metadata FROM documents
WHERE metadata IS NOT NULL AND json_valid(metadata) = 0;

SELECT '=== JSON validity: agent_memos.content ===' AS section;
SELECT count(*) AS bad_json_memos FROM agent_memos
WHERE json_valid(content) = 0;

SELECT '=== row counts (final reference) ===' AS section;
SELECT 'companies' AS tbl, count(*) AS n FROM companies UNION ALL
SELECT 'documents', count(*) FROM documents UNION ALL
SELECT 'financial_data', count(*) FROM financial_data UNION ALL
SELECT 'stock_prices', count(*) FROM stock_prices UNION ALL
SELECT 'reports', count(*) FROM reports UNION ALL
SELECT 'earnings_calendar', count(*) FROM earnings_calendar UNION ALL
SELECT 'agent_runs', count(*) FROM agent_runs UNION ALL
SELECT 'agent_memos', count(*) FROM agent_memos UNION ALL
SELECT 'watchlist', count(*) FROM watchlist UNION ALL
SELECT 'premium_reports', count(*) FROM premium_reports UNION ALL
SELECT 'premium_purchases', count(*) FROM premium_purchases UNION ALL
SELECT 'ai_summary_usage', count(*) FROM ai_summary_usage UNION ALL
SELECT 'users', count(*) FROM users;
