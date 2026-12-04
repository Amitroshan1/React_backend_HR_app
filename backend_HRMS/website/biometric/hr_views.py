"""
HR Biometric Attendance reporting (read-only).

Sits alongside the working ingestion pipeline:

    biometric_logs
        -> incremental upsert biometric_attendance_day
        -> HR reporting API (this module)
        -> HR Biometric Attendance UI

This module is a READ/REPORTING layer over biometric_attendance_day
(incrementally upserted from biometric_logs). It never writes to
biometric_logs, never creates Punch/PunchSession, and never talks to the device.

Scan classification (uses actual BiometricLog fields, no new status system):

  A. Valid employee scan  -> punch_time NOT NULL, status NOT invalid, admin_id NOT NULL
  B. Unmapped scan        -> punch_time NOT NULL, status NOT invalid, admin_id IS NULL
  C. Invalid/protocol     -> punch_time IS NULL, or status in {failed, duplicate, unknown_device}

OPLOG / operational records never reach biometric_logs as attendance (handled in
service.py operlog branch), so they are naturally excluded.
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, time
from functools import wraps
from typing import Dict, List, Optional, Set, Tuple

from flask import Blueprint, jsonify, request
from flask_jwt_extended import get_jwt, jwt_required

from .. import db
from ..datetime_utils import IST, isoformat_api
from ..models.Admin_models import Admin
from .device_manager import (
    device_online_timeout_seconds,
    is_device_online,
)
from .models import BiometricAttendanceDay, BiometricDevice, BiometricLog
from .day_rollup import rebuild_attendance_days_from_logs
from .tenancy import admin_tenant_clause, day_tenant_clause, device_tenant_clause, log_tenant_clause

biometric_hr_bp = Blueprint("biometric_hr", __name__)
logger = logging.getLogger(__name__)

# Statuses that are NOT a real employee/unmapped scan for reporting purposes.
# - failed: malformed / invalid timestamp / bad user id (service.py)
# - duplicate: already ingested, not a new scan (service.py)
# - unknown_device: device rejected (device_manager.py)
_INVALID_SCAN_STATUSES = frozenset({"failed", "duplicate", "unknown_device"})

_MAPPING_FAIL_STATUSES = frozenset(
    {
        "unknown_employee",
        "invalid_mapping",
        "ambiguous_employee_mapping",
        "unmapped_permanent",
    }
)

DEFAULT_PER_PAGE = 25
MAX_PER_PAGE = 200


def _attendance_label_for_day(*, admin_id, punch_date) -> dict:
    """
    Clarify machine scans vs My Attendance punch:
      applied_to_punch | unmapped | not_applied_to_punch

    Uses biometric_logs.punch_session_id (not Punch model) so HR reporting
    stays isolated from attendance ORM relationships.
    """
    if admin_id is None or punch_date is None:
        return {
            "attendance_status": "unmapped",
            "attendance_label": "Unmapped — not in attendance",
        }
    start = datetime.combine(punch_date, datetime.min.time())
    end = datetime.combine(punch_date, datetime.max.time())
    linked = (
        BiometricLog.query.filter(
            BiometricLog.admin_id == admin_id,
            BiometricLog.punch_session_id.isnot(None),
            BiometricLog.punch_time >= start,
            BiometricLog.punch_time <= end,
        )
        .limit(1)
        .first()
    )
    if linked is not None:
        return {
            "attendance_status": "applied_to_punch",
            "attendance_label": "Applied to punch",
        }
    return {
        "attendance_status": "not_applied_to_punch",
        "attendance_label": "Scanned — not applied to punch",
    }


def _attendance_label_for_scan(log: BiometricLog) -> dict:
    status = (log.status or "").strip()
    if log.punch_session_id:
        return {
            "attendance_status": "applied_to_punch",
            "attendance_label": "Applied to punch",
        }
    if status in _MAPPING_FAIL_STATUSES or log.admin_id is None:
        if status == "unmapped_permanent":
            return {
                "attendance_status": "unmapped",
                "attendance_label": "Unmapped (permanent) — no employee match",
            }
        return {
            "attendance_status": "unmapped",
            "attendance_label": "Unmapped — not in attendance",
        }
    if status.startswith("ignored") or status == "ignored":
        return {
            "attendance_status": "not_applied_to_punch",
            "attendance_label": f"Scanned — not applied ({status})",
        }
    return {
        "attendance_status": "not_applied_to_punch",
        "attendance_label": "Scanned — not applied to punch",
    }


def hr_required(fn):
    """HR authorization — mirrors Human_resource.hr_required exactly."""

    @wraps(fn)
    def wrapper(*args, **kwargs):
        from ..plan_features import can_access_hr_operations
        from ..module_access import is_protected_operation, module_denied, operation_allowed

        if not can_access_hr_operations(get_jwt()):
            return jsonify({"success": False, "message": "HR access required"}), 403
        if not operation_allowed("hr", protected=is_protected_operation()):
            return module_denied("hr")
        return fn(*args, **kwargs)

    return wrapper


def _parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _parse_month(value: Optional[str]) -> Optional[Tuple[int, int]]:
    if not value:
        return None
    try:
        year, month = (int(x) for x in value.strip().split("-"))
        if 1 <= month <= 12:
            return year, month
    except (ValueError, TypeError):
        return None
    return None


def _resolve_date_range(args) -> Tuple[Optional[date], Optional[date]]:
    """
    Inclusive (start, end). More specific filters win so the HR UI can always
    send the current month as a default without blocking Date / From / To.
    Precedence: date > start/end > month.
    """
    single = _parse_date(args.get("date"))
    if single:
        return single, single

    start = _parse_date(args.get("start"))
    end = _parse_date(args.get("end"))
    if start or end:
        if start and end and end < start:
            start, end = end, start
        return start, end

    month = _parse_month(args.get("month"))
    if month:
        year, mon = month
        last = calendar.monthrange(year, mon)[1]
        return date(year, mon, 1), date(year, mon, last)

    return None, None


def _base_scan_filter():
    """Candidate scans: valid punch_time and not an invalid/protocol status."""
    return (
        BiometricLog.punch_time.isnot(None),
        BiometricLog.status.notin_(_INVALID_SCAN_STATUSES),
    )


def _apply_common_filters(query, args, start, end):
    """Date/device filters for raw biometric_logs (export/detail). DB only."""
    if start:
        query = query.filter(BiometricLog.punch_time >= datetime.combine(start, datetime.min.time()))
    if end:
        query = query.filter(BiometricLog.punch_time <= datetime.combine(end, datetime.max.time()))
    device_sn = (args.get("device_sn") or "").strip()
    if device_sn:
        query = query.filter(BiometricLog.device_serial_number == device_sn)
    return query


def _ensure_day_read_model():
    """If the read model is empty but logs exist, rebuild once (DB only)."""
    if BiometricAttendanceDay.query.first() is not None:
        return
    if BiometricLog.query.filter(BiometricLog.punch_time.isnot(None)).first() is None:
        return
    rebuild_attendance_days_from_logs()
    db.session.commit()


def _scan_count(row: BiometricAttendanceDay) -> int:
    scans = row.total_scans
    if isinstance(scans, list):
        return len(scans)
    return 0


def _fmt_dt(dt) -> Optional[str]:
    return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None


def _as_date(value) -> Optional[date]:
    if value is None or isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, datetime):
        return value.date()
    text = str(value).strip()
    if not text:
        return None
    try:
        return datetime.strptime(text[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _as_datetime(value) -> Optional[datetime]:
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
        try:
            return datetime.strptime(text[:26], fmt)
        except ValueError:
            continue
    return None


def _closed_punch_out_map(
    admin_ids: Set[int], dates: Set[date]
) -> Dict[Tuple[int, date], Optional[datetime]]:
    """
    Attendance punch-out for (admin_id, punch_date).

    None while any session that day is still open, so a later device scan
    is not reported as punch-out before the evening close.

    Reads punch tables with SQL so this reporting module does not import the
    attendance ORM (that mapper is not present in isolated HR tests).
    """
    if not admin_ids or not dates:
        return {}
    try:
        from sqlalchemy import bindparam, inspect, text

        insp = inspect(db.engine)
        if not insp.has_table("punch") or not insp.has_table("punch_sessions"):
            return {}

        punch_rows = db.session.execute(
            text(
                "SELECT id, admin_id, punch_date, punch_out FROM punch "
                "WHERE admin_id IN :admin_ids AND punch_date IN :dates"
            ).bindparams(
                bindparam("admin_ids", expanding=True),
                bindparam("dates", expanding=True),
            ),
            {"admin_ids": list(admin_ids), "dates": list(dates)},
        ).fetchall()
        if not punch_rows:
            return {}

        punch_ids = [row[0] for row in punch_rows if row[0] is not None]
        session_rows = []
        if punch_ids:
            session_rows = db.session.execute(
                text(
                    "SELECT punch_id, clock_out FROM punch_sessions "
                    "WHERE punch_id IN :punch_ids"
                ).bindparams(bindparam("punch_ids", expanding=True)),
                {"punch_ids": punch_ids},
            ).fetchall()

        by_punch: Dict[int, list] = {}
        for punch_id, clock_out in session_rows:
            by_punch.setdefault(punch_id, []).append(clock_out)

        out: Dict[Tuple[int, date], Optional[datetime]] = {}
        for punch_id, admin_id, punch_date, punch_out in punch_rows:
            day = _as_date(punch_date)
            if not admin_id or day is None:
                continue
            segs = by_punch.get(punch_id) or []
            if segs and any(c is None for c in segs):
                out[(int(admin_id), day)] = None
                continue
            closed = [_as_datetime(c) for c in segs]
            closed = [c for c in closed if c is not None]
            if closed:
                out[(int(admin_id), day)] = max(closed)
            else:
                out[(int(admin_id), day)] = _as_datetime(punch_out)
        return out
    except Exception:
        logger.debug("BIOMETRIC_HR_PUNCH_OUT_LOOKUP_SKIPPED", exc_info=True)
        return {}


def _pin_dates_for_device(device_sn: str, start, end):
    """DB-only helper: (device_user_id, date) pairs that have logs on this device."""
    q = BiometricLog.query.filter(
        *_base_scan_filter(),
        log_tenant_clause(),
        BiometricLog.device_serial_number == device_sn,
    )
    if start:
        q = q.filter(BiometricLog.punch_time >= datetime.combine(start, datetime.min.time()))
    if end:
        q = q.filter(BiometricLog.punch_time <= datetime.combine(end, datetime.max.time()))
    pairs = set()
    for log in q.with_entities(BiometricLog.device_user_id, BiometricLog.punch_time).all():
        pin, pt = log
        if pin and pt:
            pairs.add(((pin or "").strip(), pt.date()))
    return pairs


def _admin_in_tenant(admin_id: int) -> Optional[Admin]:
    q = Admin.query.filter(Admin.id == admin_id)
    clause = admin_tenant_clause(Admin, None)
    if clause is not None:
        q = q.filter(clause)
    return q.first()


def _base_day_query(args, start, end):
    q = BiometricAttendanceDay.query.filter(day_tenant_clause())
    if start:
        q = q.filter(BiometricAttendanceDay.attendance_date >= start)
    if end:
        q = q.filter(BiometricAttendanceDay.attendance_date <= end)
    device_sn = (args.get("device_sn") or "").strip()
    if device_sn:
        pairs = _pin_dates_for_device(device_sn, start, end)
        if not pairs:
            return q.filter(db.false())
        from sqlalchemy import or_, tuple_

        dialect = db.engine.dialect.name
        if dialect == "sqlite":
            conds = [
                db.and_(
                    BiometricAttendanceDay.device_user_id == pin,
                    BiometricAttendanceDay.attendance_date == day,
                )
                for pin, day in pairs
            ]
            q = q.filter(or_(*conds)) if conds else q.filter(db.false())
        else:
            q = q.filter(
                tuple_(
                    BiometricAttendanceDay.device_user_id,
                    BiometricAttendanceDay.attendance_date,
                ).in_(list(pairs))
            )
    return q


# Must match punch_auto_close.BIOMETRIC_OUT_WINDOW_START (not imported: this module
# stays independent of the attendance ORM).
_PUNCH_OUT_FROM = time(18, 0, 0)


def _punch_out_for_day(row: BiometricAttendanceDay, now_ist: datetime) -> Optional[datetime]:
    """Last scan after punch-in, shown only once 18:00 has passed on that date."""
    if row.attendance_date is None or row.last_scan is None:
        return None
    if row.first_scan is not None and row.last_scan <= row.first_scan:
        return None
    if now_ist < datetime.combine(row.attendance_date, _PUNCH_OUT_FROM):
        return None
    return row.last_scan


def _serialize_day_row(
    row: BiometricAttendanceDay,
    admin: Optional[Admin],
    now_ist: Optional[datetime] = None,
) -> dict:
    now_ist = now_ist or datetime.now(IST).replace(tzinfo=None)
    mapped = row.admin_id is not None
    scans = row.total_scans if isinstance(row.total_scans, list) else []
    link = _attendance_label_for_day(
        admin_id=row.admin_id, punch_date=row.attendance_date
    )
    return {
        "admin_id": row.admin_id,
        "emp_id": admin.emp_id if admin else None,
        "employee_name": admin.first_name if admin else None,
        "emp_type": admin.emp_type if admin else None,
        "circle": admin.circle if admin else None,
        "device_user_id": row.device_user_id,
        "date": row.attendance_date.isoformat() if row.attendance_date else None,
        "first_scan": _fmt_dt(row.first_scan),
        "last_scan": _fmt_dt(row.last_scan),
        "punch_out": None,
        "scan_count": _scan_count(row),
        "total_scans": scans,
        "mapped": mapped,
        "attendance_status": link["attendance_status"],
        "attendance_label": link["attendance_label"],
    }


def _summary_rows(args, start, end):
    """Daily summary from biometric_attendance_day (mapped + unmapped)."""
    q = _base_day_query(args, start, end)

    emp_id = (args.get("emp_id") or "").strip()
    emp_type = (args.get("emp_type") or "").strip()
    circle = (args.get("circle") or "").strip()
    admin_id = (args.get("admin_id") or "").strip()
    needs_admin_join = bool(emp_type or circle or emp_id)

    if admin_id:
        try:
            q = q.filter(BiometricAttendanceDay.admin_id == int(admin_id))
        except (ValueError, TypeError):
            pass

    if needs_admin_join:
        q = q.outerjoin(Admin, Admin.id == BiometricAttendanceDay.admin_id)
        if emp_id:
            q = q.filter(
                db.or_(
                    Admin.emp_id == emp_id,
                    BiometricAttendanceDay.device_user_id == emp_id,
                )
            )
        if emp_type:
            q = q.filter(Admin.emp_type == emp_type)
        if circle:
            q = q.filter(Admin.circle == circle)

    rows = q.all()
    admin_ids = {r.admin_id for r in rows if r.admin_id}
    admins = {}
    if admin_ids:
        for a in Admin.query.filter(Admin.id.in_(admin_ids)).all():
            admins[a.id] = a

    kept = []
    for r in rows:
        a = admins.get(r.admin_id) if r.admin_id else None
        if emp_id:
            pin = (r.device_user_id or "").strip()
            mapped_id = (a.emp_id if a else None) or ""
            if emp_id not in (mapped_id, pin):
                continue
        kept.append((r, a))

    punch_outs = _closed_punch_out_map(
        {r.admin_id for r, _a in kept if r.admin_id},
        {r.attendance_date for r, _a in kept if r.admin_id and r.attendance_date},
    )
    out = []
    for r, a in kept:
        payload = _serialize_day_row(r, a)
        if r.admin_id and r.attendance_date:
            payload["punch_out"] = _fmt_dt(
                punch_outs.get((r.admin_id, r.attendance_date))
            )
        out.append(payload)
    return out


def _paginate(items: List[dict], page: int, per_page: int):
    total = len(items)
    total_pages = (total + per_page - 1) // per_page if per_page else 0
    start = (page - 1) * per_page
    rows = items[start : start + per_page]
    return rows, total, page, per_page, total_pages


@biometric_hr_bp.route("/summary", methods=["GET"])
@jwt_required()
@hr_required
def biometric_summary():
    """Daily biometric scan summary (mapped employees + unmapped PINs), paginated."""
    args = request.args
    start, end = _resolve_date_range(args)

    try:
        page = max(1, int(args.get("page", 1)))
    except (ValueError, TypeError):
        page = 1
    try:
        per_page = min(MAX_PER_PAGE, max(1, int(args.get("per_page", DEFAULT_PER_PAGE))))
    except (ValueError, TypeError):
        per_page = DEFAULT_PER_PAGE

    _ensure_day_read_model()
    combined = _summary_rows(args, start, end)
    combined.sort(key=lambda r: (r["date"] or "", r["employee_name"] or r["device_user_id"] or ""), reverse=True)

    rows, total, page, per_page, total_pages = _paginate(combined, page, per_page)

    return jsonify(
        {
            "success": True,
            "rows": rows,
            "total": total,
            "page": page,
            "per_page": per_page,
            "total_pages": total_pages,
        }
    ), 200


def _serialize_scan(log: BiometricLog) -> dict:
    link = _attendance_label_for_scan(log)
    return {
        "id": log.id,
        "punch_time": log.punch_time.strftime("%Y-%m-%d %H:%M:%S") if log.punch_time else None,
        "device_serial_number": log.device_serial_number,
        "device_user_id": log.device_user_id,
        "verification_mode": log.verification_mode,
        "status": log.status,
        "admin_id": log.admin_id,
        "mapped": log.admin_id is not None,
        "punch_session_id": log.punch_session_id,
        "attendance_status": link["attendance_status"],
        "attendance_label": link["attendance_label"],
    }


@biometric_hr_bp.route("/employee/<int:admin_id>/day/<date_str>", methods=["GET"])
@jwt_required()
@hr_required
def biometric_employee_day(admin_id: int, date_str: str):
    """All raw biometric scans for one mapped employee on one calendar day."""
    day = _parse_date(date_str)
    if not day:
        return jsonify({"success": False, "message": "Invalid date. Use YYYY-MM-DD"}), 400

    admin = _admin_in_tenant(admin_id)
    if not admin:
        return jsonify({"success": False, "message": "Employee not found"}), 404

    logs = (
        BiometricLog.query.filter(
            log_tenant_clause(),
            BiometricLog.admin_id == admin_id,
            BiometricLog.punch_time >= datetime.combine(day, datetime.min.time()),
            BiometricLog.punch_time <= datetime.combine(day, datetime.max.time()),
            BiometricLog.punch_time.isnot(None),
            BiometricLog.status.notin_(_INVALID_SCAN_STATUSES),
        )
        .order_by(BiometricLog.punch_time.asc(), BiometricLog.id.asc())
        .all()
    )

    return jsonify(
        {
            "success": True,
            "admin_id": admin_id,
            "emp_id": admin.emp_id,
            "employee_name": admin.first_name,
            "date": day.isoformat(),
            "scans": [_serialize_scan(l) for l in logs],
        }
    ), 200


@biometric_hr_bp.route("/unmapped/<device_user_id>/day/<date_str>", methods=["GET"])
@jwt_required()
@hr_required
def biometric_unmapped_day(device_user_id: str, date_str: str):
    """All raw biometric scans for an unmapped device PIN on one calendar day."""
    day = _parse_date(date_str)
    if not day:
        return jsonify({"success": False, "message": "Invalid date. Use YYYY-MM-DD"}), 400

    logs = (
        BiometricLog.query.filter(
            log_tenant_clause(),
            BiometricLog.admin_id.is_(None),
            BiometricLog.device_user_id == device_user_id,
            BiometricLog.punch_time >= datetime.combine(day, datetime.min.time()),
            BiometricLog.punch_time <= datetime.combine(day, datetime.max.time()),
            BiometricLog.punch_time.isnot(None),
            BiometricLog.status.notin_(_INVALID_SCAN_STATUSES),
        )
        .order_by(BiometricLog.punch_time.asc(), BiometricLog.id.asc())
        .all()
    )

    return jsonify(
        {
            "success": True,
            "admin_id": None,
            "emp_id": None,
            "employee_name": None,
            "device_user_id": device_user_id,
            "date": day.isoformat(),
            "scans": [_serialize_scan(l) for l in logs],
        }
    ), 200


@biometric_hr_bp.route("/devices", methods=["GET"])
@jwt_required()
@hr_required
def biometric_devices():
    """Registered devices + Online/Offline from last_seen_at (DB only; no device I/O)."""
    timeout = device_online_timeout_seconds()
    devices = (
        BiometricDevice.query.filter(device_tenant_clause())
        .order_by(BiometricDevice.serial_number.asc())
        .all()
    )
    payload = []
    for d in devices:
        payload.append(
            {
                "id": d.id,
                "serial_number": d.serial_number,
                "name": d.name,
                "tenant_id": d.tenant_id,
                "is_active": d.is_active,
                "last_seen_at": isoformat_api(d.last_seen_at),
                "last_data_push_at": isoformat_api(getattr(d, "last_data_push_at", None)),
                "online": is_device_online(d),
                "status": "Online" if is_device_online(d) else "Offline",
            }
        )
    from ..tenant_context import DEFAULT_TENANT_ID, get_current_tenant_id

    return jsonify(
        {
            "success": True,
            "online_timeout_seconds": timeout,
            "can_reassign": get_current_tenant_id() == DEFAULT_TENANT_ID,
            "devices": payload,
        }
    ), 200


def _device_payload(device):
    return {
        "id": device.id,
        "serial_number": device.serial_number,
        "tenant_id": device.tenant_id,
    }


@biometric_hr_bp.route("/devices/<int:device_id>", methods=["PATCH"])
@jwt_required()
@hr_required
def assign_biometric_device(device_id):
    """Set which company owns a device. Only the platform company can move one."""
    from ..models.tenant import Tenant
    from ..tenant_context import DEFAULT_TENANT_ID, get_current_tenant_id

    if get_current_tenant_id() != DEFAULT_TENANT_ID:
        return jsonify({"success": False, "message": "Only the platform company can move a device"}), 403
    data = request.get_json(silent=True) or {}
    try:
        target = int(data.get("tenant_id"))
    except (TypeError, ValueError):
        return jsonify({"success": False, "message": "tenant_id is required"}), 400
    device = (
        BiometricDevice.query.filter(device_tenant_clause(), BiometricDevice.id == device_id).first()
    )
    if device is None or db.session.get(Tenant, target) is None:
        return jsonify({"success": False, "message": "Device not found"}), 404
    device.tenant_id = target
    db.session.commit()
    return jsonify({"success": True, "device": _device_payload(device)}), 200


@biometric_hr_bp.route("/devices/claim", methods=["POST"])
@jwt_required()
@hr_required
def claim_biometric_device():
    """Take an unassigned device (no company set) into the caller's company."""
    from ..tenant_context import get_current_tenant_id

    serial = (request.get_json(silent=True) or {}).get("serial_number")
    serial = (serial or "").strip()
    if not serial:
        return jsonify({"success": False, "message": "serial_number is required"}), 400
    device = BiometricDevice.query.filter_by(serial_number=serial).first()
    caller = get_current_tenant_id()
    if device is None or (device.tenant_id not in (None, caller)):
        return jsonify({"success": False, "message": "Device not found"}), 404
    device.tenant_id = caller
    db.session.commit()
    return jsonify({"success": True, "device": _device_payload(device)}), 200


def _time_only(value: Optional[str]) -> str:
    """HH:MM:SS from a datetime string used by the UI first/last scan columns."""
    if not value:
        return ""
    text = str(value).strip()
    if " " in text:
        return text.split(" ", 1)[1][:8]
    if "T" in text:
        return text.split("T", 1)[1][:8]
    return text


@biometric_hr_bp.route("/export", methods=["GET"])
@jwt_required()
@hr_required
def biometric_export():
    """One-sheet Excel of the same summary rows shown in the HR UI."""
    from ..utility import send_excel_file

    args = request.args
    start, end = _resolve_date_range(args)

    _ensure_day_read_model()
    combined = _summary_rows(args, start, end)
    combined.sort(key=lambda r: (r["date"] or "", r["employee_name"] or r["device_user_id"] or ""))

    import io

    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.title = "Attendance"
    ws.append(
        [
            "Employee",
            "Employee ID",
            "Date",
            "First Scan",
            "Last Scan",
            "Punch Out",
            "Total Scans",
            "Status",
        ]
    )
    for r in combined:
        ws.append(
            [
                r["employee_name"] or "Unmapped",
                r["emp_id"] or (r["device_user_id"] or ""),
                r["date"] or "",
                _time_only(r.get("first_scan")),
                _time_only(r.get("last_scan")),
                _time_only(r.get("punch_out")),
                r["scan_count"],
                "Mapped" if r["mapped"] else "Unmapped",
            ]
        )

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    month = (args.get("month") or "").strip()
    day = (args.get("date") or "").strip()
    if day:
        download_name = f"Biometric_Attendance_{day}.xlsx"
    elif month:
        download_name = f"Biometric_Attendance_{month}.xlsx"
    else:
        download_name = "Biometric_Attendance.xlsx"

    return send_excel_file(
        output,
        download_name=download_name,
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
