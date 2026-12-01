from datetime import datetime, timedelta
from .. import db
from ..money import Money


def _default_tenant_id():
    from ..tenant_context import get_current_tenant_id

    return get_current_tenant_id()


class NewsFeed(db.Model):
    __tablename__ = 'news_feeds'

    id = db.Column(db.Integer, primary_key=True)
    tenant_id = db.Column(db.Integer, nullable=True, default=_default_tenant_id, index=True)
    title = db.Column(db.String(255), nullable=False)
    content = db.Column(db.Text, nullable=False)
    file_path = db.Column(db.String(500), nullable=True)
    circle = db.Column(db.String(120), nullable=False)  
    emp_type = db.Column(db.String(120), nullable=False) 
    created_at = db.Column(db.DateTime, default=datetime.now)

    def is_new(self):
        return datetime.now() - self.created_at <= timedelta(days=6)

    def file_url(self):
        if self.file_path:
            from ..secure_file_service import secure_public_url_for_upload

            return secure_public_url_for_upload(self.file_path)
        return None
    


class PaySlip(db.Model):
    __tablename__ = 'payslips'

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('admins.id'), nullable=False)
    month = db.Column(db.String(20), nullable=False)
    year = db.Column(db.String(4), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)

    admin = db.relationship('Admin', back_populates='payslips')


class Form16(db.Model):
    __tablename__ = 'form16'

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(db.Integer, db.ForeignKey('admins.id'), nullable=False)
    financial_year = db.Column(db.String(20), nullable=False)
    file_path = db.Column(db.String(255), nullable=False)
    parsed_gross_salary = db.Column(Money(), nullable=True)
    parsed_tds_deducted = db.Column(Money(), nullable=True)
    parsed_taxable_income = db.Column(Money(), nullable=True)
    parsed_annual_tax = db.Column(Money(), nullable=True)
    data_source = db.Column(db.String(30), nullable=True)
    certificate_type = db.Column(db.String(30), nullable=True)
    part_type = db.Column(db.String(20), nullable=True)
    created_at = db.Column(db.DateTime, default=datetime.now)

    admin = db.relationship('Admin', back_populates='form16_docs')
