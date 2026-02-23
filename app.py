from flask import Flask, render_template, request, redirect, url_for, session, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import mysql.connector
from mysql.connector import Error
from functools import wraps
from datetime import datetime
import os


app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY') or 'vote'

# File upload configuration
UPLOAD_FOLDER = 'static/uploads'
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif'}
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # 5MB max file size

# Create upload folders if they don't exist
os.makedirs(os.path.join(UPLOAD_FOLDER, 'candidates'), exist_ok=True)
os.makedirs(os.path.join(UPLOAD_FOLDER, 'symbols'), exist_ok=True)

# MySQL Configuration
MYSQL_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': 'root',
    'database': 'voting_system'
}

# Helper function for file uploads
def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


# ==================== DATABASE FUNCTIONS ====================


def get_db_connection():
    """Create and return database connection"""
    try:
        connection = mysql.connector.connect(**MYSQL_CONFIG)
        return connection
    except Error as e:
        print(f"Error connecting to MySQL: {e}")
        return None


def init_database():
    """Initialize database and create tables"""
    connection = mysql.connector.connect(
        host=MYSQL_CONFIG['host'],
        user=MYSQL_CONFIG['user'],
        password=MYSQL_CONFIG['password']
    )
    cursor = connection.cursor()
    
    cursor.execute(f"CREATE DATABASE IF NOT EXISTS {MYSQL_CONFIG['database']}")
    cursor.execute(f"USE {MYSQL_CONFIG['database']}")
    
    # Create admins table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS admins (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(50) UNIQUE NOT NULL,
            password VARCHAR(255) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Create elections table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS elections (
            id INT AUTO_INCREMENT PRIMARY KEY,
            name VARCHAR(100) NOT NULL,
            description TEXT,
            election_date DATE NOT NULL,
            start_time TIME NOT NULL,
            end_time TIME NOT NULL,
            status ENUM('upcoming', 'active', 'completed') DEFAULT 'upcoming',
            results_published BOOLEAN DEFAULT FALSE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Create candidates table with image columns
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS candidates (
            id INT AUTO_INCREMENT PRIMARY KEY,
            election_id INT NOT NULL,
            name VARCHAR(100) NOT NULL,
            party VARCHAR(100),
            symbol VARCHAR(100),
            description TEXT,
            candidate_image VARCHAR(255),
            symbol_image VARCHAR(255),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (election_id) REFERENCES elections(id) ON DELETE CASCADE
        )
    """)
    
    # Create voters table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS voters (
            id INT AUTO_INCREMENT PRIMARY KEY,
            voter_id VARCHAR(50) UNIQUE NOT NULL,
            name VARCHAR(100) NOT NULL,
            password VARCHAR(255) NOT NULL,
            email VARCHAR(100),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    
    # Create votes table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS votes (
            id INT AUTO_INCREMENT PRIMARY KEY,
            election_id INT NOT NULL,
            voter_id VARCHAR(50) NOT NULL,
            candidate_id INT NOT NULL,
            voted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (election_id) REFERENCES elections(id) ON DELETE CASCADE,
            FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE,
            UNIQUE KEY unique_vote (election_id, voter_id)
        )
    """)
    
    # Create election_results table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS election_results (
            id INT AUTO_INCREMENT PRIMARY KEY,
            election_id INT NOT NULL,
            candidate_id INT NOT NULL,
            total_votes INT DEFAULT 0,
            is_winner BOOLEAN DEFAULT FALSE,
            generated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (election_id) REFERENCES elections(id) ON DELETE CASCADE,
            FOREIGN KEY (candidate_id) REFERENCES candidates(id) ON DELETE CASCADE,
            UNIQUE KEY unique_result (election_id, candidate_id)
        )
    """)
    
    # Insert default admin (username: admin, password: admin123)
    default_password = generate_password_hash('admin123')
    cursor.execute("""
        INSERT IGNORE INTO admins (username, password) 
        VALUES ('admin', %s)
    """, (default_password,))
    
    connection.commit()
    cursor.close()
    connection.close()
    print("Database initialized successfully!")


# ==================== DECORATORS ====================


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'admin_logged_in' not in session:
            flash('Please login as admin first', 'danger')
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function


def voter_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'voter_logged_in' not in session:
            flash('Please login to vote', 'danger')
            return redirect(url_for('voter_login'))
        return f(*args, **kwargs)
    return decorated_function


# ==================== ROUTES ====================


@app.route('/')
def index():
    return render_template('index.html')


# ==================== ADMIN ROUTES ====================


@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM admins WHERE username = %s", (username,))
        admin = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if admin and check_password_hash(admin['password'], password):
            session['admin_logged_in'] = True
            session['admin_id'] = admin['id']
            session['admin_username'] = admin['username']
            flash('Login successful!', 'success')
            return redirect(url_for('admin_dashboard'))
        else:
            flash('Invalid credentials', 'danger')
    
    return render_template('admin_login.html')


@app.route('/admin/logout')
def admin_logout():
    session.clear()
    flash('Logged out successfully', 'success')
    return redirect(url_for('admin_login'))


@app.route('/admin/dashboard')
@admin_required
def admin_dashboard():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM elections ORDER BY election_date DESC")
    elections = cursor.fetchall()
    cursor.close()
    conn.close()
    
    return render_template('admin_dashboard.html', elections=elections)


@app.route('/admin/create-election', methods=['GET', 'POST'])
@admin_required
def create_election():
    if request.method == 'POST':
        name = request.form.get('name')
        description = request.form.get('description')
        election_date = request.form.get('election_date')
        start_time = request.form.get('start_time')
        end_time = request.form.get('end_time')
        
        conn = get_db_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO elections (name, description, election_date, start_time, end_time)
            VALUES (%s, %s, %s, %s, %s)
        """, (name, description, election_date, start_time, end_time))
        conn.commit()
        cursor.close()
        conn.close()
        
        flash('Election created successfully!', 'success')
        return redirect(url_for('admin_dashboard'))
    
    return render_template('create_election.html')


@app.route('/admin/manage-candidates/<int:election_id>', methods=['GET', 'POST'])
@admin_required
def manage_candidates(election_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    if request.method == 'POST':
        name = request.form.get('name')
        party = request.form.get('party')
        symbol = request.form.get('symbol')
        description = request.form.get('description')
        
        # Handle candidate image upload
        candidate_image = None
        if 'candidate_image' in request.files:
            file = request.files['candidate_image']
            if file and file.filename != '' and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                # Create unique filename
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                candidate_image = f"candidate_{election_id}_{timestamp}_{filename}"
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], 'candidates', candidate_image))
        
        # Handle symbol image upload
        symbol_image = None
        if 'symbol_image' in request.files:
            file = request.files['symbol_image']
            if file and file.filename != '' and allowed_file(file.filename):
                filename = secure_filename(file.filename)
                # Create unique filename
                timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
                symbol_image = f"symbol_{election_id}_{timestamp}_{filename}"
                file.save(os.path.join(app.config['UPLOAD_FOLDER'], 'symbols', symbol_image))
        
        cursor.execute("""
            INSERT INTO candidates (election_id, name, party, symbol, description, candidate_image, symbol_image)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, (election_id, name, party, symbol, description, candidate_image, symbol_image))
        conn.commit()
        flash('Candidate added successfully!', 'success')
    
    cursor.execute("SELECT * FROM elections WHERE id = %s", (election_id,))
    election = cursor.fetchone()
    
    cursor.execute("SELECT * FROM candidates WHERE election_id = %s", (election_id,))
    candidates = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    return render_template('manage_candidates.html', election=election, candidates=candidates)


@app.route('/admin/delete-candidate/<int:candidate_id>/<int:election_id>')
@admin_required
def delete_candidate(candidate_id, election_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get candidate info to delete images
    cursor.execute("SELECT candidate_image, symbol_image FROM candidates WHERE id = %s", (candidate_id,))
    candidate = cursor.fetchone()
    
    if candidate:
        # Delete candidate image file
        if candidate['candidate_image']:
            candidate_img_path = os.path.join(app.config['UPLOAD_FOLDER'], 'candidates', candidate['candidate_image'])
            if os.path.exists(candidate_img_path):
                os.remove(candidate_img_path)
        
        # Delete symbol image file
        if candidate['symbol_image']:
            symbol_img_path = os.path.join(app.config['UPLOAD_FOLDER'], 'symbols', candidate['symbol_image'])
            if os.path.exists(symbol_img_path):
                os.remove(symbol_img_path)
    
    # Delete candidate from database
    cursor.execute("DELETE FROM candidates WHERE id = %s", (candidate_id,))
    conn.commit()
    cursor.close()
    conn.close()
    
    flash('Candidate deleted successfully!', 'success')
    return redirect(url_for('manage_candidates', election_id=election_id))


@app.route('/admin/manage-voters', methods=['GET', 'POST'])
@admin_required
def manage_voters():
    if request.method == 'POST':
        voter_id = request.form.get('voter_id')
        name = request.form.get('name')
        email = request.form.get('email')
        password = generate_password_hash(request.form.get('password'))
        
        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("""
                INSERT INTO voters (voter_id, name, email, password)
                VALUES (%s, %s, %s, %s)
            """, (voter_id, name, email, password))
            conn.commit()
            flash('Voter added successfully!', 'success')
        except mysql.connector.IntegrityError:
            flash('Voter ID already exists!', 'danger')
        finally:
            cursor.close()
            conn.close()
    
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT id, voter_id, name, email, created_at FROM voters")
    voters = cursor.fetchall()
    cursor.close()
    conn.close()
    
    return render_template('manage_voters.html', voters=voters)


@app.route('/admin/live-status/<int:election_id>')
@admin_required
def live_status(election_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM elections WHERE id = %s", (election_id,))
    election = cursor.fetchone()
    
    cursor.execute("SELECT COUNT(*) as total_voters FROM voters")
    total_voters = cursor.fetchone()['total_voters']
    
    cursor.execute("""
        SELECT COUNT(DISTINCT voter_id) as votes_cast 
        FROM votes WHERE election_id = %s
    """, (election_id,))
    votes_cast = cursor.fetchone()['votes_cast']
    
    cursor.execute("""
        SELECT c.name, c.party, COUNT(v.id) as vote_count
        FROM candidates c
        LEFT JOIN votes v ON c.id = v.candidate_id AND v.election_id = %s
        WHERE c.election_id = %s
        GROUP BY c.id
        ORDER BY vote_count DESC
    """, (election_id, election_id))
    candidate_stats = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    turnout = round((votes_cast/total_voters*100) if total_voters > 0 else 0, 2)
    
    return render_template('live_status.html', 
                         election=election,
                         total_voters=total_voters,
                         votes_cast=votes_cast,
                         candidate_stats=candidate_stats,
                         turnout=turnout)


@app.route('/admin/generate-results/<int:election_id>')
@admin_required
def generate_results(election_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get vote counts
    cursor.execute("""
        SELECT c.id, c.name, COUNT(v.id) as vote_count
        FROM candidates c
        LEFT JOIN votes v ON c.id = v.candidate_id AND v.election_id = %s
        WHERE c.election_id = %s
        GROUP BY c.id
        ORDER BY vote_count DESC
    """, (election_id, election_id))
    results = cursor.fetchall()
    
    # Clear previous results
    cursor.execute("DELETE FROM election_results WHERE election_id = %s", (election_id,))
    
    # Insert results
    max_votes = results[0]['vote_count'] if results else 0
    for result in results:
        is_winner = (result['vote_count'] == max_votes and max_votes > 0)
        cursor.execute("""
            INSERT INTO election_results (election_id, candidate_id, total_votes, is_winner)
            VALUES (%s, %s, %s, %s)
        """, (election_id, result['id'], result['vote_count'], is_winner))
    
    # Mark results as published
    cursor.execute("""
        UPDATE elections SET results_published = TRUE, status = 'completed' 
        WHERE id = %s
    """, (election_id,))
    
    conn.commit()
    cursor.close()
    conn.close()
    
    flash('Results generated and published successfully!', 'success')
    return redirect(url_for('view_results', election_id=election_id))


# ==================== VOTER ROUTES ====================


@app.route('/voter/login', methods=['GET', 'POST'])
def voter_login():
    if request.method == 'POST':
        voter_id = request.form.get('voter_id')
        password = request.form.get('password')
        
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM voters WHERE voter_id = %s", (voter_id,))
        voter = cursor.fetchone()
        cursor.close()
        conn.close()
        
        if voter and check_password_hash(voter['password'], password):
            session['voter_logged_in'] = True
            session['voter_id'] = voter['voter_id']
            session['voter_name'] = voter['name']
            flash('Login successful!', 'success')
            return redirect(url_for('voter_dashboard'))
        else:
            flash('Invalid credentials', 'danger')
    
    return render_template('voter_login.html')


@app.route('/voter/logout')
def voter_logout():
    session.clear()
    flash('Logged out successfully', 'success')
    return redirect(url_for('voter_login'))


@app.route('/voter/dashboard')
@voter_required
def voter_dashboard():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Get ALL elections (active and completed)
    cursor.execute("""
        SELECT * FROM elections 
        ORDER BY election_date DESC, created_at DESC
    """)
    elections = cursor.fetchall()
    
    # Check voting status for each election
    for election in elections:
        cursor.execute("""
            SELECT id FROM votes 
            WHERE election_id = %s AND voter_id = %s
        """, (election['id'], session['voter_id']))
        election['has_voted'] = cursor.fetchone() is not None
    
    cursor.close()
    conn.close()
    
    return render_template('voter_dashboard.html', elections=elections)


@app.route('/voter/vote/<int:election_id>', methods=['GET', 'POST'])
@voter_required
def vote(election_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Check if already voted
    cursor.execute("""
        SELECT id FROM votes 
        WHERE election_id = %s AND voter_id = %s
    """, (election_id, session['voter_id']))
    
    if cursor.fetchone():
        cursor.close()
        conn.close()
        flash('You have already voted in this election!', 'warning')
        return redirect(url_for('voter_dashboard'))
    
    if request.method == 'POST':
        candidate_id = request.form.get('candidate_id')
        
        if not candidate_id:
            flash('Please select a candidate!', 'danger')
            cursor.close()
            conn.close()
            return redirect(url_for('vote', election_id=election_id))
        
        cursor.execute("""
            INSERT INTO votes (election_id, voter_id, candidate_id)
            VALUES (%s, %s, %s)
        """, (election_id, session['voter_id'], candidate_id))
        conn.commit()
        cursor.close()
        conn.close()
        
        flash('Vote cast successfully!', 'success')
        return redirect(url_for('voter_dashboard'))
    
    # Get election and candidates
    cursor.execute("SELECT * FROM elections WHERE id = %s", (election_id,))
    election = cursor.fetchone()
    
    # Get candidates with images
    cursor.execute("SELECT * FROM candidates WHERE election_id = %s", (election_id,))
    candidates = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    # Check if candidates exist
    if not candidates or len(candidates) == 0:
        flash('No candidates available for this election. Please contact admin.', 'warning')
        return redirect(url_for('voter_dashboard'))
    
    return render_template('vote.html', election=election, candidates=candidates)


@app.route('/results/<int:election_id>')
def view_results(election_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM elections WHERE id = %s", (election_id,))
    election = cursor.fetchone()
    
    if not election['results_published']:
        flash('Results not yet published for this election', 'info')
        return redirect(url_for('index'))
    
    cursor.execute("""
        SELECT c.name, c.party, c.symbol, c.candidate_image, c.symbol_image, r.total_votes, r.is_winner
        FROM election_results r
        JOIN candidates c ON r.candidate_id = c.id
        WHERE r.election_id = %s
        ORDER BY r.total_votes DESC
    """, (election_id,))
    results = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    return render_template('results.html', election=election, results=results)


if __name__ == '__main__':
    init_database()
    app.run(debug=True)
