-- Project Memory OS Migration 017: 016 复审安全加固持久化
-- 非破坏性增量迁移：历史迁移 001-016 严格保持只读不可变。
-- 1. notion_comparisons 持久化核对时的远端完整可编辑字段投影，防止同时间戳下远端再次改写绕过裁决校验；
-- 2. asset_versions 持久化真实创建者 actor，避免仅凭 change_description 文本识别自评；
-- 3. 精准修正 015->016 升级期间被默认设为 promotion_eligible=1 的历史受限自评记录（仅限有确凿未升格/受限证据者，不误伤正常已验证记录）。

ALTER TABLE notion_comparisons ADD COLUMN remote_projection_json TEXT NOT NULL DEFAULT '';

ALTER TABLE asset_versions ADD COLUMN created_by TEXT NOT NULL DEFAULT '';

UPDATE validation_records
SET promotion_eligible = 0
WHERE result = 'passed'
  AND promotion_eligible = 1
  AND (
      EXISTS (
          SELECT 1
          FROM asset_versions av
          JOIN assets a ON a.id = av.asset_id
          WHERE av.id = validation_records.asset_version_id
            AND av.version_number = a.current_version
            AND a.validation_status <> 'verified'
            AND NOT EXISTS (
                SELECT 1
                FROM validation_records vr_fail
                WHERE vr_fail.asset_version_id = validation_records.asset_version_id
                  AND vr_fail.result = 'failed'
            )
      )
      OR EXISTS (
          SELECT 1
          FROM audit_logs al
          WHERE al.target_type = 'asset_version'
            AND al.target_id = validation_records.asset_version_id
            AND al.action = 'validation.record'
            AND (
                al.details LIKE '%"promotion_eligible": false%'
                OR al.details LIKE '%"allow_auto_promote": false%'
                OR (
                    al.details LIKE '%"result": "passed"%'
                    AND al.details LIKE '%"computed_status": "partially_verified"%'
                    AND NOT EXISTS (
                        SELECT 1
                        FROM validation_records vr_fail2
                        WHERE vr_fail2.asset_version_id = validation_records.asset_version_id
                          AND vr_fail2.result = 'failed'
                    )
                )
            )
      )
  );
