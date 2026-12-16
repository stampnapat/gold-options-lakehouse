-- Runs after every pipeline refresh (job task check_parse_quality). Fails the job,
-- which sends the failure email, when the parser misread a bulletin. The email only
-- says the run failed; the raise_error message below is in the task's run output. The pipeline's
-- expectations on these tables only warn, so without this a miss would flow into
-- the walls, max pain and GEX unnoticed.
--   mismatched_blocks: a TOTAL line differs from the sum of the rows parsed under it
--   rejected_lines:    a gold-product line the parser could not read
--   files_without_rows: a PDF that produced no strike rows at all (e.g. a new layout)
SELECT
  CASE
    WHEN mismatched_blocks + rejected_lines + files_without_rows > 0 THEN raise_error(
      format_string(
        'Parser check failed: %d block totals differ from their rows, %d lines rejected, '
        '%d bulletins without rows. See bronze.block_totals, bronze.parse_rejects and '
        'bronze.bulletin_files, fix the parser, then re-parse (README: After changing the parser).',
        mismatched_blocks, rejected_lines, files_without_rows))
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
        WHERE r.source_file = f.path)) AS files_without_rows
)
