"""Project Memory OS 自定义领域异常定义。"""

from __future__ import annotations


class MemoryOSError(Exception):
    """Project Memory OS 基础异常。"""


class ConfigurationError(MemoryOSError):
    """配置文件缺失、格式非法或路径解析失败。"""


class DatabaseError(MemoryOSError):
    """数据库操作或并发写队列异常。"""


class MigrationError(DatabaseError):
    """数据库迁移校验或执行失败。"""


class StorageError(MemoryOSError):
    """内容寻址存储（CAS）或文件读写异常。"""


class IntegrityError(StorageError):
    """SHA-256 哈希校验失败或存储内容损坏。"""


class SourceNotFoundError(StorageError):
    """原始文件或 CAS 物理对象不存在。"""


class EntityNotFoundError(MemoryOSError):
    """目标实体（项目、资产或版本）不存在。"""


class DuplicateEntityError(MemoryOSError):
    """违反唯一性约束（如重复关联或非法重复操作）。"""


class ImmutableVersionError(MemoryOSError):
    """尝试修改不可变的历史版本记录或对象。"""


class ValidationError(MemoryOSError):
    """业务输入参数校验失败。"""


class SecurityPolicyError(MemoryOSError):
    """触发安全策略拦截（如敏感内容、非法路径或非回环绑定）。"""


class AuthenticationError(MemoryOSError):
    """本地接口鉴权失败或凭据无效。"""


class PermissionDeniedError(MemoryOSError):
    """调用方权限等级不足或尝试执行受禁的破坏性操作。"""
