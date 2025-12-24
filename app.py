# ai_healthcare_portal/app.py
from flask import Flask, render_template, request, redirect, url_for, session, g, flash, jsonify
import sqlite3
import os
import bcrypt
from functools import wraps
from src.prediction_service import get_prediction, get_suggestions, DISEASE_PARAMETERS
from datetime import datetime

# Create Flask app instance first
app = Flask(__name__)
app.config['SECRET_KEY'] = 'YOUR_HIGHLY_SECURE_SECRET_KEY_HERE'
DATABASE = os.path.join(app.root_path, 'database.db')

# Add custom Jinja2 filters
@app.template_filter('getResultClass')
def get_result_class(result):
    """Returns Bootstrap class based on prediction result"""
    if result == 'Healthy':
        return 'success'
    elif result == 'Borderline':
        return 'warning'
    elif result == 'Risky':
        return 'danger'
    return 'info'

@app.context_processor
def inject_now():
    return {'now': datetime.utcnow()}

# --- Database Functions ---

# --- Database Connection Functions (SQLite Pattern) ---

def get_db():
    """Opens a new database connection if there is none yet for the current application context."""
    db = getattr(g, '_database', None)
    if db is None:
        db = g._database = sqlite3.connect(DATABASE)
        db.row_factory = sqlite3.Row # Allows accessing columns by name
    return db

@app.teardown_appcontext
def close_connection(exception):
    """Closes the database connection at the end of the request."""
    db = getattr(g, '_database', None)
    if db is not None:
        db.close()

def init_db():
    """Initializes the database based on the schema.sql file."""
    with app.app_context():
        db = get_db()
        schema_path = os.path.join(app.root_path, 'database', 'schema.sql')
        with open(schema_path, mode='r') as f:
            db.cursor().executescript(f.read())
        db.commit()
    print("Database Initialized!")

# --- Authentication Decorator ---

def login_required(f):
    """Decorator to check if a user is logged in."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash('Please log in to access this page.', 'danger')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

# --- Routes ---

@app.route('/')
def home():
    """Home Page"""
    return render_template('index.html')

@app.route('/detect')
@login_required
def detect_page():
    """Main Detection Page - shows disease cards and handles prediction forms."""
    return render_template('detect.html', diseases=DISEASE_PARAMETERS.keys(), DISEASE_PARAMETERS=DISEASE_PARAMETERS)

@app.route('/predict/<disease_name>', methods=['POST'])
@login_required
def predict(disease_name):
    """Handles the ML prediction request."""
    if disease_name not in DISEASE_PARAMETERS:
        return jsonify({'error': 'Invalid disease name'}), 400

    try:
        # 1. Get Form Data
        form_data = request.form.to_dict()
        input_values = {k: float(v) for k, v in form_data.items() if v}

        # 2. Get Prediction and Suggestions
        prediction_result, accuracy, pred_data = get_prediction(disease_name, input_values)
        if prediction_result is None:
            return jsonify({'error': 'Prediction failed'}), 500
            
        suggestions = get_suggestions(disease_name, prediction_result, input_values)
        if suggestions is None:
            suggestions = []

        # 3. Store Prediction History (Securely)
        db = get_db()
        db.execute(
            'INSERT INTO predictions (user_id, disease, input_data, result) VALUES (?, ?, ?, ?)',
            [session['user_id'], disease_name, str(input_values), str(prediction_result)]
        )
        db.commit()

        # 4. Return HTML fragment or JSON for dynamic update
        result_html = render_template(
            'prediction.html',
            disease=disease_name.replace('_', ' ').title(),
            result=str(prediction_result),
            accuracy=f"{accuracy:.1f}%" if accuracy is not None else "N/A",
            suggestions=suggestions,
            pred_data=pred_data if pred_data is not None else {}
        )
        return jsonify({
            'status': 'success', 
            'html': result_html, 
            'result_code': str(prediction_result)
        })

    except ValueError:
        return jsonify({'error': 'Invalid input data. Please check all fields are numeric.'}), 400
    except Exception as e:
        app.logger.error(f"Prediction error for {disease_name}: {e}")
        return jsonify({'error': 'An internal server error occurred during prediction.'}), 500


@app.route('/consult')
def consult():
    """Doctor Consult Page"""
    doctors = [
        {"name": "Dr. Meena Rao", "specialty": "Endocrinologist", "experience": "10+ years", "phone": "+91 9876543210"},
        {"name": "Dr. Aditya Sharma", "specialty": "Cardiologist", "experience": "8+ years", "phone": "+91 9988776655"}
    ]
    return render_template('consult.html', doctors=doctors)

@app.route('/about', methods=['GET', 'POST'])
def about():
    """About and Contact Page"""
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip()
        message = request.form.get('message', '').strip()

        if not all([name, email, message]):
            flash('Please fill out all fields.', 'danger')
            return redirect(url_for('about'))

        if not '@' in email:
            flash('Please enter a valid email address.', 'danger')
            return redirect(url_for('about'))

        try:
            db = get_db()
            db.execute(
                'INSERT INTO contact (name, email, message) VALUES (?, ?, ?)',
                [name, email, message]
            )
            db.commit()
            flash('Your message has been sent successfully. We will contact you soon.', 'success')
        except Exception as e:
            app.logger.error(f"Error saving contact message: {e}")
            flash('An error occurred while sending your message. Please try again later.', 'danger')
            
        return redirect(url_for('about'))
    
    return render_template('about.html')

# --- Authentication Routes ---

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password'].encode('utf-8')
        
        # Hash password using bcrypt
        salt = bcrypt.gensalt()
        hashed_password = bcrypt.hashpw(password, salt)
        
        db = get_db()
        try:
            db.execute(
                'INSERT INTO users (username, email, password_hash) VALUES (?, ?, ?)',
                (username, email, hashed_password)
            )
            db.commit()
            flash('Account created successfully! Please log in.', 'success')
            return redirect(url_for('login'))
        except sqlite3.IntegrityError:
            flash('Username or Email already exists.', 'danger')
            
    return render_template('signup.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password'].encode('utf-8')
        
        db = get_db()
        user = db.execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()
        
        if user and bcrypt.checkpw(password, user['password_hash']):
            session.clear()
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash('Login successful!', 'success')
            return redirect(url_for('detect_page'))
        else:
            flash('Invalid username or password.', 'danger')
            
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('user_id', None)
    session.pop('username', None)
    flash('You have been logged out.', 'info')
    return redirect(url_for('home'))

@app.route('/dashboard')
@login_required
def dashboard():
    """User Dashboard - shows prediction history."""
    db = get_db()
    history = db.execute(
        'SELECT disease, timestamp, result, input_data FROM predictions WHERE user_id = ? ORDER BY timestamp DESC',
        (session['user_id'],)
    ).fetchall()
    return render_template('user/dashboard.html', history=history)

# --- Initialization Command ---

@app.cli.command('initdb')
def initdb_command():
    """Creates the database tables."""
    init_db()
    print('Initialized the database.')

if __name__ == '__main__':
    # You might call init_db() here once if the DB doesn't exist, 
    # but it's cleaner to use 'flask initdb' command.
    app.run(debug=True)