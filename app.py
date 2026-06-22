import os
import csv
import io
from datetime import datetime
from functools import wraps
from flask import (Flask, render_template, request, redirect, url_for,
                   session, flash, make_response, abort)
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

app = Flask(__name__)
app.config['SECRET_KEY'] = 'inventory-check-secret-key-2026'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(BASE_DIR, 'inventory.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)


ROLE_KEEPER = 'keeper'
ROLE_SUPERVISOR = 'supervisor'

STATUS_DRAFT = 'draft'
STATUS_PENDING = 'pending'
STATUS_CONFIRMED = 'confirmed'
STATUS_RETURNED = 'returned'

STATUS_LABELS = {
    STATUS_DRAFT: '草稿',
    STATUS_PENDING: '待复核',
    STATUS_CONFIRMED: '已确认',
    STATUS_RETURNED: '已退回',
}

DIFF_NORMAL = 'normal'
DIFF_SURPLUS = 'surplus'
DIFF_LOSS = 'loss'
DIFF_HIGH = 'high'

USERS = {
    'keeper': {'password': '123456', 'role': ROLE_KEEPER, 'name': '仓管员小李'},
    'supervisor': {'password': '123456', 'role': ROLE_SUPERVISOR, 'name': '主管老王'},
}


class Batch(db.Model):
    __tablename__ = 'batches'
    id = db.Column(db.Integer, primary_key=True)
    batch_no = db.Column(db.String(50), unique=True, nullable=False)
    product_code = db.Column(db.String(50), nullable=False)
    product_name = db.Column(db.String(100), nullable=False)
    location = db.Column(db.String(50), nullable=False)
    book_qty = db.Column(db.Integer, nullable=False, default=0)
    unit = db.Column(db.String(20), default='件')
    created_at = db.Column(db.DateTime, default=datetime.now)
    remark = db.Column(db.String(200), default='')

    check_items = db.relationship('CheckItem', backref='batch', lazy=True)


class CheckOrder(db.Model):
    __tablename__ = 'check_orders'
    id = db.Column(db.Integer, primary_key=True)
    order_no = db.Column(db.String(50), unique=True, nullable=False)
    status = db.Column(db.String(20), nullable=False, default=STATUS_DRAFT)
    keeper_name = db.Column(db.String(50), nullable=False)
    supervisor_name = db.Column(db.String(50), default='')
    created_at = db.Column(db.DateTime, default=datetime.now)
    updated_at = db.Column(db.DateTime, default=datetime.now, onupdate=datetime.now)
    supervisor_remark = db.Column(db.String(500), default='')

    items = db.relationship('CheckItem', backref='order', lazy=True, cascade='all, delete-orphan')
    adjustments = db.relationship('Adjustment', backref='order', lazy=True, cascade='all, delete-orphan')


class CheckItem(db.Model):
    __tablename__ = 'check_items'
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('check_orders.id'), nullable=False)
    batch_id = db.Column(db.Integer, db.ForeignKey('batches.id'), nullable=False)
    book_qty = db.Column(db.Integer, nullable=False)
    actual_qty = db.Column(db.Integer)
    diff_reason = db.Column(db.String(500), default='')
    supervisor_opinion = db.Column(db.String(500), default='')
    recount_required = db.Column(db.Boolean, default=False)
    recount_initiated = db.Column(db.Boolean, default=False)

    recount_item_rel = db.relationship('ReCountItem', back_populates='check_item_rel', uselist=False, cascade='all, delete-orphan')

    @property
    def recount_item(self):
        return self.recount_item_rel

    @property
    def diff_qty(self):
        if self.actual_qty is None:
            return None
        return self.actual_qty - self.book_qty

    @property
    def diff_status(self):
        if self.actual_qty is None or self.book_qty == 0:
            if self.actual_qty is None:
                return DIFF_NORMAL
            diff_pct = abs(self.actual_qty - self.book_qty)
        else:
            diff_pct = abs(self.actual_qty - self.book_qty) / self.book_qty
        if self.diff_qty is None:
            return DIFF_NORMAL
        if diff_pct >= 0.2 and abs(self.diff_qty) >= 1:
            return DIFF_HIGH
        if self.diff_qty > 0:
            return DIFF_SURPLUS
        if self.diff_qty < 0:
            return DIFF_LOSS
        return DIFF_NORMAL


class Adjustment(db.Model):
    __tablename__ = 'adjustments'
    id = db.Column(db.Integer, primary_key=True)
    order_id = db.Column(db.Integer, db.ForeignKey('check_orders.id'), nullable=False)
    batch_id = db.Column(db.Integer, db.ForeignKey('batches.id'), nullable=False)
    before_qty = db.Column(db.Integer, nullable=False)
    adjust_qty = db.Column(db.Integer, nullable=False)
    after_qty = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.now)
    reason = db.Column(db.String(500), default='')

    batch_rel = db.relationship('Batch', backref='adjustments')


class FreezeRecord(db.Model):
    __tablename__ = 'freeze_records'
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey('batches.id'), nullable=True)
    location = db.Column(db.String(50), nullable=True)
    frozen = db.Column(db.Boolean, default=True, nullable=False)
    frozen_by = db.Column(db.String(50), nullable=False)
    frozen_at = db.Column(db.DateTime, default=datetime.now, nullable=False)
    unfrozen_by = db.Column(db.String(50))
    unfrozen_at = db.Column(db.DateTime)
    remark = db.Column(db.String(500), default='')

    batch = db.relationship('Batch', backref='freeze_records')

    @property
    def target_label(self):
        if self.batch_id:
            return f'批次 {self.batch.batch_no}' if self.batch else f'批次ID {self.batch_id}'
        if self.location:
            return f'仓位 {self.location}'
        return '未知'

    @staticmethod
    def is_batch_frozen(batch_id):
        if not batch_id:
            return False
        batch = Batch.query.get(batch_id)
        if not batch:
            return False
        return FreezeRecord.query.filter(
            db.or_(
                db.and_(FreezeRecord.batch_id == batch_id, FreezeRecord.frozen == True),
                db.and_(FreezeRecord.location == batch.location, FreezeRecord.frozen == True)
            )
        ).first() is not None

    @staticmethod
    def is_location_frozen(location):
        if not location:
            return False
        return FreezeRecord.query.filter_by(location=location, frozen=True).first() is not None


class ReCountItem(db.Model):
    __tablename__ = 'recount_items'
    id = db.Column(db.Integer, primary_key=True)
    check_item_id = db.Column(db.Integer, db.ForeignKey('check_items.id'), nullable=False)
    order_id = db.Column(db.Integer, db.ForeignKey('check_orders.id'), nullable=False)
    batch_id = db.Column(db.Integer, db.ForeignKey('batches.id'), nullable=False)
    book_qty = db.Column(db.Integer, nullable=False)
    actual_qty = db.Column(db.Integer)
    diff_reason = db.Column(db.String(500), default='')
    recounted_by = db.Column(db.String(50))
    recounted_at = db.Column(db.DateTime)
    supervisor_opinion = db.Column(db.String(500), default='')

    check_item_rel = db.relationship('CheckItem', back_populates='recount_item_rel')
    batch_rel = db.relationship('Batch')

    @property
    def diff_qty(self):
        if self.actual_qty is None:
            return None
        return self.actual_qty - self.book_qty


def login_required(role=None):
    def decorator(f):
        @wraps(f)
        def decorated(*args, **kwargs):
            if 'username' not in session:
                return redirect(url_for('login'))
            if role and session.get('role') != role:
                abort(403)
            return f(*args, **kwargs)
        return decorated
    return decorator


def generate_order_no():
    prefix = 'PD' + datetime.now().strftime('%Y%m%d%H%M%S')
    last = CheckOrder.query.order_by(CheckOrder.id.desc()).first()
    suffix = str((last.id + 1) if last else 1).zfill(3)
    return prefix + suffix


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '').strip()
        user = USERS.get(username)
        if user and user['password'] == password:
            session['username'] = username
            session['role'] = user['role']
            session['name'] = user['name']
            flash('登录成功，欢迎 ' + user['name'], 'success')
            return redirect(url_for('index'))
        flash('用户名或密码错误', 'danger')
    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('已退出登录', 'info')
    return redirect(url_for('login'))


@app.route('/')
def index():
    if 'username' not in session:
        return redirect(url_for('login'))
    role = session.get('role')
    if role == ROLE_SUPERVISOR:
        pending_count = CheckOrder.query.filter_by(status=STATUS_PENDING).count()
        pending_items = CheckItem.query.join(CheckOrder).filter(
            CheckOrder.status == STATUS_PENDING
        ).all()
        high_diff_count = 0
        recount_pending_count = 0
        for it in pending_items:
            if it.diff_status == DIFF_HIGH:
                high_diff_count += 1
            if it.recount_required and (not it.recount_item or it.recount_item.actual_qty is None):
                recount_pending_count += 1
        frozen_count = FreezeRecord.query.filter_by(frozen=True).count()
        recent_orders = CheckOrder.query.order_by(CheckOrder.created_at.desc()).limit(10).all()
        return render_template('supervisor_index.html',
                               pending_count=pending_count,
                               high_diff_count=high_diff_count,
                               recount_pending_count=recount_pending_count,
                               frozen_count=frozen_count,
                               recent_orders=recent_orders,
                               STATUS_LABELS=STATUS_LABELS)
    else:
        my_orders = CheckOrder.query.filter_by(
            keeper_name=session['name']
        ).order_by(CheckOrder.created_at.desc()).limit(10).all()
        batch_count = Batch.query.count()
        return render_template('keeper_index.html',
                               my_orders=my_orders,
                               batch_count=batch_count,
                               STATUS_LABELS=STATUS_LABELS)


@app.route('/batches')
@login_required()
def list_batches():
    keyword = request.args.get('keyword', '').strip()
    location = request.args.get('location', '').strip()
    q = Batch.query
    if keyword:
        q = q.filter(db.or_(Batch.product_code.contains(keyword),
                            Batch.product_name.contains(keyword),
                            Batch.batch_no.contains(keyword)))
    if location:
        q = q.filter(Batch.location == location)
    batches = q.order_by(Batch.created_at.desc()).all()
    locations = [r[0] for r in db.session.query(Batch.location).distinct().all()]
    frozen_batch_ids = set()
    frozen_locations = set()
    for fr in FreezeRecord.query.filter_by(frozen=True).all():
        if fr.batch_id:
            frozen_batch_ids.add(fr.batch_id)
        if fr.location:
            frozen_locations.add(fr.location)
    return render_template('batches.html', batches=batches,
                           keyword=keyword, location=location, locations=locations,
                           frozen_batch_ids=frozen_batch_ids, frozen_locations=frozen_locations)


@app.route('/batches/new', methods=['GET', 'POST'])
@login_required(ROLE_KEEPER)
def new_batch():
    if request.method == 'POST':
        batch_no = request.form.get('batch_no', '').strip()
        product_code = request.form.get('product_code', '').strip()
        product_name = request.form.get('product_name', '').strip()
        location = request.form.get('location', '').strip()
        book_qty_str = request.form.get('book_qty', '').strip()
        unit = request.form.get('unit', '件').strip()
        remark = request.form.get('remark', '').strip()

        errors = []
        if not batch_no:
            errors.append('批次号不能为空')
        elif Batch.query.filter_by(batch_no=batch_no).first():
            errors.append('批次号已存在')
        if not product_code:
            errors.append('商品编码不能为空')
        if not product_name:
            errors.append('商品名称不能为空')
        if not location:
            errors.append('仓位不能为空')
        if FreezeRecord.is_location_frozen(location):
            errors.append(f'仓位 {location} 已冻结，不能登记新批次，请先联系主管解冻')
        try:
            book_qty = int(book_qty_str)
            if book_qty < 0:
                errors.append('账面数量不能为负数')
        except (ValueError, TypeError):
            errors.append('账面数量必须是有效的整数')
            book_qty = 0

        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('batch_form.html', form=request.form)

        batch = Batch(
            batch_no=batch_no, product_code=product_code, product_name=product_name,
            location=location, book_qty=book_qty, unit=unit, remark=remark
        )
        db.session.add(batch)
        db.session.commit()
        flash('批次登记成功', 'success')
        return redirect(url_for('list_batches'))
    return render_template('batch_form.html', form={})


@app.route('/batches/<int:batch_id>/edit', methods=['GET', 'POST'])
@login_required(ROLE_KEEPER)
def edit_batch(batch_id):
    batch = Batch.query.get_or_404(batch_id)
    is_frozen = FreezeRecord.is_batch_frozen(batch_id)

    if request.method == 'POST':
        book_qty_str = request.form.get('book_qty', '').strip()
        remark = request.form.get('remark', '').strip()
        location = request.form.get('location', '').strip()
        errors = []

        try:
            book_qty = int(book_qty_str)
            if book_qty < 0:
                errors.append('账面数量不能为负数')
        except (ValueError, TypeError):
            errors.append('账面数量必须是有效的整数')
            book_qty = batch.book_qty

        if is_frozen and book_qty != batch.book_qty:
            errors.append(f'批次 {batch.batch_no} 已冻结，不能修改账面库存。如需修改，请先联系主管解冻。')
        if FreezeRecord.is_location_frozen(location) and location != batch.location:
            errors.append(f'仓位 {location} 已冻结，不能将批次移至该冻结仓位')

        if errors:
            for e in errors:
                flash(e, 'danger')
            form_data = {
                'batch_no': batch.batch_no,
                'product_code': batch.product_code,
                'product_name': batch.product_name,
                'location': location,
                'book_qty': book_qty_str,
                'unit': batch.unit,
                'remark': remark,
            }
            return render_template('batch_form.html', form=form_data, batch=batch, is_frozen=is_frozen, editing=True)

        if not is_frozen:
            batch.book_qty = book_qty
        batch.remark = remark
        if not FreezeRecord.is_location_frozen(location):
            batch.location = location
        db.session.commit()
        flash('批次信息已更新', 'success')
        return redirect(url_for('list_batches'))

    form_data = {
        'batch_no': batch.batch_no,
        'product_code': batch.product_code,
        'product_name': batch.product_name,
        'location': batch.location,
        'book_qty': str(batch.book_qty),
        'unit': batch.unit,
        'remark': batch.remark or '',
    }
    return render_template('batch_form.html', form=form_data, batch=batch, is_frozen=is_frozen, editing=True)


@app.route('/orders')
@login_required()
def list_orders():
    status = request.args.get('status', '').strip()
    location = request.args.get('location', '').strip()
    product = request.args.get('product', '').strip()
    diff_status = request.args.get('diff_status', '').strip()

    q = CheckOrder.query
    if status:
        q = q.filter(CheckOrder.status == status)
    if location or product or diff_status:
        q = q.join(CheckItem).join(Batch)
        if location:
            q = q.filter(Batch.location == location)
        if product:
            q = q.filter(db.or_(Batch.product_code.contains(product),
                                Batch.product_name.contains(product)))
    orders = q.order_by(CheckOrder.created_at.desc()).all()

    filtered = []
    for o in orders:
        if diff_status:
            if not any(it.diff_status == diff_status for it in o.items):
                continue
        filtered.append(o)

    locations = [r[0] for r in db.session.query(Batch.location).distinct().all()]
    DIFF_LABELS = {
        DIFF_NORMAL: '无差异',
        DIFF_SURPLUS: '盘盈',
        DIFF_LOSS: '盘亏',
        DIFF_HIGH: '高差异',
    }
    return render_template('orders.html', orders=filtered,
                           status=status, location=location, product=product,
                           diff_status=diff_status, locations=locations,
                           STATUS_LABELS=STATUS_LABELS, DIFF_LABELS=DIFF_LABELS)


@app.route('/orders/new', methods=['GET', 'POST'])
@login_required(ROLE_KEEPER)
def new_order():
    if request.method == 'POST':
        action = request.form.get('action', 'save')
        selected_batch_ids = request.form.getlist('batch_ids')
        actual_qty_map = {}
        diff_reason_map = {}
        errors = []

        for key in request.form:
            if key.startswith('actual_qty_'):
                bid = int(key.split('_')[2])
                val = request.form.get(key, '').strip()
                actual_qty_map[bid] = val
            if key.startswith('diff_reason_'):
                bid = int(key.split('_')[2])
                diff_reason_map[bid] = request.form.get(key, '').strip()

        if not selected_batch_ids:
            errors.append('请至少选择一个批次进行盘点')

        parsed_actual = {}
        if action != 'save':
            for bid_str in selected_batch_ids:
                bid = int(bid_str)
                val = actual_qty_map.get(bid, '')
                if val == '' or val is None:
                    errors.append('实盘数量不能为空')
                    continue
                try:
                    qty = int(val)
                    if qty < 0:
                        errors.append('实盘数量不能为负数')
                        continue
                    parsed_actual[bid] = qty
                except (ValueError, TypeError):
                    errors.append('实盘数量必须是有效的整数')

        if errors:
            for e in errors:
                flash(e, 'danger')
            batches = Batch.query.order_by(Batch.created_at.desc()).all()
            return render_template('order_new.html',
                                   batches=batches,
                                   selected_ids=selected_batch_ids,
                                   actual_qty_map=actual_qty_map,
                                   diff_reason_map=diff_reason_map)

        order = CheckOrder(
            order_no=generate_order_no(),
            keeper_name=session['name'],
            status=STATUS_DRAFT if action == 'save' else STATUS_PENDING
        )
        db.session.add(order)
        db.session.flush()

        for bid_str in selected_batch_ids:
            bid = int(bid_str)
            batch = Batch.query.get(bid)
            if not batch:
                continue
            actual = parsed_actual.get(bid)
            item = CheckItem(
                order_id=order.id,
                batch_id=bid,
                book_qty=batch.book_qty,
                actual_qty=actual,
                diff_reason=diff_reason_map.get(bid, '')
            )
            db.session.add(item)

        db.session.commit()
        if action == 'save':
            flash('盘点单已保存为草稿', 'success')
        else:
            flash('盘点单已提交，等待复核', 'success')
        return redirect(url_for('view_order', order_id=order.id))

    batches = Batch.query.order_by(Batch.created_at.desc()).all()
    return render_template('order_new.html',
                           batches=batches,
                           selected_ids=[],
                           actual_qty_map={},
                           diff_reason_map={})


@app.route('/orders/<int:order_id>')
@login_required()
def view_order(order_id):
    order = CheckOrder.query.get_or_404(order_id)
    DIFF_LABELS = {
        DIFF_NORMAL: ('无差异', 'success'),
        DIFF_SURPLUS: ('盘盈', 'info'),
        DIFF_LOSS: ('盘亏', 'warning'),
        DIFF_HIGH: ('高差异', 'danger'),
    }
    return render_template('order_detail.html', order=order,
                           DIFF_LABELS=DIFF_LABELS, STATUS_LABELS=STATUS_LABELS,
                           can_edit=(order.status in (STATUS_DRAFT, STATUS_RETURNED)
                                     and session.get('role') == ROLE_KEEPER),
                           can_review=(order.status == STATUS_PENDING
                                       and session.get('role') == ROLE_SUPERVISOR))


@app.route('/orders/<int:order_id>/edit', methods=['GET', 'POST'])
@login_required(ROLE_KEEPER)
def edit_order(order_id):
    order = CheckOrder.query.get_or_404(order_id)
    if order.status not in (STATUS_DRAFT, STATUS_RETURNED):
        flash('当前状态不允许编辑', 'danger')
        return redirect(url_for('view_order', order_id=order.id))

    if request.method == 'POST':
        action = request.form.get('action', 'save')
        actual_qty_map = {}
        diff_reason_map = {}
        errors = []

        for key in request.form:
            if key.startswith('actual_qty_'):
                bid = int(key.split('_')[2])
                val = request.form.get(key, '').strip()
                actual_qty_map[bid] = val
            if key.startswith('diff_reason_'):
                bid = int(key.split('_')[2])
                diff_reason_map[bid] = request.form.get(key, '').strip()

        parsed_actual = {}
        if action != 'save':
            for item in order.items:
                bid = item.batch_id
                val = actual_qty_map.get(bid, '')
                if val == '' or val is None:
                    errors.append(f'批次 {item.batch.batch_no} 实盘数量不能为空')
                    continue
                try:
                    qty = int(val)
                    if qty < 0:
                        errors.append(f'批次 {item.batch.batch_no} 实盘数量不能为负数')
                        continue
                    parsed_actual[bid] = qty
                except (ValueError, TypeError):
                    errors.append(f'批次 {item.batch.batch_no} 实盘数量必须是有效的整数')

        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('order_edit.html', order=order,
                                   actual_qty_map=actual_qty_map,
                                   diff_reason_map=diff_reason_map)

        for item in order.items:
            bid = item.batch_id
            if action == 'save':
                val = actual_qty_map.get(bid, '')
                if val == '' or val is None:
                    item.actual_qty = None
                else:
                    try:
                        item.actual_qty = int(val)
                    except ValueError:
                        item.actual_qty = None
            else:
                item.actual_qty = parsed_actual.get(bid, item.actual_qty)
            item.diff_reason = diff_reason_map.get(bid, item.diff_reason)

        if action == 'save':
            order.status = STATUS_DRAFT
            flash('盘点单已保存为草稿', 'success')
        else:
            order.status = STATUS_PENDING
            flash('盘点单已提交，等待复核', 'success')
        order.supervisor_remark = ''
        order.updated_at = datetime.now()
        db.session.commit()
        return redirect(url_for('view_order', order_id=order.id))

    actual_qty_map = {}
    diff_reason_map = {}
    for item in order.items:
        actual_qty_map[item.batch_id] = str(item.actual_qty) if item.actual_qty is not None else ''
        diff_reason_map[item.batch_id] = item.diff_reason
    return render_template('order_edit.html', order=order,
                           actual_qty_map=actual_qty_map,
                           diff_reason_map=diff_reason_map)


@app.route('/orders/<int:order_id>/review', methods=['POST'])
@login_required(ROLE_SUPERVISOR)
def review_order(order_id):
    order = CheckOrder.query.get_or_404(order_id)

    action = request.form.get('action', '')
    opinion_map = {}
    for key in request.form:
        if key.startswith('opinion_'):
            bid = int(key.split('_')[1])
            opinion_map[bid] = request.form.get(key, '').strip()

    for item in order.items:
        item.supervisor_opinion = opinion_map.get(item.batch_id, item.supervisor_opinion)

    if action == 'confirm':
        if order.status == STATUS_CONFIRMED:
            flash('该盘点单已确认，禁止重复确认！', 'danger')
            return redirect(url_for('view_order', order_id=order.id))
        if order.status != STATUS_PENDING:
            flash('当前状态不允许确认，仅待复核状态可以确认', 'danger')
            return redirect(url_for('view_order', order_id=order.id))

        for item in order.items:
            if item.actual_qty is None:
                flash('存在未填写实盘数量的项，无法确认', 'danger')
                return redirect(url_for('view_order', order_id=order.id))

        for item in order.items:
            if item.diff_status == DIFF_HIGH:
                if not item.recount_item or item.recount_item.actual_qty is None:
                    flash(f'批次 {item.batch.batch_no} 差异超过阈值，必须先发起重盘并完成重盘后才能确认', 'danger')
                    return redirect(url_for('view_order', order_id=order.id))

        existing_adjustments = Adjustment.query.filter_by(order_id=order.id).count()
        if existing_adjustments > 0:
            flash('该盘点单已生成过调整记录，禁止重复操作', 'danger')
            return redirect(url_for('view_order', order_id=order.id))

        for item in order.items:
            before = item.batch.book_qty
            adjust = item.diff_qty or 0
            after = item.actual_qty
            if adjust == 0:
                reason_str = item.diff_reason or '盘点确认：账面与实盘一致，零差异'
            else:
                reason_str = item.diff_reason or '盘点确认调整'
            adj = Adjustment(
                order_id=order.id,
                batch_id=item.batch_id,
                before_qty=before,
                adjust_qty=adjust,
                after_qty=after,
                reason=reason_str
            )
            db.session.add(adj)
            if adjust != 0:
                item.batch.book_qty = after

        unfrozen_count = 0
        for item in order.items:
            bid = item.batch_id
            loc = item.batch.location
            fr_list = FreezeRecord.query.filter(
                db.or_(
                    db.and_(FreezeRecord.batch_id == bid, FreezeRecord.frozen == True),
                    db.and_(FreezeRecord.location == loc, FreezeRecord.frozen == True)
                )
            ).all()
            for fr in fr_list:
                fr.frozen = False
                fr.unfrozen_by = session['name']
                fr.unfrozen_at = datetime.now()
                unfrozen_count += 1

        order.status = STATUS_CONFIRMED
        order.supervisor_name = session['name']
        order.supervisor_remark = request.form.get('supervisor_remark', '').strip()
        db.session.commit()
        msg = f'盘点单已确认，共生成 {len(order.items)} 条调整记录'
        if unfrozen_count > 0:
            msg += f'，自动解冻 {unfrozen_count} 条冻结记录'
        flash(msg, 'success')

    elif action == 'return':
        if order.status != STATUS_PENDING:
            flash('当前状态不允许退回', 'danger')
            return redirect(url_for('view_order', order_id=order.id))
        order.status = STATUS_RETURNED
        order.supervisor_name = session['name']
        order.supervisor_remark = request.form.get('supervisor_remark', '').strip()
        db.session.commit()
        flash('盘点单已退回修改', 'warning')

    return redirect(url_for('view_order', order_id=order.id))


@app.route('/orders/<int:order_id>/resubmit', methods=['POST'])
@login_required(ROLE_KEEPER)
def resubmit_order(order_id):
    order = CheckOrder.query.get_or_404(order_id)
    if order.status != STATUS_RETURNED:
        flash('只有退回状态才能重新提交', 'danger')
        return redirect(url_for('view_order', order_id=order.id))
    for item in order.items:
        if item.actual_qty is None:
            flash('存在未填写实盘数量的项，请先编辑', 'danger')
            return redirect(url_for('edit_order', order_id=order.id))
    order.status = STATUS_PENDING
    order.supervisor_remark = ''
    order.updated_at = datetime.now()
    db.session.commit()
    flash('盘点单已重新提交，等待复核', 'success')
    return redirect(url_for('view_order', order_id=order.id))


@app.route('/orders/<int:order_id>/export')
@login_required()
def export_order(order_id):
    order = CheckOrder.query.get_or_404(order_id)
    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(['盘点单编号', order.order_no])
    writer.writerow(['状态', STATUS_LABELS.get(order.status, order.status)])
    writer.writerow(['仓管员', order.keeper_name])
    writer.writerow(['主管', order.supervisor_name or '-'])
    writer.writerow(['创建时间', order.created_at.strftime('%Y-%m-%d %H:%M:%S')])
    writer.writerow([])
    writer.writerow(['批次号', '商品编码', '商品名称', '仓位',
                     '账面数', '实盘数', '差异数', '差异状态',
                     '差异原因', '复核意见'])
    DIFF_LABELS = {
        DIFF_NORMAL: '无差异',
        DIFF_SURPLUS: '盘盈',
        DIFF_LOSS: '盘亏',
        DIFF_HIGH: '高差异(盘盈)' if order.items and order.items[0].diff_qty and order.items[0].diff_qty > 0 else '高差异(盘亏)',
    }
    for item in order.items:
        ds = item.diff_status
        dl = DIFF_LABELS.get(ds, ds)
        if ds == DIFF_HIGH:
            dl = '高差异(盘盈)' if (item.diff_qty or 0) > 0 else '高差异(盘亏)'
        writer.writerow([
            item.batch.batch_no,
            item.batch.product_code,
            item.batch.product_name,
            item.batch.location,
            item.book_qty,
            item.actual_qty if item.actual_qty is not None else '',
            item.diff_qty if item.diff_qty is not None else '',
            dl,
            item.diff_reason,
            item.supervisor_opinion,
        ])
    output = si.getvalue().encode('utf-8-sig')
    resp = make_response(output)
    filename = f'盘点差异_{order.order_no}.csv'
    resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    resp.headers['Content-Disposition'] = f'attachment; filename="{filename}"'
    return resp


@app.route('/export_diff')
@login_required()
def export_diff():
    location = request.args.get('location', '').strip()
    product = request.args.get('product', '').strip()
    diff_status = request.args.get('diff_status', '').strip()
    status = request.args.get('status', '').strip()

    q = CheckItem.query.join(CheckOrder).join(Batch)
    filters = []
    if status:
        filters.append(CheckOrder.status == status)
    if location:
        filters.append(Batch.location == location)
    if product:
        filters.append(db.or_(Batch.product_code.contains(product),
                              Batch.product_name.contains(product)))
    if filters:
        q = q.filter(*filters)
    items = q.all()

    if diff_status:
        items = [it for it in items if it.diff_status == diff_status]

    si = io.StringIO()
    writer = csv.writer(si)
    writer.writerow(['盘点单编号', '状态', '批次号', '商品编码', '商品名称', '仓位',
                     '账面数', '实盘数', '差异数', '差异状态', '差异原因', '复核意见'])
    DIFF_LABELS = {
        DIFF_NORMAL: '无差异',
        DIFF_SURPLUS: '盘盈',
        DIFF_LOSS: '盘亏',
    }
    for item in items:
        ds = item.diff_status
        if ds == DIFF_HIGH:
            dl = '高差异(盘盈)' if (item.diff_qty or 0) > 0 else '高差异(盘亏)'
        else:
            dl = DIFF_LABELS.get(ds, ds)
        writer.writerow([
            item.order.order_no,
            STATUS_LABELS.get(item.order.status, item.order.status),
            item.batch.batch_no,
            item.batch.product_code,
            item.batch.product_name,
            item.batch.location,
            item.book_qty,
            item.actual_qty if item.actual_qty is not None else '',
            item.diff_qty if item.diff_qty is not None else '',
            dl,
            item.diff_reason,
            item.supervisor_opinion,
        ])
    output = si.getvalue().encode('utf-8-sig')
    resp = make_response(output)
    ts = datetime.now().strftime('%Y%m%d%H%M%S')
    resp.headers['Content-Type'] = 'text/csv; charset=utf-8'
    resp.headers['Content-Disposition'] = f'attachment; filename="盘点差异汇总_{ts}.csv"'
    return resp


@app.route('/adjustments')
@login_required()
def list_adjustments():
    adjustments = Adjustment.query.order_by(Adjustment.created_at.desc()).all()
    return render_template('adjustments.html', adjustments=adjustments)


@app.route('/freeze', methods=['GET', 'POST'])
@login_required(ROLE_SUPERVISOR)
def manage_freeze():
    if request.method == 'POST':
        freeze_type = request.form.get('freeze_type', 'batch')
        remark = request.form.get('remark', '').strip()
        errors = []

        if freeze_type == 'batch':
            batch_ids = request.form.getlist('batch_ids')
            if not batch_ids:
                errors.append('请至少选择一个批次')
            for bid_str in batch_ids:
                bid = int(bid_str)
                if FreezeRecord.is_batch_frozen(bid):
                    batch = Batch.query.get(bid)
                    errors.append(f'批次 {batch.batch_no if batch else bid} 已处于冻结状态')
                else:
                    fr = FreezeRecord(
                        batch_id=bid,
                        frozen_by=session['name'],
                        remark=remark
                    )
                    db.session.add(fr)
        elif freeze_type == 'location':
            location = request.form.get('location', '').strip()
            if not location:
                errors.append('请输入仓位')
            elif FreezeRecord.is_location_frozen(location):
                errors.append(f'仓位 {location} 已处于冻结状态')
            else:
                existing_at_location = Batch.query.filter_by(location=location).first()
                if not existing_at_location:
                    errors.append(f'仓位 {location} 不存在任何批次')
                else:
                    fr = FreezeRecord(
                        location=location,
                        frozen_by=session['name'],
                        remark=remark
                    )
                    db.session.add(fr)

        if errors:
            for e in errors:
                flash(e, 'danger')
        else:
            db.session.commit()
            flash('冻结成功', 'success')
        return redirect(url_for('manage_freeze'))

    freeze_records = FreezeRecord.query.order_by(FreezeRecord.frozen_at.desc()).all()
    batches = Batch.query.order_by(Batch.created_at.desc()).all()
    locations = [r[0] for r in db.session.query(Batch.location).distinct().all()]
    return render_template('freeze.html',
                           freeze_records=freeze_records,
                           batches=batches,
                           locations=locations)


@app.route('/freeze/<int:freeze_id>/unfreeze', methods=['POST'])
@login_required(ROLE_SUPERVISOR)
def unfreeze(freeze_id):
    fr = FreezeRecord.query.get_or_404(freeze_id)
    if not fr.frozen:
        flash('该记录已解冻', 'warning')
        return redirect(url_for('manage_freeze'))

    fr.frozen = False
    fr.unfrozen_by = session['name']
    fr.unfrozen_at = datetime.now()
    db.session.commit()
    flash(f'{fr.target_label} 已解冻', 'success')
    return redirect(url_for('manage_freeze'))


@app.route('/orders/<int:order_id>/initiate_recount', methods=['POST'])
@login_required(ROLE_SUPERVISOR)
def initiate_recount(order_id):
    order = CheckOrder.query.get_or_404(order_id)
    if order.status != STATUS_PENDING:
        flash('仅待复核状态可以发起重盘', 'danger')
        return redirect(url_for('view_order', order_id=order.id))

    high_diff_items = [item for item in order.items if item.diff_status == DIFF_HIGH]
    if not high_diff_items:
        flash('没有高差异项需要重盘', 'warning')
        return redirect(url_for('view_order', order_id=order.id))

    for item in high_diff_items:
        if item.recount_initiated:
            flash(f'批次 {item.batch.batch_no} 已发起过重盘', 'warning')
            continue
        item.recount_required = True
        item.recount_initiated = True
        rc = ReCountItem(
            check_item_id=item.id,
            order_id=order.id,
            batch_id=item.batch_id,
            book_qty=item.book_qty
        )
        db.session.add(rc)

    db.session.commit()
    flash(f'已为 {len(high_diff_items)} 个高差异批次发起重盘', 'success')
    return redirect(url_for('view_order', order_id=order.id))


@app.route('/orders/<int:order_id>/recount', methods=['GET', 'POST'])
@login_required(ROLE_KEEPER)
def enter_recount(order_id):
    order = CheckOrder.query.get_or_404(order_id)

    recount_items = ReCountItem.query.filter_by(order_id=order.id).all()
    if not recount_items:
        flash('该盘点单没有重盘任务', 'warning')
        return redirect(url_for('view_order', order_id=order.id))

    can_enter = any(rc.actual_qty is None for rc in recount_items)
    if not can_enter:
        flash('重盘结果已全部录入，如需修改请联系主管退回', 'info')
        return redirect(url_for('view_order', order_id=order.id))

    if request.method == 'POST':
        errors = []
        actual_qty_map = {}
        diff_reason_map = {}

        for key in request.form:
            if key.startswith('recount_actual_qty_'):
                ci_id = int(key.split('_')[3])
                val = request.form.get(key, '').strip()
                actual_qty_map[ci_id] = val
            if key.startswith('recount_diff_reason_'):
                ci_id = int(key.split('_')[3])
                diff_reason_map[ci_id] = request.form.get(key, '').strip()

        parsed_actual = {}
        for rc in recount_items:
            ci_id = rc.check_item_id
            val = actual_qty_map.get(ci_id, '')
            if val == '' or val is None:
                errors.append(f'批次 {rc.batch_rel.batch_no} 重盘实盘数量不能为空')
                continue
            try:
                qty = int(val)
                if qty < 0:
                    errors.append(f'批次 {rc.batch_rel.batch_no} 重盘实盘数量不能为负数')
                    continue
                parsed_actual[ci_id] = qty
            except (ValueError, TypeError):
                errors.append(f'批次 {rc.batch_rel.batch_no} 重盘实盘数量必须是有效的整数')

        if errors:
            for e in errors:
                flash(e, 'danger')
            return render_template('recount_form.html',
                                   order=order,
                                   recount_items=recount_items,
                                   actual_qty_map=actual_qty_map,
                                   diff_reason_map=diff_reason_map)

        for rc in recount_items:
            ci_id = rc.check_item_id
            rc.actual_qty = parsed_actual.get(ci_id, rc.actual_qty)
            rc.diff_reason = diff_reason_map.get(ci_id, rc.diff_reason)
            rc.recounted_by = session['name']
            rc.recounted_at = datetime.now()

        db.session.commit()
        flash('重盘结果已录入，等待主管复核', 'success')
        return redirect(url_for('view_order', order_id=order.id))

    actual_qty_map = {}
    diff_reason_map = {}
    for rc in recount_items:
        actual_qty_map[rc.check_item_id] = str(rc.actual_qty) if rc.actual_qty is not None else ''
        diff_reason_map[rc.check_item_id] = rc.diff_reason

    return render_template('recount_form.html',
                           order=order,
                           recount_items=recount_items,
                           actual_qty_map=actual_qty_map,
                           diff_reason_map=diff_reason_map)


def init_db():
    with app.app_context():
        db.create_all()
        if Batch.query.count() == 0:
            sample_batches = [
                Batch(batch_no='B202601001', product_code='SKU001', product_name='螺丝M5*20',
                      location='A-01-01', book_qty=500, unit='盒'),
                Batch(batch_no='B202601002', product_code='SKU002', product_name='螺母M5',
                      location='A-01-02', book_qty=300, unit='盒'),
                Batch(batch_no='B202601003', product_code='SKU003', product_name='垫片φ5',
                      location='A-02-01', book_qty=1000, unit='包'),
                Batch(batch_no='B202601004', product_code='SKU004', product_name='扳手12mm',
                      location='B-01-01', book_qty=50, unit='把'),
                Batch(batch_no='B202601005', product_code='SKU005', product_name='螺丝刀十字',
                      location='B-01-02', book_qty=80, unit='把'),
            ]
            db.session.add_all(sample_batches)
            db.session.commit()
            print('示例数据已初始化')


if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=5000, debug=False)
