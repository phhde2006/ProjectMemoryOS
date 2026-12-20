"""SQLite 数据库管理模块（外键强制 + WAL 模式 + 串行写队列 + 安全在线热备）。

设计要点：
- 所有写操作均提交至专用单写线程的串行队列，在 BEGIN IMMEDIATE 事务中执行，
  彻底避免多线程组件并发修改同一 SQLite 数据库引发的锁竞争与数据损坏。
- 并发读操作通过独立只读连接（query_only = ON）配合 WAL 模式并发执行。
- 提供基于 sqlite3.Connection.backup() 的事务一致热备方法，不直接拷贝活跃数据库文件。
"""

from __future__ import annotations

import logging
import queue
import sqlite3
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import Future
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar

from app.core.exceptions import DatabaseError

T = TypeVar("T")


@dataclass
class _WriteTask:
    fn: Callable[[sqlite3.Connection], Any]
    future: Future[Any]


class DatabaseManager:
    """线程安全的 SQLite 连接与串行写队列管理器。"""

    def __init__(
        self,
        db_path: Path | str,
        *,
        wal_mode: bool = True,
        foreign_keys: bool = True,
        busy_timeout_ms: int = 5000,
        synchronous: str = "NORMAL",
        logger: logging.Logger | None = None,
    ) -> None:
        self._db_path = Path(db_path).expanduser().resolve()
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._wal_mode = wal_mode
        self._foreign_keys = foreign_keys
        self._busy_timeout_ms = busy_timeout_ms
        self._synchronous = synchronous
        self._logger = logger or logging.getLogger("pmos.database")

        self._write_queue: queue.Queue[_WriteTask | None] = queue.Queue()
        self._closed = False
        self._close_lock = threading.Lock()
        self._scope = threading.local()
        self._ready_event = threading.Event()
        self._init_error: BaseException | None = None

        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            name=f"pmos-db-writer-{self._db_path.stem}",
            daemon=True,
        )
        self._writer_thread.start()
        self._ready_event.wait()
        if self._init_error is not None:
            raise DatabaseError(f"初始化 SQLite 写线程失败: {self._init_error}") from self._init_error

    @property
    def db_path(self) -> Path:
        return self._db_path

    @property
    def is_closed(self) -> bool:
        return self._closed

    def _open_connection(self, read_only: bool = False) -> sqlite3.Connection:
        conn = sqlite3.connect(
            str(self._db_path),
            timeout=self._busy_timeout_ms / 1000.0,
            isolation_level=None,  # 显式事务控制，避免 Python sqlite3 隐式事务干扰
            check_same_thread=True,
        )
        conn.row_factory = sqlite3.Row
        conn.execute(f"PRAGMA busy_timeout = {int(self._busy_timeout_ms)}")
        conn.execute(f"PRAGMA foreign_keys = {'ON' if self._foreign_keys else 'OFF'}")
        if read_only:
            conn.execute("PRAGMA query_only = ON")
        else:
            if self._wal_mode:
                conn.execute("PRAGMA journal_mode = WAL")
            conn.execute(f"PRAGMA synchronous = {self._synchronous}")
        return conn

    def _writer_loop(self) -> None:
        conn: sqlite3.Connection | None = None
        try:
            conn = self._open_connection(read_only=False)
        except BaseException as exc:  # pragma: no cover - 仅在磁盘/权限故障时触发
            self._init_error = exc
            self._ready_event.set()
            return

        self._ready_event.set()

        try:
            while True:
                task = self._write_queue.get()
                if task is None:
                    self._write_queue.task_done()
                    break

                try:
                    # 跨进程并发写入时，对 BEGIN IMMEDIATE 的瞬时锁竞争执行有界退避重试
                    for attempt in range(6):
                        try:
                            conn.execute("BEGIN IMMEDIATE")
                            break
                        except sqlite3.OperationalError as lock_exc:
                            msg = str(lock_exc).lower()
                            if ("locked" in msg or "busy" in msg) and attempt < 5:
                                time.sleep(0.05 * (attempt + 1))
                                continue
                            raise
                    result = task.fn(conn)
                    if conn.in_transaction:
                        conn.execute("COMMIT")
                    task.future.set_result(result)
                except BaseException as exc:
                    if conn.in_transaction:
                        try:
                            conn.execute("ROLLBACK")
                        except sqlite3.Error:
                            pass
                    task.future.set_exception(exc)
                finally:
                    self._write_queue.task_done()
        finally:
            if conn is not None:
                try:
                    if self._wal_mode:
                        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                except sqlite3.Error:
                    pass
                conn.close()

    def atomic(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """Compose existing repository commands in one writer transaction.

        Only the writer thread participates. Never perform file/network I/O or
        online backups inside this scope. Propagate failures to roll back.
        """
        if getattr(self._scope, "connection", None) is not None:
            return fn(self._scope.connection)

        def execute(conn: sqlite3.Connection) -> T:
            self._scope.connection = conn
            try:
                return fn(conn)
            finally:
                del self._scope.connection
        return self.write_transaction(execute)

    def write_transaction(self, fn: Callable[[sqlite3.Connection], T]) -> T:
        """将写事务提交至串行写队列并等待执行完成。"""
        current = getattr(self._scope, "connection", None)
        if current is not None:
            return fn(current)
        with self._close_lock:
            if self._closed:
                raise DatabaseError("数据库连接已关闭，无法执行写事务")
            future: Future[T] = Future()
            self._write_queue.put(_WriteTask(fn=fn, future=future))
        return future.result()

    @contextmanager
    def read_snapshot(self) -> Iterator[sqlite3.Connection]:
        """Use a single WAL snapshot for all reads composing one response."""
        if getattr(self._scope, "connection", None) is not None or getattr(self._scope, "reader", None) is not None:
            with self.read_connection() as conn:
                yield conn
            return
        with self.read_connection() as conn:
            conn.execute("BEGIN")
            self._scope.reader = conn
            try:
                yield conn
            finally:
                del self._scope.reader
                conn.rollback()

    @contextmanager
    def read_connection(self) -> Iterator[sqlite3.Connection]:
        """获取线程隔离的只读 SQLite 连接，支持 WAL 模式并发读。"""
        current = getattr(self._scope, "connection", None) or getattr(self._scope, "reader", None)
        if current is not None:
            yield current
            return
        if self._closed:
            raise DatabaseError("数据库连接已关闭，无法执行读操作")
        conn = self._open_connection(read_only=True)
        try:
            yield conn
        finally:
            conn.close()

    def query_all(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> list[sqlite3.Row]:
        """在只读连接上执行查询并返回全部结果行。"""
        with self.read_connection() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchall()

    def query_one(
        self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()
    ) -> sqlite3.Row | None:
        """在只读连接上执行查询并返回首行。"""
        with self.read_connection() as conn:
            cursor = conn.execute(sql, params)
            return cursor.fetchone()

    def get_pragmas(self) -> dict[str, Any]:
        """返回当前数据库关键 PRAGMA 状态（用于健康检查与测试断言）。"""
        with self.read_connection() as conn:
            journal_mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            foreign_keys = conn.execute("PRAGMA foreign_keys").fetchone()[0]
            busy_timeout = conn.execute("PRAGMA busy_timeout").fetchone()[0]
        return {
            "journal_mode": str(journal_mode).lower(),
            "foreign_keys": bool(foreign_keys),
            "busy_timeout": int(busy_timeout),
        }

    def backup_to(self, destination_path: Path | str) -> Path:
        """通过 SQLite 原生 Online Backup API 执行一致性安全热备。"""
        dest = Path(destination_path).expanduser().resolve()
        dest.parent.mkdir(parents=True, exist_ok=True)

        def _do_backup(writer_conn: sqlite3.Connection) -> Path:
            # 退出当前写事务以允许 SQLite backup API 获取一致快照
            if writer_conn.in_transaction:
                writer_conn.execute("COMMIT")
            target_conn = sqlite3.connect(str(dest))
            try:
                writer_conn.backup(target_conn)
            finally:
                target_conn.close()
            return dest

        result = self.write_transaction(_do_backup)
        self._logger.info("数据库一致性热备完成", extra={"backup_path": str(result)})
        return result

    def close(self) -> None:
        """等待队列中全部写任务完成并安全关闭写线程与连接。"""
        with self._close_lock:
            if self._closed:
                return
            self._closed = True
            self._write_queue.put(None)
        self._writer_thread.join(timeout=10.0)

    def __enter__(self) -> DatabaseManager:
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()
