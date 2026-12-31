-- Two retainers, September 2026. One more October worklog, no edits to September.
-- All data synthetic. Run in an empty SQLite session.
CREATE TEMP TABLE logs (
  item TEXT, seq INTEGER, started TEXT, seconds INTEGER,
  PRIMARY KEY(item,seq)
);
-- seq tracks creation order within a work item. Start and update order agree.
WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<1001)
INSERT INTO logs
SELECT 'A', i,
       datetime('2026-10-01','+' || (i-2) || ' minutes'), 60
  FROM n WHERE i>1
UNION ALL
SELECT 'B', i,
       datetime('2026-08-01','+' || (i-1) || ' minutes'), 60
  FROM n WHERE i<=1000;
INSERT INTO logs VALUES
  ('A',1,'2026-09-02 09:00:00',1800),
  ('B',1001,'2026-09-03 09:00:00',1800);

-- A snapshot taken immediately before A's last October entry.
CREATE TEMP VIEW previous_counts AS
SELECT item, count(*) AS n FROM logs
 WHERE NOT (item='A' AND seq=1001) GROUP BY item;

-- Model the documented search window only. No emulation of the Jira service.
CREATE TEMP VIEW september AS SELECT * FROM logs
 WHERE started>='2026-09-01' AND started<'2026-10-01';
CREATE TEMP VIEW found AS
 SELECT DISTINCT item FROM (
   SELECT *,row_number() OVER (PARTITION BY item ORDER BY seq DESC) AS newest
   FROM logs
 ) WHERE newest<=1000 AND started>='2026-09-01' AND started<'2026-10-01';
CREATE TEMP VIEW known_large AS SELECT item FROM previous_counts WHERE n>1000;
CREATE TEMP VIEW current_large AS
 SELECT item FROM logs GROUP BY item HAVING count(*)>1000;

-- Each selected key leads to a complete paginated September read.
-- The error happens even if every one of those reads succeeds.
CREATE TEMP VIEW selection AS
 SELECT 1 AS route, item FROM found
 UNION ALL SELECT 2, item FROM found
 UNION ALL SELECT 2, item FROM known_large
 UNION ALL SELECT 3, item FROM (SELECT * FROM found UNION SELECT * FROM known_large)
 UNION ALL SELECT 4, item FROM (SELECT * FROM found UNION SELECT * FROM current_large)
 UNION ALL SELECT 5, item FROM (SELECT DISTINCT item FROM logs);
CREATE TEMP VIEW report AS
 SELECT route,item,seq,seconds FROM selection JOIN september USING(item);
WITH names(route,method) AS (VALUES
  (1,'Search only'),
  (2,'Append cached keys'),
  (3,'Union cached keys'),
  (4,'Union current keys'),
  (5,'All items in scope')
)
SELECT method, count(seq) AS rows, coalesce(sum(seconds),0)/60 AS minutes,
       sum(CASE WHEN item='A' THEN seconds ELSE 0 END)/60 AS A_min,
       sum(CASE WHEN item='B' THEN seconds ELSE 0 END)/60 AS B_min
  FROM names LEFT JOIN report USING(route) GROUP BY route,method ORDER BY route;

-- For an export comparison, check multiplicity, then look at the value per ID.
-- The same (item,seq) is the same worklog throughout this example.
SELECT item,seq,count(*) AS copies FROM report
 WHERE route=2 GROUP BY item,seq HAVING count(*)>1;
SELECT item,seq FROM september EXCEPT SELECT item,seq FROM report WHERE route=2;
