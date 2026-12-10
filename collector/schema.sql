-- attrapp's collector: one row a day for each installation that sent a report.
CREATE TABLE IF NOT EXISTS reports (
  day TEXT NOT NULL,           -- the day the report came, in UTC; not the time of day
  installation TEXT NOT NULL,  -- the random number of one copy of attrapp, as the report has it
  version TEXT,                -- attrapp's commit, as the report has it
  body TEXT NOT NULL,          -- the report as it came, once it was checked
  PRIMARY KEY (day, installation)
);

-- A bundle that a Mac's owner chose to send (`attrapp health --bundle --send`): what it is, not what it holds. The zip
-- itself is in the KV namespace BUNDLES under its code, which removes it 30 days after it came.
CREATE TABLE IF NOT EXISTS bundles (
  code TEXT PRIMARY KEY,       -- what the sender was given, to name the bundle in an issue
  day TEXT NOT NULL,           -- the day it came, in UTC; not the time of day
  installation TEXT NOT NULL,  -- the random number of one copy of attrapp
  version TEXT,                -- attrapp's commit
  model TEXT,                  -- the Mac's model, as "Mac16,5"
  bytes INTEGER NOT NULL       -- its size
);
