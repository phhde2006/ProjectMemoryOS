-- 旧备份和新安装都不默认扩大私人原稿的归档范围。
ALTER TABLE backup_records ADD COLUMN includes_inbox INTEGER NOT NULL DEFAULT 0 CHECK(includes_inbox IN (0,1));
ALTER TABLE backup_records ADD COLUMN inbox_file_count INTEGER NOT NULL DEFAULT 0 CHECK(inbox_file_count >= 0);
ALTER TABLE backup_records ADD COLUMN inbox_skipped_count INTEGER NOT NULL DEFAULT 0 CHECK(inbox_skipped_count >= 0);
CREATE TABLE backup_preferences (
    id INTEGER PRIMARY KEY CHECK(id=1),
    include_inbox INTEGER NOT NULL CHECK(include_inbox IN (0,1))
);
