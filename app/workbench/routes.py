"""Generated against §7. This allowlist is shared by Qt dispatch and private FastAPI."""

from typing import NamedTuple


class Route(NamedTuple):
    method: str
    path: str
    op: str
    body: str
    output: str
    status: str
    query: str


_DEFINITIONS = """
POST /session/open open_session Hello Session 200 -
GET /session session None Session 200 -
POST /session/close close_session Empty Closed 200 -
GET /operations/{request_id} receipt None Receipt 200 -
GET /spatial/orrery orrery None Orrery 200 projects,memories,groups
POST /commands/search find Find list[Hit] 200 -
GET /project-directory directory None Directory 200 q,status,project_type,page,archive_source
GET /projects projects None Page[Hit] 200 status,q,limit,cursor
POST /projects create_project CreateProject Book 201 -
GET /projects/{project_id} project None Book 200 -
PATCH /projects/{project_id} edit_project ProjectPatch Book 200 -
POST /projects/{project_id}/delete delete_project Empty Item 200 -
GET /memories/counts memory_counts None MemoryCounts 200 -
GET /memories memories None Page[MemoryCard] 200 query,category,verification_status,expiration_status,min_confidence,include_inactive,needs_verification,sort,limit,cursor
POST /memories add_memory MemoryIn MemoryFile 201 -
GET /memories/{memory_id} memory None MemoryFile 200 -
GET /memories/{memory_id}/revisions/{number} memory_revision None Snapshot 200 -
PATCH /memories/{memory_id} edit_memory MemoryPatch Applied|Waiting 200 -
POST /memories/{memory_id}/confirm confirm_memory Confirm Applied 200 -
POST /memories/{memory_id}/review review_memory LocalReview Applied 200 -
POST /memories/{memory_id}/archive retire_memory Retire Applied|Waiting 200 -
POST /memories/{memory_id}/rollback rollback_memory Rollback Applied|Waiting 200 -
POST /memories/merge merge Merge Applied 200 -
GET /approvals approvals None Page[ReviewItem] 200 status,limit,cursor
GET /approvals/{approval_id} approval None ReviewDetail 200 -
POST /approvals/{approval_id}/decide decide Decision Decided 200 -
POST /approvals/{approval_id}/supplement supplement Supplement ReviewDetail 200 -
GET /assets assets None Page[Tile] 200 facet,scope,skill_scope,project_id,validation_status,q,limit,asset_type,cursor
GET /assets/{asset_id} asset None Specimen 200 -
PATCH /assets/{asset_id} edit_asset AssetPatch Specimen 200 -
GET /assets/{asset_id}/versions versions None Page[Edition] 200 limit,cursor
GET /assets/{asset_id}/versions/{version_id}/source asset_source None AssetSource 200 -
GET /assets/{asset_id}/citations asset_citations None Page[AssetCitation] 200 limit,cursor
POST /assets/{asset_id}/versions/{version_id}/repin repin_asset RepinAsset AssetRepinned 200 -
GET /assets/{asset_id}/versions/{version_id}/evidence evidence None Page[Proof] 200 limit,cursor
POST /assets/{asset_id}/validate validate_asset ProofIn Proven 201 -
GET /assets/{asset_id}/reference reference None Reference 200 version_id
GET /assets/{asset_id}/thumbnail thumbnail None Preparing 200 version_id,size
GET /assets/{asset_id}/preview preview None PreviewText|Preparing 200 version_id,size,view
GET /people people None Page[Person] 200 q,relationship_type,min_closeness,include_archived,limit,cursor
POST /people add_person ProfileFields Person 201 -
GET /people/{person_id} person None Back 200 -
POST /people/{person_id}/reveal-contact contact Empty Contact 200 -
PATCH /people/{person_id} edit_person ProfileFieldsPatch Person 200 -
POST /people/{person_id}/archive archive_person Archive Person 200 -
GET /people/{person_id}/interactions interactions None Page[Interaction] 200 include_archived,limit,cursor
POST /people/{person_id}/interactions add_interaction InteractionIn TimelineChange 201 -
GET /people/{person_id}/interactions/{interaction_id} interaction None Interaction 200 -
PATCH /people/{person_id}/interactions/{interaction_id} edit_interaction InteractionInPatch TimelineChange 200 -
POST /people/{person_id}/interactions/{interaction_id}/archive archive_interaction Archive TimelineChange 200 -
GET /knowledge articles None Page[ArticleHit] 200 query,source_project_id,knowledge_type,validation_status,limit,cursor
GET /knowledge-tasks article_tasks None Page[ArticleTask] 200 limit,cursor
POST /knowledge/{knowledge_id}/tasks task_choice TaskChoice ArticleTask 200 -
POST /knowledge/{knowledge_id}/candidate check_candidate CheckCandidate Article 200 -
POST /knowledge write_article NewWriting Article 201 -
GET /knowledge/{knowledge_id} article None Article 200 -
PATCH /knowledge/{knowledge_id} edit_article EditWriting Article 200 -
GET /knowledge/{knowledge_id}/revisions/{number} article_revision None Snapshot 200 -
POST /knowledge/{knowledge_id}/rollback rollback_article Rollback Article 200 -
POST /knowledge/links link LinkIn Edge 201 -
GET /graph graph None Network 200 center_id,depth,relation_types,max_nodes,include_projects,include_memories,include_sources,center_kind
GET /conflicts conflicts None Page[Clash] 200 status,limit,cursor
POST /conflicts/{conflict_id}/resolve resolve Resolve Clash 200 -
GET /sources/materials materials None Page[Material] 200 status,limit,cursor
GET /sources/materials/{source_id} material None Excerpt 200 -
GET /wiki/inbox inbox None Page[Material] 200 limit,cursor
POST /wiki/runs run_wiki WikiIn Ticket 202 -
GET /wiki/runs/{job_id} wiki_run None WikiRun 200 -
GET /vault/status vault None VaultView 200 -
POST /reviews/daily daily Period Report 200 -
POST /reviews/weekly weekly Period Report 200 -
GET /reviews reports None Page[Report] 200 review_type,limit,cursor
GET /drive drive None DriveView 200 -
GET /drive/receipts drive_receipts None Page[DriveReceipt] 200 limit,cursor
PATCH /drive/schedule drive_schedule DriveSchedule DriveView 200 -
POST /drive/backup drive_backup DriveBackup Ticket 202 -
GET /automation/sync-suite suite None Suite 200 -
PATCH /automation/sync-suite/{rule_id}/membership set_channel ChannelMembership Lane 200 -
POST /automation/sync-suite/{rule_id}/run run_channel ChannelRun Ticket 202 -
PATCH /automation/sync-suite/{rule_id} schedule Schedule Lane 200 -
POST /automation/sync-suite/run run_suite RunSuite RunReply 200 -
GET /sync/status notion None SyncStatusResponse 200 -
POST /sync/notion/pull pull Empty Ticket 202 -
GET /sync/conflicts mirror_conflicts None Page[MirrorClash] 200 provider,limit,cursor
POST /sync/conflicts/{conflict_id}/resolve resolve_mirror ChooseSide Ticket 202 -
GET /vault/resolutions vault_history None Page[VaultDecision] 200 limit,cursor
GET /vault/resolutions/{resolution_id} vault_record None VaultRecord 200 -
GET /vault/conflicts/{conflict_id} vault_comparison None VaultComparison 200 -
POST /vault/conflicts/{conflict_id}/resolve resolve_vault VaultChoice Ticket 202 -
GET /backups/scope backup_scope None BackupScope 200 -
PATCH /backups/scope set_backup_scope BackupOption BackupScope 200 -
GET /backups backups None Page[Backup] 200 limit,cursor
POST /backups/{backup_id}/verify verify Empty Ticket 202 -
GET /jobs jobs None Page[Job] 200 status,job_type,lane_only,current_only,channel,limit,cursor
GET /jobs/{job_id} job None Job 200 -
POST /jobs/{job_id}/cancel cancel Empty Job 200 -
POST /jobs/{job_id}/retry retry Empty Ticket 202 -
GET /agents/sessions agents None Page[Agent] 200 client,limit,cursor
GET /agents/tools tools None list[Tool] 200 -
GET /agents/activity activity None Page[Activity] 200 client,decision,action,limit,cursor
GET /events/stream stream None None 200 after
GET /health health None HealthResponse 200 -
GET /sources sources None Page[Source] 200 limit,cursor
POST /sources/scan scan Scan Ticket 202 -
GET /automation/rules rules None list[Rule] 200 -
PATCH /automation/rules/{rule_id} toggle Toggle Rule 200 -
GET /system/status system None System 200 -
GET /system/usage usage None Usage 200 -
PATCH /system/budget budget Budget Usage 200 -
POST /ai/switch-model switch Switch Model 200 -
GET /system/logs logs None Page[LogLine] 200 level,limit,cursor
GET /system/diagnostics diagnostics None list[Check] 200 check_db_integrity
POST /system/diagnostics/export export ExportOptions Exported 201 -
"""
ROUTES = {r.op: r for r in (Route(*line.split()) for line in _DEFINITIONS.strip().splitlines())}
