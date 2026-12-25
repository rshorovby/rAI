-- Last 30 days UTC. Independent counts. A trial offer is not a verified trial.
SELECT event_type,
       coalesce(json_extract(payload, '$.variant'), '-') AS variant,
       coalesce(json_extract(payload, '$.source'), 'server') AS source,
       coalesce(json_extract(payload, '$.plan'), '') AS plan,
       coalesce(json_extract(payload, '$.trialOffered'), '-') AS trial_offered,
       count(DISTINCT user_id) AS players,
       count(*) AS events
FROM events
WHERE event_type GLOB 'ios_*'
  AND created_at >= datetime('now', '-30 days')
  AND json_valid(payload)
GROUP BY event_type, variant, source, plan, trial_offered
ORDER BY event_type, variant, source, plan, trial_offered;

-- Two views of the SAME 14-day cohorts. Never sum first and last.
-- Last = last impression before first verified access, or before the window
-- closes for non-buyers. A subsequent payment stays with the trial's paywall.
WITH impressions AS (
  SELECT user_id, min(id) AS first_id FROM events
  WHERE event_type = 'ios_paywall_viewed' GROUP BY user_id
), cohort AS (
  SELECT e.user_id, i.first_id, cast(strftime('%s', e.created_at) AS integer) AS start
  FROM impressions i JOIN events e ON i.first_id = e.id
  WHERE e.created_at <= datetime('now','-14 days')
), outcomes AS (
  SELECT c.user_id, c.first_id,
         coalesce(min(t.started), c.start+14*86400-1) AS cutoff,
         max(CASE WHEN t.trial=1 THEN 1 ELSE 0 END) AS tried,
         max(CASE WHEN t.trial=0 THEN 1 ELSE 0 END) AS paid,
         max(CASE WHEN t.trial=0 AND t.revoked=1 THEN 1 ELSE 0 END) AS revoked
  FROM cohort c LEFT JOIN ios_transactions t
    ON t.player=c.user_id AND t.started>=c.start AND t.started<c.start+14*86400
  WHERE NOT EXISTS (SELECT 1 FROM ios_transactions p WHERE p.player=c.user_id AND p.started<c.start)
  GROUP BY c.user_id, c.first_id, c.start
), touches AS (
  SELECT 'first' AS attribution, first_id AS impression, tried, paid, revoked FROM outcomes
  UNION ALL
  SELECT 'last', (
    SELECT max(e.id) FROM events e
    WHERE e.user_id=o.user_id AND e.event_type='ios_paywall_viewed'
      AND e.created_at<=datetime(o.cutoff, 'unixepoch')
  ), tried, paid, revoked FROM outcomes o
)
SELECT attribution, coalesce(json_extract(e.payload,'$.variant'), 'legacy') AS variant,
       json_extract(e.payload,'$.source') AS source, count(*) AS viewers,
       sum(tried) AS trials, sum(paid) AS paid, sum(revoked) AS revoked,
       round(100.0*sum(paid)/count(*),2) AS paid_percent
FROM touches t JOIN events e ON e.id=t.impression
GROUP BY attribution, variant, source ORDER BY attribution, variant, source;
