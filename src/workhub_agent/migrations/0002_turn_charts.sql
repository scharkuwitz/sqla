-- Chart specs rendered during a turn (list of ChartSpec as JSON).

ALTER TABLE agent.turns ADD COLUMN IF NOT EXISTS charts jsonb NOT NULL DEFAULT '[]';
