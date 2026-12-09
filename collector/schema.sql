-- attrapp's collector: one row a day for each installation that sent a report.
CREATE TABLE IF NOT EXISTS reports (
  day TEXT NOT NULL,           -- the day the report came, in UTC; not the time of day
  installation TEXT NOT NULL,  -- the random number of one copy of attrapp, as the report has it
  version TEXT,                -- attrapp's commit, as the report has it
  body TEXT NOT NULL,          -- the report as it came, once it was checked
  PRIMARY KEY (day, installation)
);
