-- Letzter Fehlschlag eines Meldewegs: nur Fehlschläge in einem zusammenhängenden Zeitraum zählen für die Störung.
ALTER TABLE meldeweg ADD COLUMN fehler_zuletzt TEXT;
