from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from flask_sqlalchemy import SQLAlchemy
from flask_bcrypt import Bcrypt
from datetime import datetime, date
import json, os

app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///vm_pos_final.db'
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY','vm_final_secret')
db = SQLAlchemy(app)
bcrypt = Bcrypt(app)

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(50), default='staff')

class MenuItem(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    price = db.Column(db.Float, nullable=False)
    stock = db.Column(db.Integer, default=10)
    category = db.Column(db.String(100), default='General')

class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    customer_name = db.Column(db.String(200))
    items_json = db.Column(db.Text)
    total_amount = db.Column(db.Float)
    payment_details = db.Column(db.String(300))
    payment_method = db.Column(db.String(50))
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

with app.app_context():
    db.create_all()
    if User.query.count() == 0:
        pw = bcrypt.generate_password_hash('123456').decode('utf-8')
        admin = User(name='Admin VM', email='admin@vm.com', password=pw, role='admin')
        db.session.add(admin)
        db.session.commit()

def get_current_user():
    uid = session.get('user_id')
    if not uid:
        return None
    return User.query.get(uid)

@app.context_processor
def inject_user():
    return {'current_user': get_current_user()}

def login_required(fn):
    from functools import wraps
    @wraps(fn)
    def decorated(*args, **kwargs):
        if not session.get('user_id'):
            return redirect(url_for('auth_login'))
        return fn(*args, **kwargs)
    return decorated

def admin_required(fn):
    from functools import wraps
    @wraps(fn)
    def decorated(*args, **kwargs):
        u = get_current_user()
        if not u or u.role != 'admin':
            flash('Admin only area'); return redirect(url_for('dashboard'))
        return fn(*args, **kwargs)
    return decorated

@app.route('/auth/login', methods=['GET','POST'])
def auth_login():
    if request.method == 'POST':
        data = request.form
        user = User.query.filter_by(email=data.get('email')).first()
        if user and bcrypt.check_password_hash(user.password, data.get('password')):
            session['user_id'] = user.id
            return redirect(url_for('dashboard'))
        return render_template('login.html', error='Invalid credentials')
    return render_template('login.html')

@app.route('/auth/logout')
def auth_logout():
    session.clear(); return redirect(url_for('auth_login'))

@app.route('/auth/register', methods=['GET','POST'])
@login_required
@admin_required
def auth_register():
    if request.method == 'POST':
        name = request.form.get('name'); email = request.form.get('email'); password = request.form.get('password'); role = request.form.get('role','staff')
        if User.query.filter_by(email=email).first():
            return render_template('register.html', error='Email already exists')
        pw = bcrypt.generate_password_hash(password).decode('utf-8')
        u = User(name=name, email=email, password=pw, role=role)
        db.session.add(u); db.session.commit()
        return redirect(url_for('users'))
    return render_template('register.html')

@app.route('/users')
@login_required
@admin_required
def users():
    ulist = User.query.all()
    return render_template('users.html', users=ulist)

@app.route('/')
@login_required
def dashboard():
    user = get_current_user()
    today = date.today()
    orders = Order.query.order_by(Order.timestamp.desc()).limit(10).all()
    total_today = db.session.query(db.func.sum(Order.total_amount)).filter(db.func.date(Order.timestamp)==today).scalar() or 0
    return render_template('dashboard.html', user=user, orders=orders, total_today=total_today)

@app.route('/menu', methods=['GET','POST'])
@login_required
def menu_page():
    if request.method == 'POST':
        name = request.form.get('name'); price = float(request.form.get('price') or 0); stock = int(request.form.get('stock') or 0); category = request.form.get('category') or 'General'
        mi = MenuItem(name=name, price=price, stock=stock, category=category)
        db.session.add(mi); db.session.commit()
        return redirect(url_for('menu_page'))
    items = MenuItem.query.all()
    return render_template('menu.html', items=items)

@app.route('/menu/delete/<int:id>')
@login_required
@admin_required
def menu_delete(id):
    mi = MenuItem.query.get_or_404(id); db.session.delete(mi); db.session.commit(); return redirect(url_for('menu_page'))

@app.route('/billing', methods=['GET','POST'])
@login_required
def billing():
    items = MenuItem.query.filter(MenuItem.stock>0).all()
    if request.method == 'POST':
        data = request.form
        customer = data.get('customer') or 'Guest'
        items_list = json.loads(data.get('items_json') or '[]')
        total = float(data.get('total') or 0)
        pm1 = data.get('pm1'); pm2 = data.get('pm2')
        a1 = float(data.get('a1') or 0); a2 = float(data.get('a2') or 0)
        if pm2:
            if abs((a1 + a2) - total) > 0.001:
                return render_template('billing.html', items=items, error='Split amounts do not add up to total')
            payment_details = f"{int(a1)} {pm1} + {int(a2)} {pm2}"
            payment_method = 'Split'
        else:
            if abs(a1 - total) > 0.001:
                return render_template('billing.html', items=items, error='Amount must equal total')
            payment_details = f"{int(a1)} {pm1}"
            payment_method = pm1
        for it in items_list:
            mi = MenuItem.query.filter_by(name=it.get('name')).first()
            if mi:
                mi.stock = max(0, mi.stock - it.get('qty',1))
        ord = Order(customer_name=customer, items_json=json.dumps(items_list), total_amount=total, payment_details=payment_details, payment_method=payment_method)
        db.session.add(ord); db.session.commit()
        return render_template('billing.html', items=items, success='Order placed', order=ord)
    return render_template('billing.html', items=items)

@app.route('/orders')
@login_required
def orders_page():
    ods = Order.query.order_by(Order.timestamp.desc()).all()
    return render_template('orders.html', orders=ods)

@app.route('/reports')
@login_required
def reports():
    from datetime import timedelta, date
    today = date.today()
    last7 = []
    for i in range(7):
        d = today - timedelta(days=i)
        total = db.session.query(db.func.sum(Order.total_amount)).filter(db.func.date(Order.timestamp)==d).scalar() or 0
        last7.append({'date': d.strftime('%Y-%m-%d'), 'total': float(total)})
    return render_template('reports.html', data=last7)

@app.route('/api/menu_items')
def api_menu_items():
    items = MenuItem.query.all()
    return jsonify([{'name':i.name,'price':i.price,'stock':i.stock} for i in items])

if __name__ == '__main__':
    app.run(debug=True)
