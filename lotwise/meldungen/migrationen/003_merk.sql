-- Was eine Regel sich zwischen zwei Auswertungen merkt: {"bis": letzter geprüfter Kurstag, "still": bis dahin nie melden,
-- "nach": erst jüngere Tage zählen (vorher waren alle Meldungen aus),
-- "schwelle": Zustand der Schwelle, während die Regel ruht}. Leer: nur der letzte Kurs zählt.
ALTER TABLE regel ADD COLUMN merk TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(merk));
