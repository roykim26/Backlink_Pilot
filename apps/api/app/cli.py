"""BacklinkPilot 管理命令行。

用法：
  python -m app.cli create-admin --email admin@example.com --display-name 管理员
  python -m app.cli reset-password --email admin@example.com
  python -m app.cli unlock-user --email admin@example.com
  python -m app.cli list-users
  python -m app.cli reconcile-search-usage --usage-id <uuid> --confirmed-cost 0 --confirmed-requests 1 --by 运维 --note "服务商账单确认未计费"
"""
from __future__ import annotations

import argparse
import getpass
import sys
from datetime import timezone

from sqlalchemy import select, update

from app.audit import record_audit
from app.db import get_session_factory, reset_engine
from app.login_limits import clear_email_limits
from app.models import User, UserSession
from app.security import hash_password, validate_password_strength


def _read_new_password(prompt: str = "请输入新密码（至少 12 位，输入不显示）: ") -> str:
    first = getpass.getpass(prompt)
    second = getpass.getpass("请再次输入新密码: ")
    if first != second:
        print("两次输入的密码不一致，已取消。", file=sys.stderr)
        raise SystemExit(2)
    errors = validate_password_strength(first)
    if errors:
        print("密码不符合安全要求：", file=sys.stderr)
        for item in errors:
            print(f"  - {item}", file=sys.stderr)
        raise SystemExit(2)
    return first


def cmd_create_admin(args: argparse.Namespace) -> int:
    from datetime import datetime

    email = args.email.strip().lower()
    display_name = (args.display_name or "管理员").strip()
    password = _read_new_password()
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        existing = db.scalar(select(User).where(User.email == email))
        if existing is not None:
            print(f"用户 {email} 已存在，未做修改。如需重置密码请用 reset-password。", file=sys.stderr)
            return 1
        user = User(
            email=email,
            password_hash=hash_password(password),
            display_name=display_name,
            role="admin",
            is_active=True,
            must_change_password=True,
        )
        db.add(user)
        db.flush()
        record_audit(db, action="admin_created_by_cli", actor_label="cli", entity_type="user", entity_id=str(user.id), after={"email": email, "role": "admin", "must_change_password": True})
        db.commit()
        print(f"管理员已创建：{email}（下次登录后需要修改密码）")
    return 0


def cmd_reset_password(args: argparse.Namespace) -> int:
    from datetime import datetime

    email = args.email.strip().lower()
    password = _read_new_password()
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            print(f"未找到用户 {email}", file=sys.stderr)
            return 1
        now = datetime.now(timezone.utc)
        user.password_hash = hash_password(password)
        user.must_change_password = True
        user.failed_login_count = 0
        user.locked_until = None
        clear_email_limits(db, email)
        db.execute(update(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None)).values(revoked_at=now))
        record_audit(db, action="password_reset_by_cli", actor_label="cli", entity_type="user", entity_id=str(user.id), after={"must_change_password": True, "sessions_revoked": True})
        db.commit()
        print(f"已重置密码并吊销全部会话：{email}")
    return 0


def cmd_unlock_user(args: argparse.Namespace) -> int:
    email = args.email.strip().lower()
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        if user is None:
            print(f"未找到用户 {email}", file=sys.stderr)
            return 1
        user.failed_login_count = 0
        user.locked_until = None
        clear_email_limits(db, email)
        record_audit(db, action="unlock_user_by_cli", actor_label="cli", entity_type="user", entity_id=str(user.id), after={"locked_until": None})
        db.commit()
        print(f"已解除登录锁定：{email}")
    return 0


def cmd_list_users(args: argparse.Namespace) -> int:
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        users = db.scalars(select(User).order_by(User.created_at.asc())).all()
        for user in users:
            locked = user.locked_until.isoformat() if user.locked_until else "-"
            print(f"{user.email}\t{user.role}\tactive={user.is_active}\tmust_change={user.must_change_password}\tlocked_until={locked}")
    return 0


def cmd_reconcile_search_usage(args: argparse.Namespace) -> int:
    from decimal import Decimal, InvalidOperation
    import uuid

    from app.discovery.service import reconcile_search_usage

    try:
        usage_id = uuid.UUID(args.usage_id)
    except (ValueError, AttributeError):
        print("--usage-id 不是合法的 UUID", file=sys.stderr)
        return 1
    try:
        cost = Decimal(args.confirmed_cost)
    except (InvalidOperation, TypeError):
        print("--confirmed-cost 不是合法数字", file=sys.stderr)
        return 1
    SessionLocal = get_session_factory()
    with SessionLocal() as db:
        try:
            result = reconcile_search_usage(
                db,
                usage_id,
                confirmed_cost_usd=cost,
                confirmed_requests=args.confirmed_requests,
                by=args.by,
                note=args.note or "",
            )
        except ValueError as exc:
            print(f"对账失败：{exc}", file=sys.stderr)
            return 1
        print(
            "对账完成："
            f" usage_id={result['usage_id']} provider={result['provider']}"
            f" status={result['status']} billed_basis={result['billed_basis']}"
            f" cost_usd={result['cost_usd']} budget_status={result['budget_status']}"
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="BacklinkPilot 管理命令行")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("create-admin", help="创建管理员账号（交互输入密码）")
    p.add_argument("--email", required=True)
    p.add_argument("--display-name", default="管理员")
    p.set_defaults(func=cmd_create_admin)
    p = sub.add_parser("reset-password", help="重置指定用户密码并吊销全部会话")
    p.add_argument("--email", required=True)
    p.set_defaults(func=cmd_reset_password)
    p = sub.add_parser("unlock-user", help="解除指定用户的登录锁定")
    p.add_argument("--email", required=True)
    p.set_defaults(func=cmd_unlock_user)
    p = sub.add_parser("list-users", help="列出全部用户")
    p.set_defaults(func=cmd_list_users)
    p = sub.add_parser("reconcile-search-usage", help="对账超时未知的搜索计费占用（确认 0 或实际费用）")
    p.add_argument("--usage-id", required=True, help="ExternalApiUsage 的 UUID")
    p.add_argument("--confirmed-cost", required=True, help="服务商确认的实际费用（USD，0 表示未计费）")
    p.add_argument("--confirmed-requests", type=int, required=True, help="确认的外部请求次数（≥0）")
    p.add_argument("--by", required=True, help="对账操作人")
    p.add_argument("--note", default="", help="对账依据/备注")
    p.set_defaults(func=cmd_reconcile_search_usage)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return int(args.func(args))
    finally:
        reset_engine()


if __name__ == "__main__":
    raise SystemExit(main())
