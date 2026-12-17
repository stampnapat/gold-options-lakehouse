-- Runs after every pipeline refresh (job task check_parse_quality). Fails the job,
-- which sends the failure email, when the parser misread a bulletin. The email only
-- says the run failed; the raise_error message below is in the task's run output. The pipeline's
-- expectations on these tables only warn, so without this a miss would flow into
-- the walls, max pain and GEX unnoticed.
--   mismatched_blocks: a TOTAL line differs from the sum of the rows parsed under it
--   rejected_lines:    a gold-product line the parser could not read
--   files_without_rows: a PDF that produced no strike rows at all (e.g. a new layout)
--   files_without_delta: a PDF ingested in the last 2 days with no printed delta on
--                      any row. CME printed one (the 25 Nov 2026 PRELIMINARY); with no
--                      delta the weekly sides, expiries and the forward can't be read.
--                      Only recent files count: CME keeps just the latest bulletin
--                      online, so the email is useful only while the FINAL can still
--                      be downloaded, and an old gap must not fail every later run.
--   duplicate_series:  two silver rows with the same trade date, product, expiry,
--                      strike and side (rows with no side or expiry are left out:
--                      expired and moneyness rows record one on purpose)
SELECT
  CASE
    WHEN mismatched_blocks + rejected_lines + files_without_rows + files_without_delta
         + duplicate_series > 0 THEN raise_error(
      format_string(
        'Bulletin check failed: %d block totals differ from their rows, %d lines rejected, '
        '%d bulletins without rows, %d recent bulletins without deltas, %d duplicate '
        'series in silver. Parser: see bronze.block_totals, bronze.parse_rejects and '
        'bronze.bulletin_files, fix the parser, then re-parse (README: After changing the '
        'parser). No deltas: download and upload the FINAL bulletin for that date while '
        'CME still has it. Duplicates: see silver.option_series (inference bug).',
        mismatched_blocks, rejected_lines, files_without_rows, files_without_delta,
        duplicate_series))
    ELSE 'ok'
  END AS parse_quality
FROM (
  SELECT
    (SELECT count(*) FROM IDENTIFIER(:catalog || '.bronze.block_totals')
      WHERE rows_open_interest IS DISTINCT FROM open_interest) AS mismatched_blocks,
    (SELECT count(*) FROM IDENTIFIER(:catalog || '.bronze.parse_rejects')) AS rejected_lines,
    (SELECT count(*) FROM IDENTIFIER(:catalog || '.bronze.bulletin_files') f
      WHERE NOT EXISTS (
        SELECT 1 FROM IDENTIFIER(:catalog || '.bronze.option_rows') r
        WHERE r.source_file = f.path)) AS files_without_rows,
    (SELECT count(*) FROM (
      SELECT source_file FROM IDENTIFIER(:catalog || '.bronze.option_rows')
      GROUP BY source_file
      HAVING count(delta) = 0
        AND max(_ingested_at) >= current_timestamp() - INTERVAL 2 DAYS)) AS files_without_delta,
    (SELECT count(*) FROM (
      SELECT 1 FROM IDENTIFIER(:catalog || '.silver.option_series')
      WHERE side IS NOT NULL AND expiry IS NOT NULL
      GROUP BY trade_date, product_code, expiry, strike, side
      HAVING count(*) > 1)) AS duplicate_series
)
