from datetime import datetime

from .. import db
from ..datetime_utils import utc_now


def _default_tenant_id():
    from ..tenant_context import get_current_tenant_id

    return get_current_tenant_id()


def _tenant_column():
    return db.Column(db.Integer, nullable=True, default=_default_tenant_id, index=True)


class ITInventoryItem(db.Model):
    __tablename__ = "it_inventory_items"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "inventory_code", name="uq_it_inventory_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    # Units, licenses, quantity assignments and location deployments inherit this tenant.
    tenant_id = _tenant_column()
    inventory_code = db.Column(db.String(30), nullable=False, index=True)
    archived_at = db.Column(db.DateTime, nullable=True)

    name = db.Column(db.String(150), nullable=False, index=True)
    category = db.Column(db.String(40), nullable=False, index=True)  # Hardware/Software/Accessories/Consumables
    inventory_category = db.Column(db.String(60), nullable=False, default="IT Assets", server_default="IT Assets")
    hw_type = db.Column(db.String(40), nullable=True, index=True)
    photos_json = db.Column(db.JSON, nullable=True)
    vendor = db.Column(db.String(150), nullable=True)
    purchase_date = db.Column(db.Date, nullable=True)
    receipts_json = db.Column(db.JSON, nullable=True)
    location = db.Column(db.String(120), nullable=True)
    notes = db.Column(db.String(500), nullable=True)

    total_quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    available_quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    assigned_quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    not_working_quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    repair_quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")

    created_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    created_by_admin = db.relationship("Admin", backref=db.backref("it_inventory_items_created", lazy="dynamic"))
    asset_units = db.relationship("ITAssetUnit", back_populates="inventory_item", cascade="all, delete-orphan")
    software_licenses = db.relationship("ITSoftwareLicense", back_populates="inventory_item", cascade="all, delete-orphan")


class ITAssetUnit(db.Model):
    __tablename__ = "it_asset_units"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "unit_code", name="uq_it_unit_tenant_code"),
        db.UniqueConstraint("tenant_id", "asset_tag", name="uq_it_unit_tenant_tag"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    unit_code = db.Column(db.String(60), nullable=False, index=True)  # maps old assetId / serial identity

    inventory_item_id = db.Column(db.Integer, db.ForeignKey("it_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    asset_name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(40), nullable=False, default="Hardware", server_default="Hardware")
    hw_type = db.Column(db.String(40), nullable=True)

    brand = db.Column(db.String(100), nullable=True)
    make = db.Column(db.String(100), nullable=True)
    model = db.Column(db.String(100), nullable=True)
    serial_number = db.Column(db.String(120), nullable=True, index=True)
    device_type = db.Column(db.String(40), nullable=True, index=True)
    imei1 = db.Column(db.String(25), nullable=True)
    imei2 = db.Column(db.String(25), nullable=True)
    project_code = db.Column(db.String(120), nullable=True)  # shown as Project name
    project_ref_code = db.Column(db.String(120), nullable=True)  # shown as Project code
    device_location = db.Column(db.String(200), nullable=True)

    status = db.Column(db.String(30), nullable=False, default="available", server_default="available", index=True)
    # Inventory projection only: IT marks hardware eligible for Day-use Assets.
    is_daily_pool = db.Column(db.Boolean, nullable=False, default=False, server_default="0", index=True)
    assigned_to_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    assigned_at = db.Column(db.DateTime, nullable=True)
    asset_tag = db.Column(db.String(80), nullable=True, index=True)

    # P3 dual-write (populated when itam_lifecycle_v1 ON). Legacy `status` remains source for old filters.
    lifecycle_status = db.Column(db.String(40), nullable=True, index=True)
    custody_type = db.Column(db.String(20), nullable=True, index=True)
    custody_json = db.Column(db.JSON, nullable=True)

    exported_to = db.Column(db.String(150), nullable=True)
    exported_at = db.Column(db.DateTime, nullable=True)
    repair_date = db.Column(db.DateTime, nullable=True)

    photos_json = db.Column(db.JSON, nullable=True)
    assignment_photos_json = db.Column(db.JSON, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    inventory_item = db.relationship("ITInventoryItem", back_populates="asset_units")
    assigned_to_admin = db.relationship("Admin", backref=db.backref("it_asset_units_assigned", lazy="dynamic"))
    assignments = db.relationship("ITAssetAssignment", back_populates="asset_unit", cascade="all, delete-orphan")
    parcel_export_items = db.relationship("ITParcelExportItem", back_populates="asset_unit")


class ITDeviceType(db.Model):
    __tablename__ = "it_device_types"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "name", name="uq_it_device_type_tenant_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    name = db.Column(db.String(40), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)


class ITSoftwareLicense(db.Model):
    __tablename__ = "it_software_licenses"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "license_code", name="uq_it_license_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    license_code = db.Column(db.String(80), nullable=False, index=True)

    inventory_item_id = db.Column(db.Integer, db.ForeignKey("it_inventory_items.id", ondelete="CASCADE"), nullable=False, index=True)
    name = db.Column(db.String(150), nullable=False, index=True)

    subscription_start = db.Column(db.Date, nullable=True)
    subscription_end = db.Column(db.Date, nullable=True)

    status = db.Column(db.String(30), nullable=False, default="available", server_default="available", index=True)
    assigned_to_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    assigned_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    inventory_item = db.relationship("ITInventoryItem", back_populates="software_licenses")
    assigned_to_admin = db.relationship("Admin", backref=db.backref("it_software_licenses_assigned", lazy="dynamic"))
    assignments = db.relationship("ITAssetAssignment", back_populates="software_license", cascade="all, delete-orphan")


class ITInventoryQuantityAssignment(db.Model):
    __tablename__ = "it_inventory_quantity_assignments"

    id = db.Column(db.Integer, primary_key=True)
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey("it_inventory_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    assigned_to_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False, index=True)
    quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    inventory_item = db.relationship("ITInventoryItem", backref=db.backref("quantity_assignments", lazy="dynamic"))
    assigned_to_admin = db.relationship(
        "Admin",
        foreign_keys=[assigned_to_admin_id],
        backref=db.backref("it_inventory_quantity_assignments", lazy="dynamic"),
    )


class ITOfficeStockDeployment(db.Model):
    """Qty stock or single unit (vehicle/equipment) issued to a location — not IT employee assign."""

    __tablename__ = "it_office_stock_deployments"

    id = db.Column(db.Integer, primary_key=True)
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey("it_inventory_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    inventory_category = db.Column(
        db.String(60),
        nullable=False,
        default="Fixed Assets",
        server_default="Fixed Assets",
        index=True,
    )
    asset_unit_id = db.Column(
        db.Integer,
        db.ForeignKey("it_asset_units.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    quantity = db.Column(db.Integer, nullable=False, default=0, server_default="0")
    deployment_location = db.Column(db.String(200), nullable=False)
    custodian_name = db.Column(db.String(150), nullable=True)
    custodian_emp_id = db.Column(db.String(40), nullable=True)
    notes = db.Column(db.String(500), nullable=True)
    created_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    inventory_item = db.relationship(
        "ITInventoryItem",
        backref=db.backref("stock_deployments", lazy="dynamic"),
    )
    asset_unit = db.relationship(
        "ITAssetUnit",
        backref=db.backref("location_deployments", lazy="dynamic"),
    )
    created_by_admin = db.relationship(
        "Admin",
        foreign_keys=[created_by_admin_id],
        backref=db.backref("it_office_stock_deployments_created", lazy="dynamic"),
    )


class ITAssetAssignment(db.Model):
    __tablename__ = "it_asset_assignments"

    id = db.Column(db.Integer, primary_key=True)

    assignment_type = db.Column(db.String(20), nullable=False, default="assign", server_default="assign")  # assign/unassign/return
    assigned_to_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False, index=True)
    assigned_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)

    asset_unit_id = db.Column(db.Integer, db.ForeignKey("it_asset_units.id"), nullable=True, index=True)
    software_license_id = db.Column(db.Integer, db.ForeignKey("it_software_licenses.id"), nullable=True, index=True)

    notes = db.Column(db.Text, nullable=True)
    assigned_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    unassigned_at = db.Column(db.DateTime, nullable=True)

    assigned_to_admin = db.relationship("Admin", foreign_keys=[assigned_to_admin_id], backref=db.backref("it_assignments_received", lazy="dynamic"))
    assigned_by_admin = db.relationship("Admin", foreign_keys=[assigned_by_admin_id], backref=db.backref("it_assignments_created", lazy="dynamic"))
    asset_unit = db.relationship("ITAssetUnit", back_populates="assignments")
    software_license = db.relationship("ITSoftwareLicense", back_populates="assignments")


class ITSupportTicket(db.Model):
    __tablename__ = "it_support_tickets"

    id = db.Column(db.Integer, primary_key=True)
    ticket_code = db.Column(db.String(40), unique=True, nullable=False, index=True)

    requester_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False, index=True)
    assignee_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)

    title = db.Column(db.String(200), nullable=False)
    description = db.Column(db.Text, nullable=False)
    priority = db.Column(db.String(20), nullable=True, default="medium", server_default="medium")
    status = db.Column(db.String(20), nullable=False, default="pending", server_default="pending", index=True)
    resolved_at = db.Column(db.DateTime, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    requester_admin = db.relationship("Admin", foreign_keys=[requester_admin_id], backref=db.backref("it_tickets_requested", lazy="dynamic"))
    assignee_admin = db.relationship("Admin", foreign_keys=[assignee_admin_id], backref=db.backref("it_tickets_assigned", lazy="dynamic"))


class ITRemovedAsset(db.Model):
    __tablename__ = "it_removed_assets"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "removed_code", name="uq_it_removed_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    removed_code = db.Column(db.String(60), unique=True, nullable=False, index=True)

    asset_unit_id = db.Column(db.Integer, db.ForeignKey("it_asset_units.id"), nullable=True, index=True)
    inventory_item_id = db.Column(db.Integer, db.ForeignKey("it_inventory_items.id"), nullable=True, index=True)

    owner_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    removed_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)

    name = db.Column(db.String(150), nullable=False)
    category = db.Column(db.String(40), nullable=True)
    reason = db.Column(db.Text, nullable=True)
    photos_json = db.Column(db.JSON, nullable=True)

    removed_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)

    asset_unit = db.relationship("ITAssetUnit", backref=db.backref("removed_records", lazy="dynamic"))
    inventory_item = db.relationship("ITInventoryItem", backref=db.backref("removed_records", lazy="dynamic"))
    owner_admin = db.relationship("Admin", foreign_keys=[owner_admin_id], backref=db.backref("it_assets_removed_from_owner", lazy="dynamic"))
    removed_by_admin = db.relationship("Admin", foreign_keys=[removed_by_admin_id], backref=db.backref("it_assets_removed_by_admin", lazy="dynamic"))


class ITDeletedAssetLog(db.Model):
    __tablename__ = "it_deleted_asset_logs"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "delete_code", name="uq_it_deleted_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    delete_code = db.Column(db.String(60), nullable=False, index=True)

    asset_unit_id = db.Column(db.Integer, db.ForeignKey("it_asset_units.id"), nullable=True, index=True)
    inventory_item_id = db.Column(db.Integer, db.ForeignKey("it_inventory_items.id"), nullable=True, index=True)
    deleted_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    deleted_by_name = db.Column(db.String(120), nullable=True)

    asset_name = db.Column(db.String(150), nullable=True)
    category = db.Column(db.String(40), nullable=True)
    serial_number = db.Column(db.String(120), nullable=True)
    reason = db.Column(db.Text, nullable=True)

    deleted_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)

    asset_unit = db.relationship("ITAssetUnit", backref=db.backref("delete_logs", lazy="dynamic"))
    inventory_item = db.relationship("ITInventoryItem", backref=db.backref("delete_logs", lazy="dynamic"))
    deleted_by_admin = db.relationship("Admin", backref=db.backref("it_deleted_asset_logs", lazy="dynamic"))


class ITParcelExport(db.Model):
    __tablename__ = "it_parcel_exports"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "export_code", name="uq_it_export_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    export_code = db.Column(db.String(60), nullable=False, index=True)

    destination = db.Column(db.String(180), nullable=False)
    id_no = db.Column(db.String(80), nullable=True, index=True)
    exported_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    # Free-text who processed the export (no admin link required for parcel tracking)
    exported_by_name = db.Column(db.String(120), nullable=True)

    exported_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)
    parcel_photos_json = db.Column(db.JSON, nullable=True)
    inventory_category = db.Column(db.String(80), nullable=True, index=True)

    exported_by_admin = db.relationship("Admin", backref=db.backref("it_parcel_exports_created", lazy="dynamic"))
    items = db.relationship("ITParcelExportItem", back_populates="parcel_export", cascade="all, delete-orphan")


class ITParcelExportItem(db.Model):
    __tablename__ = "it_parcel_export_items"

    id = db.Column(db.Integer, primary_key=True)
    parcel_export_id = db.Column(db.Integer, db.ForeignKey("it_parcel_exports.id", ondelete="CASCADE"), nullable=False, index=True)

    asset_unit_id = db.Column(db.Integer, db.ForeignKey("it_asset_units.id"), nullable=True, index=True)
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey("it_inventory_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    asset_name = db.Column(db.String(150), nullable=False)
    serial_number = db.Column(db.String(120), nullable=True, index=True)
    brand = db.Column(db.String(100), nullable=True)
    make = db.Column(db.String(100), nullable=True)
    model = db.Column(db.String(100), nullable=True)
    individual_photo_json = db.Column(db.JSON, nullable=True)

    parcel_export = db.relationship("ITParcelExport", back_populates="items")
    asset_unit = db.relationship("ITAssetUnit", back_populates="parcel_export_items")
    inventory_item = db.relationship("ITInventoryItem", foreign_keys=[inventory_item_id])


class ITParcelImport(db.Model):
    __tablename__ = "it_parcel_imports"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "import_code", name="uq_it_import_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    import_code = db.Column(db.String(60), nullable=False, index=True)

    source = db.Column(db.String(180), nullable=False)
    asset_name = db.Column(db.String(150), nullable=False)
    count = db.Column(db.Integer, nullable=False, default=1, server_default="1")
    id_no = db.Column(db.String(80), nullable=True, index=True)

    received_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    # Free-text who received the shipment (no admin link required for parcel tracking)
    received_by_name = db.Column(db.String(120), nullable=True)
    received_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)
    photos_json = db.Column(db.JSON, nullable=True)

    received_by_admin = db.relationship("Admin", backref=db.backref("it_parcel_imports_received", lazy="dynamic"))


class ITRepairBill(db.Model):
    __tablename__ = "it_repair_bills"

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    engineer_name = db.Column(db.String(160), nullable=True)
    laptop_code = db.Column(db.String(80), nullable=True, index=True)
    issue_type = db.Column(db.String(120), nullable=True)
    date_of_repairing = db.Column(db.Date, nullable=True, index=True)
    amount_status = db.Column(db.String(40), nullable=True)
    working_status = db.Column(db.String(40), nullable=True)
    bill_amount = db.Column(db.Numeric(12, 2), nullable=True)
    repair_count = db.Column(db.Integer, nullable=True)
    remarks = db.Column(db.Text, nullable=True)
    file_key = db.Column(db.String(400), nullable=True)
    file_name = db.Column(db.String(220), nullable=True)
    created_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)


class ITAssetReturnRequest(db.Model):
    __tablename__ = "it_asset_return_requests"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "request_code", name="uq_it_return_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    request_code = db.Column(db.String(60), nullable=False, index=True)
    # NULL identifies pre-upgrade returns whose destination was chosen by the employee.
    request_type = db.Column(db.String(16))
    mail_warning = db.Column(db.String(200))
    original_label = db.Column(db.String(600))
    replacement_label = db.Column(db.String(600))
    # Historical identity, retained even when the replacement is later retired.
    replacement_unit_id = db.Column(db.Integer)
    condition_grade = db.Column(db.String(16))

    requester_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=False, index=True)
    requester_emp_id = db.Column(db.String(30), nullable=True, index=True)

    asset_unit_id = db.Column(db.Integer, db.ForeignKey("it_asset_units.id"), nullable=True, index=True)
    software_license_id = db.Column(db.Integer, db.ForeignKey("it_software_licenses.id"), nullable=True, index=True)
    inventory_item_id = db.Column(db.Integer, db.ForeignKey("it_inventory_items.id"), nullable=True, index=True)
    quantity = db.Column(db.Integer, nullable=False, default=1, server_default="1")

    asset_name = db.Column(db.String(150), nullable=True)
    category = db.Column(db.String(40), nullable=True)
    reason = db.Column(db.Text, nullable=False)
    return_destination = db.Column(
        db.String(30), nullable=False, default="available", server_default="available"
    )
    photos_json = db.Column(db.JSON, nullable=True)

    status = db.Column(db.String(20), nullable=False, default="pending", server_default="pending", index=True)
    approved_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    approved_at = db.Column(db.DateTime, nullable=True)
    receipt_confirmed_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    receipt_confirmed_at = db.Column(db.DateTime, nullable=True)
    rejection_reason = db.Column(db.Text, nullable=True)

    created_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)
    updated_at = db.Column(db.DateTime, nullable=False, default=utc_now, onupdate=utc_now)

    requester_admin = db.relationship("Admin", foreign_keys=[requester_admin_id], backref=db.backref("it_return_requests_created", lazy="dynamic"))
    approved_by_admin = db.relationship("Admin", foreign_keys=[approved_by_admin_id], backref=db.backref("it_return_requests_approved", lazy="dynamic"))
    receipt_confirmed_by_admin = db.relationship("Admin", foreign_keys=[receipt_confirmed_by_admin_id], backref=db.backref("it_return_requests_completed", lazy="dynamic"))

    asset_unit = db.relationship("ITAssetUnit", backref=db.backref("return_requests", lazy="dynamic"))
    software_license = db.relationship("ITSoftwareLicense", backref=db.backref("return_requests", lazy="dynamic"))
    inventory_item = db.relationship("ITInventoryItem", backref=db.backref("return_requests", lazy="dynamic"))


class ITReturnMail(db.Model):
    __tablename__ = "it_return_mail"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "request_id", "event", "recipient", name="uq_it_return_delivery"),
    )
    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    request_id = db.Column(db.Integer, nullable=False, index=True)
    event = db.Column(db.String(24), nullable=False)
    recipient = db.Column(db.String(254), nullable=False)
    subject = db.Column(db.String(500), nullable=False)
    body = db.Column(db.Text, nullable=False)
    attempts = db.Column(db.Integer, nullable=False, default=0)
    next_attempt = db.Column(db.DateTime, index=True, default=utc_now)
    sent_at = db.Column(db.DateTime)


class ITAssetCustody(db.Model):
    """
    Open / closed custody records (P3).

    Invariant: at most one open row per asset_unit_id (or software_license_id).
    """

    __tablename__ = "it_asset_custodies"

    id = db.Column(db.Integer, primary_key=True)
    asset_unit_id = db.Column(
        db.Integer, db.ForeignKey("it_asset_units.id", ondelete="CASCADE"), nullable=True, index=True
    )
    software_license_id = db.Column(
        db.Integer,
        db.ForeignKey("it_software_licenses.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    custody_type = db.Column(db.String(20), nullable=False, default="NONE", server_default="NONE", index=True)
    holder_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    location = db.Column(db.String(200), nullable=True)
    vendor_name = db.Column(db.String(150), nullable=True)
    custody_json = db.Column(db.JSON, nullable=True)
    is_open = db.Column(db.Boolean, nullable=False, default=True, server_default="1", index=True)
    opened_at = db.Column(db.DateTime, nullable=False, default=utc_now)
    closed_at = db.Column(db.DateTime, nullable=True)
    opened_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True)

    asset_unit = db.relationship(
        "ITAssetUnit", backref=db.backref("custody_records", lazy="dynamic")
    )
    software_license = db.relationship(
        "ITSoftwareLicense", backref=db.backref("custody_records", lazy="dynamic")
    )
    holder_admin = db.relationship(
        "Admin",
        foreign_keys=[holder_admin_id],
        backref=db.backref("it_asset_custodies_held", lazy="dynamic"),
    )


class ITAssetTransition(db.Model):
    """
    Append-only lifecycle / remark history (schema frozen in P0).

    Writes begin in P1 when itam_transitions_v1 is enabled. P0 only registers the table.
    """

    __tablename__ = "it_asset_transitions"
    __table_args__ = (
        db.UniqueConstraint("tenant_id", "transition_code", name="uq_it_transition_tenant_code"),
    )

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = _tenant_column()
    transition_code = db.Column(db.String(40), nullable=False, index=True)

    asset_unit_id = db.Column(
        db.Integer, db.ForeignKey("it_asset_units.id", ondelete="SET NULL"), nullable=True, index=True
    )
    software_license_id = db.Column(
        db.Integer,
        db.ForeignKey("it_software_licenses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey("it_inventory_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    action_code = db.Column(db.String(32), nullable=False, index=True)
    from_status = db.Column(db.String(40), nullable=True)
    to_status = db.Column(db.String(40), nullable=True)
    from_custody_json = db.Column(db.JSON, nullable=True)
    to_custody_json = db.Column(db.JSON, nullable=True)

    remark = db.Column(db.Text, nullable=False)
    reason_code = db.Column(db.String(60), nullable=True)
    condition_grade = db.Column(db.String(10), nullable=True)

    actor_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    related_json = db.Column(db.JSON, nullable=True)
    attachments_json = db.Column(db.JSON, nullable=True)
    inventory_category = db.Column(db.String(60), nullable=True, index=True)

    occurred_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now)

    asset_unit = db.relationship(
        "ITAssetUnit", backref=db.backref("transitions", lazy="dynamic")
    )
    software_license = db.relationship(
        "ITSoftwareLicense", backref=db.backref("transitions", lazy="dynamic")
    )
    inventory_item = db.relationship(
        "ITInventoryItem", backref=db.backref("transitions", lazy="dynamic")
    )
    actor_admin = db.relationship(
        "Admin",
        foreign_keys=[actor_admin_id],
        backref=db.backref("it_asset_transitions_acted", lazy="dynamic"),
    )


class ITAssetReview(db.Model):
    """Append-only device review log. Does not change status, qty, or lifecycle."""

    __tablename__ = "it_asset_reviews"

    id = db.Column(db.Integer, primary_key=True)
    asset_unit_id = db.Column(
        db.Integer,
        db.ForeignKey("it_asset_units.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    inventory_item_id = db.Column(
        db.Integer,
        db.ForeignKey("it_inventory_items.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    review_text = db.Column(db.Text, nullable=False)
    condition_grade = db.Column(db.String(10), nullable=True)
    created_by_admin_id = db.Column(db.Integer, db.ForeignKey("admins.id"), nullable=True, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utc_now, index=True)

    asset_unit = db.relationship(
        "ITAssetUnit",
        backref=db.backref("reviews", lazy="dynamic"),
    )
    inventory_item = db.relationship(
        "ITInventoryItem",
        backref=db.backref("reviews", lazy="dynamic"),
    )
    created_by_admin = db.relationship(
        "Admin",
        foreign_keys=[created_by_admin_id],
        backref=db.backref("it_asset_reviews_created", lazy="dynamic"),
    )

