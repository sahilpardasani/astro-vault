import os
import json
import random
import requests
import pytest
import smtplib
import re
from email.mime.text import MIMEText
from itsdangerous import URLSafeTimedSerializer
from flask import Flask, render_template, request, jsonify, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from geopy.geocoders import Nominatim
from dotenv import load_dotenv

# Import astrology math functions
from astrology_math import count_houses, get_mandook_hora_sign, calculate_arudha_lagna, calculate_upapada_lagna, calculate_part_of_fortune

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.config['SECRET_KEY'] = os.getenv("SECRET_KEY", "super-secret-astro-key")
database_url = os.getenv("DATABASE_URL", "sqlite:///astro_vault.db")

if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)

app.config["SQLALCHEMY_DATABASE_URI"] = database_url
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

# Email Configuration
MAIL_SERVER = os.getenv('MAIL_SERVER', 'smtp.gmail.com')
MAIL_PORT = int(os.getenv('MAIL_PORT', 587))
MAIL_USERNAME = os.getenv('MAIL_USERNAME')
MAIL_PASSWORD = os.getenv('MAIL_PASSWORD')

serializer = URLSafeTimedSerializer(app.config['SECRET_KEY'])

# Initialize Database and Login Manager
db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login_page'

# ── Database Models ──────────────────────────────────────────────────────────
class User(db.Model, UserMixin):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    charts = db.relationship('BirthChartEntry', backref='owner', lazy=True)

class BirthChartEntry(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    name = db.Column(db.String(100))
    birth_date = db.Column(db.String(20))
    birth_time = db.Column(db.String(20))
    city = db.Column(db.String(100))
    timezone = db.Column(db.String(50))
    sun_sign = db.Column(db.String(100))
    moon_sign = db.Column(db.String(100))
    rising_sign = db.Column(db.String(100))
    chart_data = db.Column(db.Text)

class OptimalLocation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    birth_sig = db.Column(db.String(200))
    life_area = db.Column(db.String(50))
    data = db.Column(db.Text)

class AnalyzedLocation(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    birth_sig = db.Column(db.String(200))
    target_city = db.Column(db.String(100))
    data = db.Column(db.Text)

with app.app_context():
    db.create_all()

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ── Configuration & Astrology Logic ──────────────────────────────────────────
ASTRO_API_KEY = os.getenv("ASTRO_API_KEY")
BASE_URL = "https://json.freeastrologyapi.com"

_AFFIRMATIONS_PATH = os.path.join(os.path.dirname(__file__), "affirmations.json")
try:
    with open(_AFFIRMATIONS_PATH) as f:
        AFFIRMATIONS_BANK = json.load(f)
except Exception:
    AFFIRMATIONS_BANK = {
        "general": {"label": "General", "emoji": "✨", "affirmations": ["I am exactly where I need to be.", "My potential is limitless.", "I trust the universe."]}
    }

RASHI_DATA = { 1: "Mesha (Aries)", 2: "Vrishabha (Taurus)", 3: "Mithuna (Gemini)", 4: "Karka (Cancer)", 5: "Simha (Leo)", 6: "Kanya (Virgo)", 7: "Tula (Libra)", 8: "Vrishchika (Scorpio)", 9: "Dhanu (Sagittarius)", 10: "Makar (Capricorn)", 11: "Kumbha (Aquarius)", 12: "Meena (Pisces)"}
SIGN_LORDS = {1: "Mars", 2: "Venus", 3: "Mercury", 4: "Moon", 5: "Sun", 6: "Mercury", 7: "Venus", 8: "Mars", 9: "Jupiter", 10: "Saturn", 11: "Saturn", 12: "Jupiter"}
KALA_UNITS = {"Sun": 30, "Moon": 16, "Mars": 6, "Mercury": 8, "Jupiter": 10, "Venus": 12, "Saturn": 1}
AL_TRAITS = {"Sun": "authoritative", "Moon": "nurturing", "Mars": "dynamic", "Mercury": "intellectual", "Jupiter": "wise", "Venus": "stable", "Saturn": "disciplined"}

EXALTED_SIGNS = {"Sun": 1, "Moon": 2, "Mars": 10, "Mercury": 6, "Jupiter": 4, "Venus": 12, "Saturn": 7}
DEBILITATED_SIGNS = {"Sun": 7, "Moon": 8, "Mars": 4, "Mercury": 12, "Jupiter": 10, "Venus": 6, "Saturn": 1}

YOGAKARAKA_MAP = {
    2: "Saturn",  # Taurus
    4: "Mars",    # Cancer
    5: "Mars",    # Leo
    7: "Saturn",  # Libra
    10: "Venus",  # Capricorn
    11: "Venus"   # Aquarius
}

def get_tz_offset(tz_name):
    offsets = {"Asia/Kolkata": 5.5, "UTC": 0.0, "America/New_York": -5.0, "America/Los_Angeles": -8.0, "Europe/London": 0.0}
    return offsets.get(tz_name, 0.0)

# ── Email Validation & Helpers ───────────────────────────────────────────────
def is_valid_email(email):
    return re.match(r"^[^\s@]+@[^\s@]+\.[^\s@]+$", email) is not None

def send_reset_email(user_email, token):
    reset_url = url_for('login_page', token=token, _external=True)
    msg = MIMEText(f"To reset your password, visit the following link:\n\n{reset_url}\n\nIf you did not make this request, simply ignore this email.")
    msg['Subject'] = "Password Reset Request - Astro Vault"
    msg['From'] = MAIL_USERNAME or "noreply@astrovault.com"
    msg['To'] = user_email

    if MAIL_USERNAME and MAIL_PASSWORD:
        try:
            server = smtplib.SMTP(MAIL_SERVER, MAIL_PORT)
            server.starttls()
            server.login(MAIL_USERNAME, MAIL_PASSWORD)
            server.send_message(msg)
            server.quit()
        except Exception as e: print(f"Failed to send email: {e}")
    else:
        print("\n" + "="*50)
        print(f"📧 MOCK EMAIL SENT TO: {user_email}")
        print(f"🔗 CLICK TO RESET: {reset_url}")
        print("="*50 + "\n")

# ── Authentication Routes ────────────────────────────────────────────────────
@app.route("/login_page")
def login_page():
    if current_user.is_authenticated: return redirect(url_for('index'))
    return render_template("login.html")

@app.route("/register", methods=["POST"])
def register():
    data = request.json
    email = data.get('email', '').strip().lower()
    
    if not is_valid_email(email):
        return jsonify({"success": False, "error": "Not a valid email address."})
        
    if User.query.filter_by(email=email).first(): 
        return jsonify({"success": False, "error": "Email already registered."})
        
    hashed_pw = generate_password_hash(data['password'], method='pbkdf2:sha256')
    db.session.add(User(email=email, password=hashed_pw))
    db.session.commit()
    return jsonify({"success": True})

@app.route("/login", methods=["POST"])
def login():
    data = request.json
    email = data.get('email', '').strip().lower()
    
    if not is_valid_email(email):
        return jsonify({"success": False, "error": "Not a valid email address."})

    user = User.query.filter_by(email=email).first()
    if user and check_password_hash(user.password, data['password']):
        login_user(user)
        return jsonify({"success": True})
    return jsonify({"success": False, "error": "Invalid email or password."})

@app.route("/forgot-password", methods=["POST"])
def forgot_password():
    data = request.json
    email = data.get('email', '').strip().lower()
    
    if not is_valid_email(email):
        return jsonify({"success": False, "error": "Not a valid email address."})

    user = User.query.filter_by(email=email).first()
    if user:
        token = serializer.dumps(user.email, salt='password-reset-salt')
        send_reset_email(user.email, token)
    return jsonify({"success": True, "message": "If the email exists, a reset link has been sent."})

@app.route("/reset-password", methods=["POST"])
def reset_password():
    data = request.json
    try:
        email = serializer.loads(data['token'], salt='password-reset-salt', max_age=3600)
    except:
        return jsonify({"success": False, "error": "The reset link is invalid or has expired."})
    
    user = User.query.filter_by(email=email).first()
    if not user: return jsonify({"success": False, "error": "User not found."})
    
    user.password = generate_password_hash(data['new_password'], method='pbkdf2:sha256')
    db.session.commit()
    return jsonify({"success": True})

@app.route("/logout")
@login_required
def logout():
    logout_user()
    return redirect(url_for('login_page'))

# ── App Routes ───────────────────────────────────────────────────────────────
@app.route("/")
@login_required
def index(): return render_template("index.html")

@app.route("/api/history", methods=["GET"])
@login_required
def get_history():
    charts = BirthChartEntry.query.filter_by(user_id=current_user.id).order_by(BirthChartEntry.id.desc()).all()
    unique_h, seen = [], set()
    for c in charts:
        if c.name.strip().lower() not in seen:
            unique_h.append({"name": c.name, "sun": c.sun_sign, "moon": c.moon_sign, "rising": c.rising_sign})
            seen.add(c.name.strip().lower())
    return jsonify(unique_h)

@app.route("/api/get-chart/<name>", methods=["GET"])
@login_required
def get_chart_by_name(name):
    entry = BirthChartEntry.query.filter_by(user_id=current_user.id, name=name).order_by(BirthChartEntry.id.desc()).first()
    if not entry: return jsonify({"success": False})
    return jsonify({"success": True, "inputs": {"name": entry.name, "birth_date": entry.birth_date, "birth_time": entry.birth_time, "city": entry.city, "timezone": entry.timezone}, "data": json.loads(entry.chart_data)})

@app.route("/api/latest-chart", methods=["GET"])
@login_required
def get_latest_chart():
    entry = BirthChartEntry.query.filter_by(user_id=current_user.id).order_by(BirthChartEntry.id.desc()).first()
    if not entry: return jsonify({"success": False})
    return jsonify({"success": True, "inputs": {"name": entry.name, "birth_date": entry.birth_date, "birth_time": entry.birth_time, "city": entry.city, "timezone": entry.timezone}, "data": json.loads(entry.chart_data)})

@app.route("/api/clear-data", methods=["POST"])
@login_required
def clear_data():
    BirthChartEntry.query.filter_by(user_id=current_user.id).delete()
    OptimalLocation.query.filter_by(user_id=current_user.id).delete()
    AnalyzedLocation.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()
    return jsonify({"success": True})

@app.route("/api/affirmations/categories", methods=["GET"])
def get_categories():
    cats = {k: {"label": v["label"], "emoji": v["emoji"]} for k,v in AFFIRMATIONS_BANK.items()}
    return jsonify({"success": True, "categories": cats})

@app.route("/api/affirmations", methods=["POST"])
def get_affirmations():
    data = request.json or {}
    selected_cats = data.get("categories", list(AFFIRMATIONS_BANK.keys()))
    pool = [a for c in selected_cats if c in AFFIRMATIONS_BANK for a in AFFIRMATIONS_BANK[c]["affirmations"]]
    if not pool: return jsonify({"success": False, "error": "No affirmations found"}), 400
    count = min(int(data.get("count", 10)), len(pool))
    return jsonify({"success": True, "affirmations": random.sample(pool, count)})

@app.route("/api/astro-map", methods=["POST"])
@login_required
def get_astro_map():
    data = request.json or {}
    try:
        y, m, d = map(int, data['birth_date'].split("-"))
        hr, mn = map(int, data['birth_time'].split(":"))
        geolocator = Nominatim(user_agent="v_astro")
        loc = geolocator.geocode(data['city'], addressdetails=True, timeout=10)
        if not loc: return jsonify({"success": False, "error": "City not found."}), 400
        country_code = loc.raw.get('address', {}).get('country_code', 'US').upper()
        clean_city = data['city'].split(',')[0].strip()
        payload = {
            "subject": {"name": data.get("name", "User"), "birth_data": {"year": y, "month": m, "day": d, "hour": hr, "minute": mn, "city": clean_city, "country_code": country_code}},
            "map_options": {"planets": ["Sun", "Moon", "Venus", "Mars", "Jupiter", "Saturn", "Mercury"]},
            "visual_options": {"theme": data.get("theme", "dark"), "language": "en"},
            "render_options": {"format": "svg"}
        }
        headers = {"Content-Type": "application/json", "ASTROCARTOGRAPHY_API_KEY": os.getenv("ASTROCARTOGRAPHY_API_KEY")}
        res = requests.post("https://api.astrology-api.io/api/v3/astrocartography/render", headers=headers, json=payload)
        if res.status_code == 200: return jsonify({"success": True, "svg": res.text})
        else: return jsonify({"success": False, "error": f"Map API Error: {res.text}"}), res.status_code
    except Exception as e: return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/optimal-locations", methods=["POST"])
@login_required
def get_optimal_locations():
    data = request.json or {}
    try:
        birth_sig = f"{data.get('name')}-{data.get('birth_date')}-{data.get('city')}"
        life_area = data.get("life_area", "career")
        existing = OptimalLocation.query.filter_by(user_id=current_user.id, birth_sig=birth_sig, life_area=life_area).first()
        if existing: return jsonify({"success": True, "data": json.loads(existing.data)})
        y, m, d = map(int, data['birth_date'].split("-"))
        hr, mn = map(int, data['birth_time'].split(":"))
        geolocator = Nominatim(user_agent="v_astro")
        loc = geolocator.geocode(data['city'], addressdetails=True, timeout=10)
        if not loc: return jsonify({"success": False, "error": "City not found."}), 400
        country_code = loc.raw.get('address', {}).get('country_code', 'US').upper()
        clean_city = data['city'].split(',')[0].strip()
        payload = {
            "subject": {"name": data.get("name", "User"), "birth_data": {"year": y, "month": m, "day": d, "hour": hr, "minute": mn, "city": clean_city, "country_code": country_code}},
            "search_criteria": {"life_area": life_area, "min_score": 6},
            "location_filters": {"min_population": 500000},
            "result_options": {"limit": 5},
            "language": "en"
        }
        headers = {"Content-Type": "application/json", "Authorization": "Bearer ask_446173755ff6463d878f191db5b471bb004b7e43f3208000f20a5c42223505b3"}
        res = requests.post("https://api.astrology-api.io/api/v3/astrocartography/search-locations", headers=headers, json=payload)
        if res.status_code == 200:
            db.session.add(OptimalLocation(user_id=current_user.id, birth_sig=birth_sig, life_area=life_area, data=json.dumps(res.json())))
            db.session.commit()
            return jsonify({"success": True, "data": res.json()})
        else: return jsonify({"success": False, "error": f"API Error: {res.text}"}), res.status_code
    except Exception as e: return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/analyze-location", methods=["POST"])
@login_required
def analyze_location():
    data = request.json or {}
    try:
        birth_sig = f"{data.get('name')}-{data.get('birth_date')}-{data.get('city')}"
        target_city = data.get("target_city", "").strip()
        if not target_city: return jsonify({"success": False, "error": "Target city required."}), 400
        existing = AnalyzedLocation.query.filter_by(user_id=current_user.id, birth_sig=birth_sig, target_city=target_city.lower()).first()
        if existing: return jsonify({"success": True, "data": json.loads(existing.data)})
        y, m, d = map(int, data['birth_date'].split("-"))
        hr, mn = map(int, data['birth_time'].split(":"))
        geolocator = Nominatim(user_agent="v_astro")
        b_loc = geolocator.geocode(data['city'], addressdetails=True, timeout=10)
        b_country = b_loc.raw.get('address', {}).get('country_code', 'US').upper() if b_loc else 'US'
        b_clean_city = data['city'].split(',')[0].strip()
        t_loc = geolocator.geocode(target_city, addressdetails=True, timeout=10)
        if not t_loc: return jsonify({"success": False, "error": "Target City not found."}), 400
        t_country = t_loc.raw.get('address', {}).get('country_code', 'US').upper()
        t_clean_city = target_city.split(',')[0].strip()
        payload = {
            "subject": {"name": data.get("name", "User"), "birth_data": {"year": y, "month": m, "day": d, "hour": hr, "minute": mn, "city": b_clean_city, "country_code": b_country}},
            "location": {"city": t_clean_city, "country_code": t_country},
            "analysis_options": {"orb_tolerance": 2, "include_minor_aspects": False},
            "language": "en"
        }
        headers = {"Content-Type": "application/json", "Authorization": "Bearer ask_446173755ff6463d878f191db5b471bb004b7e43f3208000f20a5c42223505b3"}
        res = requests.post("https://api.astrology-api.io/api/v3/astrocartography/location-analysis", headers=headers, json=payload)
        if res.status_code == 200: 
            db.session.add(AnalyzedLocation(user_id=current_user.id, birth_sig=birth_sig, target_city=target_city.lower(), data=json.dumps(res.json())))
            db.session.commit()
            return jsonify({"success": True, "data": res.json()})
        else: return jsonify({"success": False, "error": f"API Error: {res.text}"}), res.status_code
    except Exception as e: return jsonify({"success": False, "error": str(e)}), 500

@app.route("/api/birth-chart", methods=["POST"])
@login_required
def birth_chart():
    data = request.json or {}
    try:
        y, m, d = map(int, data['birth_date'].split("-"))
        hr, mn = map(int, data['birth_time'].split(":"))
        loc = Nominatim(user_agent="v_astro").geocode(data['birth_city'], timeout=10)
        if not loc: return jsonify({"success": False, "error": "City not found"}), 400

        headers = {'Content-Type': 'application/json', 'x-api-key': ASTRO_API_KEY}
        payload = {"year": y, "month": m, "date": d, "hours": hr, "minutes": mn, "seconds": 0, "latitude": loc.latitude, "longitude": loc.longitude, "timezone": get_tz_offset(data.get('timezone', 'Asia/Kolkata')), "settings": {"observation_point": "topocentric", "ayanamsha": "lahiri"}}
        res_planets = requests.post(f"{BASE_URL}/planets", headers=headers, json=payload).json()
        out_p = res_planets.get("output", [])
        planets_raw = out_p[1] if isinstance(out_p, list) and len(out_p) > 1 else out_p
        
        if not planets_raw or "Ascendant" not in planets_raw:
            return jsonify({"success": False, "error": "API response invalid"}), 500
        
        asc_sign_num = planets_raw.get("Ascendant", {}).get("current_sign", 1)
        asc_deg = planets_raw.get("Ascendant", {}).get("normDegree", 0) % 30
        asc_abs = (asc_sign_num - 1) * 30 + asc_deg

        sun_abs = 0
        if "Sun" in planets_raw:
            sun_sign = planets_raw["Sun"].get("current_sign", 1)
            sun_deg = planets_raw["Sun"].get("normDegree", 0) % 30
            sun_abs = (sun_sign - 1) * 30 + sun_deg

        def get_d2_sign(sn, deg): return (5 if deg < 15 else 4) if (sn % 2 != 0) else (4 if deg < 15 else 5)
        def get_d3_sign(sn, deg): return sn if deg < 10 else (count_houses(sn, 5) if deg < 20 else count_houses(sn, 9))
        def get_d6_sign(sn, deg): return count_houses(sn, int(deg // 5) + 1)
        def get_d7_sign(sn, deg): return count_houses(sn if (sn % 2 != 0) else count_houses(sn, 7), int(deg // (30/7)) + 1)
        def get_d9_sign(sn, deg): return count_houses({1:1, 5:1, 9:1, 2:10, 6:10, 10:10, 3:7, 7:7, 11:7}.get(sn, 4), int(deg // (30/9)) + 1)
        def get_d10_sign(sn, deg): return count_houses(sn if (sn % 2 != 0) else count_houses(sn, 9), int(deg // 3) + 1)
        def get_d12_sign(sn, deg): return count_houses(sn, int(deg // 2.5) + 1)
        def get_d30_sign(sn, deg):
            if sn % 2 != 0:
                if deg < 5: return 1 
                elif deg < 10: return 11 
                elif deg < 18: return 9 
                elif deg < 25: return 3 
                else: return 7 
            else:
                if deg < 5: return 2 
                elif deg < 12: return 6 
                elif deg < 20: return 12 
                elif deg < 25: return 10 
                else: return 8 

        d2_a, d3_a, d6_a, d7_a, d9_a, d10_a, d12_a, d30_a = get_d2_sign(asc_sign_num, asc_deg), get_d3_sign(asc_sign_num, asc_deg), get_d6_sign(asc_sign_num, asc_deg), get_d7_sign(asc_sign_num, asc_deg), get_d9_sign(asc_sign_num, asc_deg), get_d10_sign(asc_sign_num, asc_deg), get_d12_sign(asc_sign_num, asc_deg), get_d30_sign(asc_sign_num, asc_deg)

        def format_p(key, mode='d1'):
            p = planets_raw.get(key, {})
            sn = p.get("current_sign", 1)
            deg = p.get("normDegree", 0) % 30
            
            if mode == 'd2': h_s, a_s = get_d2_sign(sn, deg), d2_a
            elif mode == 'd3': h_s, a_s = get_d3_sign(sn, deg), d3_a
            elif mode == 'd6': h_s, a_s = get_d6_sign(sn, deg), d6_a
            elif mode == 'd7': h_s, a_s = get_d7_sign(sn, deg), d7_a
            elif mode == 'd9': h_s, a_s = get_d9_sign(sn, deg), d9_a
            elif mode == 'd10': h_s, a_s = get_d10_sign(sn, deg), d10_a
            elif mode == 'd12': h_s, a_s = get_d12_sign(sn, deg), d12_a
            elif mode == 'd30': h_s, a_s = get_d30_sign(sn, deg), d30_a
            elif mode == 'lmh': h_s, a_s = get_mandook_hora_sign(sn, deg), get_mandook_hora_sign(asc_sign_num, asc_deg)
            else: h_s, a_s = sn, asc_sign_num

            p_n = key
            
            # ✨ Vargottam Logic (RESTRICTED TO D-1 AND D-9) ✨
            if mode in ['d1', 'd9'] and sn == get_d9_sign(sn, deg):
                p_n += ' <span style="color:#a78bfa; font-weight:bold; font-size:1.1em;" title="Vargottam (Same sign in D-1 & D-9)">Ⓥ</span>'
            
            # ✨ COMBUST LOGIC (ONLY FOR D-1) ✨
            if mode == 'd1' and key not in ["Sun", "Rahu", "Ketu", "Lagna"] and "Sun" in planets_raw:
                p_abs = (sn - 1) * 30 + deg
                diff = abs(p_abs - sun_abs)
                diff = min(diff, 360 - diff)
                if diff <= 8.0:
                    p_n += ' <span style="color:#f87171; font-size:1.2em;" title="Combust (Weakened, within 8° of Sun)">🔥</span>'

            # Retrograde
            if str(p.get("isRetro", "")).lower() == "true" or p.get("isRetro") is True:
                p_n += " (R)"

            # Exaltation & Debilitation Arrows
            if key in EXALTED_SIGNS and h_s == EXALTED_SIGNS[key]:
                p_n += ' <span style="color:#34d399; font-weight:900; font-size:1.3em;" title="Exalted">↑</span>'
            elif key in DEBILITATED_SIGNS and h_s == DEBILITATED_SIGNS[key]:
                p_n += ' <span style="color:#f87171; font-weight:900; font-size:1.3em;" title="Debilitated">↓</span>'
                
            return {"name": p_n, "sign": RASHI_DATA.get(h_s, "Unknown"), "degree": round(deg, 2), "house": ((h_s - a_s + 12) % 12) + 1}

        def build_set(mode):
            lagna_map = {
                'd1': asc_sign_num, 'd2': d2_a, 'd3': d3_a, 'd6': d6_a, 'd7': d7_a, 'd9': d9_a, 
                'd10': d10_a, 'd12': d12_a, 'd30': d30_a, 'lmh': get_mandook_hora_sign(asc_sign_num, asc_deg)
            }
            
            lag_name = "Lagna"
            # Add Vargottam indicator to Lagna if applicable (RESTRICTED TO D-1 AND D-9)
            if mode in ['d1', 'd9'] and asc_sign_num == get_d9_sign(asc_sign_num, asc_deg):
                lag_name += ' <span style="color:#a78bfa; font-weight:bold; font-size:1.1em;" title="Vargottam (Same sign in D-1 & D-9)">Ⓥ</span>'
                
            p_dict = {"Lagna": {"name": lag_name, "sign": RASHI_DATA.get(lagna_map.get(mode, asc_sign_num), "Unknown"), "degree": round(asc_deg, 2), "house": 1}}
            for k in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
                if k in planets_raw: p_dict[k] = format_p(k, mode)
            return p_dict

        # ✨ YOGA EVALUATION LOGIC ✨
        def get_yogas(mode):
            yogas = []
            pos = {}
            for p in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
                if p not in planets_raw: continue
                sn = planets_raw[p]["current_sign"]
                deg = planets_raw[p]["normDegree"] % 30
                if mode == 'd1': 
                    h_s = sn
                    a_s = asc_sign_num
                elif mode == 'd9': 
                    h_s = get_d9_sign(sn, deg)
                    a_s = d9_a
                
                house = ((h_s - a_s + 12) % 12) + 1
                pos[p] = {"sign": h_s, "house": house}
                
            def is_kendra(h): return h in [1, 4, 7, 10]
            
            # Pancha Mahapurusha Yogas
            if "Mars" in pos and is_kendra(pos["Mars"]["house"]) and pos["Mars"]["sign"] in [1, 8, 10]:
                yogas.append({"name": "Ruchaka Yoga", "desc": "Mars in a Kendra and in its own/exalted sign (Aries, Scorpio, Capricorn). Brings courage, leadership, and athletic prowess."})
            if "Mercury" in pos and is_kendra(pos["Mercury"]["house"]) and pos["Mercury"]["sign"] in [3, 6]:
                yogas.append({"name": "Bhadra Yoga", "desc": "Mercury in a Kendra and in its own/exalted sign (Gemini, Virgo). Brings intellect, communication skills, and business acumen."})
            if "Jupiter" in pos and is_kendra(pos["Jupiter"]["house"]) and pos["Jupiter"]["sign"] in [4, 9, 12]:
                yogas.append({"name": "Hamsa Yoga", "desc": "Jupiter in a Kendra and in its own/exalted sign (Cancer, Sagittarius, Pisces). Brings wisdom, purity, and spiritual elevation."})
            if "Venus" in pos and is_kendra(pos["Venus"]["house"]) and pos["Venus"]["sign"] in [2, 7, 12]:
                yogas.append({"name": "Malavya Yoga", "desc": "Venus in a Kendra and in its own/exalted sign (Taurus, Libra, Pisces). Brings luxury, artistic talent, and charm."})
            if "Saturn" in pos and is_kendra(pos["Saturn"]["house"]) and pos["Saturn"]["sign"] in [7, 10, 11]:
                yogas.append({"name": "Shasha Yoga", "desc": "Saturn in a Kendra and in its own/exalted sign (Libra, Capricorn, Aquarius). Brings discipline, power, and mastery over masses."})
                
            # Other Key Yogas
            if "Jupiter" in pos and "Moon" in pos:
                if (pos["Jupiter"]["house"] - pos["Moon"]["house"]) % 12 in [0, 3, 6, 9]:
                    yogas.append({"name": "Gajakesari Yoga", "desc": "Jupiter and Moon in mutual Kendra. Brings intelligence, prosperity, and a lasting reputation."})
            
            if "Moon" in pos and "Mars" in pos and pos["Moon"]["house"] == pos["Mars"]["house"]:
                yogas.append({"name": "Shashi-Mangal Yoga", "desc": "Moon and Mars conjoined in the same house. Brings dynamic energy, financial drive, and a restless mind."})
                
            if "Mercury" in pos and "Venus" in pos and pos["Mercury"]["house"] == pos["Venus"]["house"]:
                yogas.append({"name": "Lakshmi-Narayana Yoga", "desc": "Mercury and Venus conjoined in the same house. Brings artistic brilliance, eloquence, and financial success."})
                
            if "Sun" in pos and "Mercury" in pos and pos["Sun"]["house"] == pos["Mercury"]["house"]:
                yogas.append({"name": "Budhaditya Yoga", "desc": "Sun and Mercury conjoined in the same house. Brings sharp intelligence, analytical skills, and expressiveness."})
                
            # Vish Yoga
            if "Saturn" in pos and "Moon" in pos:
                sat_house = pos["Saturn"]["house"]
                moon_house = pos["Moon"]["house"]
                sat_to_moon = ((moon_house - sat_house + 12) % 12) + 1

                if sat_to_moon == 1:
                    yogas.append({"name": "Vish Yoga (Conjunction)", "desc": "Saturn and Moon are conjoined in the same house. This can bring emotional heaviness, intense discipline, and a serious mindset."})
                elif sat_to_moon == 7:
                    yogas.append({"name": "Vish Yoga (Mutual Aspect)", "desc": "Saturn and Moon are in mutual aspect (7th from each other). Creates a push-pull dynamic between duty and emotion."})
                elif sat_to_moon in [3, 10]:
                    asp_str = "3rd" if sat_to_moon == 3 else "10th"
                    yogas.append({"name": f"Vish Yoga (Saturn's {asp_str} Aspect)", "desc": f"Saturn casts its special {asp_str} aspect onto the Moon. A milder form of Vish Yoga causing emotional restriction or periods of detachment."})

            # Veshi & Ubhayachari Yoga
            if "Sun" in pos:
                s_house = pos["Sun"]["house"]
                second_from_sun = (s_house % 12) + 1
                twelfth_from_sun = ((s_house - 2 + 12) % 12) + 1
                
                valid_p = ["Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
                veshi_planets = [p for p in valid_p if p in pos and pos[p]["house"] == second_from_sun]
                voshi_planets = [p for p in valid_p if p in pos and pos[p]["house"] == twelfth_from_sun]
                
                if veshi_planets and voshi_planets:
                    all_p = veshi_planets + voshi_planets
                    yogas.append({
                        "name": "Ubhayachari Yoga", 
                        "desc": f"Planets ({', '.join(all_p)}) placed in both the 2nd and 12th houses from the Sun (excluding Moon, Rahu, Ketu). Brings eloquence, steady wealth, fame, and a balanced, prominent position in society."
                    })
                elif veshi_planets:
                    yogas.append({"name": "Veshi Yoga", "desc": f"Planets ({', '.join(veshi_planets)}) placed in the 2nd house from the Sun. Brings wealth, status, and a prominent position in society."})
            
            # Saraswati Yoga
            if "Jupiter" in pos and "Mercury" in pos and "Venus" in pos:
                valid_houses = [1, 2, 4, 5, 7, 9, 10]
                jup_strong_signs = [1, 4, 5, 8, 9, 12] # Exalted, Own, or Friendly
                if pos["Jupiter"]["house"] in valid_houses and pos["Mercury"]["house"] in valid_houses and pos["Venus"]["house"] in valid_houses:
                    if pos["Jupiter"]["sign"] in jup_strong_signs:
                        yogas.append({"name": "Saraswati Yoga", "desc": "Jupiter, Mercury, and Venus are in Kendra, Trikona, or 2nd house, with Jupiter strongly placed. Brings high intellect, wisdom, and artistic/academic brilliance."})

            # Chaturgrahi Yoga
            house_counts = {}
            for p, d in pos.items():
                house_counts[d["house"]] = house_counts.get(d["house"], 0) + 1
            for h, count in house_counts.items():
                if count >= 4:
                    yogas.append({"name": f"Chaturgrahi Yoga (House {h})", "desc": "Four or more planets conjoined in a single house. Creates intense, concentrated energy in that area of life."})
                    
            # Parivartan Yoga
            planets_to_check = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
            exchanges = []
            for i in range(len(planets_to_check)):
                for j in range(i+1, len(planets_to_check)):
                    p1 = planets_to_check[i]
                    p2 = planets_to_check[j]
                    if p1 in pos and p2 in pos:
                        p1_sign = pos[p1]["sign"]
                        p2_sign = pos[p2]["sign"]
                        if SIGN_LORDS.get(p1_sign) == p2 and SIGN_LORDS.get(p2_sign) == p1:
                            exchanges.append(f"{p1} & {p2}")
            for ex in exchanges:
                yogas.append({"name": f"Parivartan Yoga ({ex})", "desc": "Two planets exchange signs. They deeply influence each other, linking the themes of their respective houses."})
                
            return yogas

        fin_al = calculate_arudha_lagna(asc_sign_num, planets_raw.get(SIGN_LORDS[asc_sign_num], {}).get("current_sign", 1))
        h12_s = count_houses(asc_sign_num, 12)
        l12_p = planets_raw.get(SIGN_LORDS[h12_s], {}).get("current_sign", 1)
        ul_s = calculate_upapada_lagna(asc_sign_num, l12_p)
        
        # Bhrighu Bindu
        m_a = (planets_raw.get("Moon",{}).get("current_sign",1)-1)*30 + planets_raw.get("Moon",{}).get("normDegree",0)
        r_a = (planets_raw.get("Rahu",{}).get("current_sign",1)-1)*30 + planets_raw.get("Rahu",{}).get("normDegree",0)
        bb_a = (r_a + ((m_a - r_a) % 360 / 2)) % 360
        bb_sign_num = int(bb_a // 30) + 1
        bb_house = ((bb_sign_num - asc_sign_num + 12) % 12) + 1
        
        # Part of Fortune
        pof_abs, pof_birth_type = calculate_part_of_fortune(asc_abs, m_a, sun_abs)
        pof_sign_num = int(pof_abs // 30) + 1
        pof_house = ((pof_sign_num - asc_sign_num + 12) % 12) + 1

        # ── Karakamsha Lagna ──────────────────────────────────────────────────────
        # Step 1: Find Atmakaraka = planet with highest degree (excluding Rahu/Ketu)
        ak_candidates = sorted(
            [{"planet": k, "degree": planets_raw[k].get("normDegree", 0) % 30}
             for k in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"]
             if k in planets_raw],
            key=lambda x: x["degree"], reverse=True
        )
        ak_planet_name = ak_candidates[0]["planet"] if ak_candidates else "Sun"

        # Step 2: Find AK's sign in D-9 (Navamsha)
        ak_d1_sign = planets_raw[ak_planet_name]["current_sign"]
        ak_d1_deg  = planets_raw[ak_planet_name]["normDegree"] % 30
        karakamsha_sign = get_d9_sign(ak_d1_sign, ak_d1_deg)

        # Step 3: Build Karakamsha chart — D-1 planets re-housed from Karakamsha Lagna
        def build_karakamsha_set():
            kl = karakamsha_sign
            p_dict = {"Lagna": {"name": "Karakamsha Lagna", "sign": RASHI_DATA.get(kl, "Unknown"), "degree": 0.0, "house": 1}}
            for k in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]:
                if k not in planets_raw: continue
                p  = planets_raw[k]
                sn  = p.get("current_sign", 1)
                deg = p.get("normDegree", 0) % 30
                p_n = k
                if str(p.get("isRetro", "")).lower() == "true" or p.get("isRetro") is True:
                    p_n += " (R)"
                if k in EXALTED_SIGNS and sn == EXALTED_SIGNS[k]:
                    p_n += ' <span style="color:#34d399; font-weight:900; font-size:1.3em;" title="Exalted">↑</span>'
                elif k in DEBILITATED_SIGNS and sn == DEBILITATED_SIGNS[k]:
                    p_n += ' <span style="color:#f87171; font-weight:900; font-size:1.3em;" title="Debilitated">↓</span>'
                house = ((sn - kl + 12) % 12) + 1
                p_dict[k] = {"name": p_n, "sign": RASHI_DATA.get(sn, "Unknown"), "degree": round(deg, 2), "house": house}
            return p_dict

        d2_planets_dict = build_set('d2')
        sun_p, moon_p = [], []
        for k, v in d2_planets_dict.items():
            if "Lagna" in k: continue
            if "Simha" in v['sign']: sun_p.append(k.split(' ')[0])
            elif "Karka" in v['sign']: moon_p.append(k.split(' ')[0])
            
        uma_shambhu = {
            "sun_count": len(sun_p), "moon_count": len(moon_p),
            "sun_planets": sun_p, "moon_planets": moon_p,
            "dominance": "Sun" if len(sun_p) > len(moon_p) else ("Moon" if len(moon_p) > len(sun_p) else "Balanced")
        }

        full_payload = {
            "chart": {"sun_sign": RASHI_DATA[planets_raw['Sun']['current_sign']], "moon_sign": RASHI_DATA[planets_raw['Moon']['current_sign']], "rising_sign": RASHI_DATA[asc_sign_num], "planets": build_set('d1')},
            "d2_chart": {"sun_sign": RASHI_DATA[get_d2_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d2_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d2_a], "planets": build_set('d2')},
            "d3_chart": {"sun_sign": RASHI_DATA[get_d3_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d3_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d3_a], "planets": build_set('d3')},
            "d6_chart": {"sun_sign": RASHI_DATA[get_d6_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d6_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d6_a], "planets": build_set('d6')},
            "d7_chart": {"sun_sign": RASHI_DATA[get_d7_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d7_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d7_a], "planets": build_set('d7')},
            "d9_chart": {"sun_sign": RASHI_DATA[get_d9_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d9_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d9_a], "planets": build_set('d9')},
            "d10_chart": {"sun_sign": RASHI_DATA[get_d10_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d10_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d10_a], "planets": build_set('d10')},
            "d12_chart": {"sun_sign": RASHI_DATA[get_d12_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d12_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d12_a], "planets": build_set('d12')},
            "d30_chart": {"sun_sign": RASHI_DATA[get_d30_sign(planets_raw['Sun']['current_sign'], planets_raw['Sun']['normDegree']%30)], "moon_sign": RASHI_DATA[get_d30_sign(planets_raw['Moon']['current_sign'], planets_raw['Moon']['normDegree']%30)], "rising_sign": RASHI_DATA[d30_a], "planets": build_set('d30')},
            "lmh_chart": {"sun_sign": RASHI_DATA[count_houses(planets_raw['Sun']['current_sign'], 11) if (planets_raw['Sun']['normDegree']%30)>=15 else planets_raw['Sun']['current_sign']], "moon_sign": RASHI_DATA[count_houses(planets_raw['Moon']['current_sign'], 11) if (planets_raw['Moon']['normDegree']%30)>=15 else planets_raw['Moon']['current_sign']], "rising_sign": RASHI_DATA[get_mandook_hora_sign(asc_sign_num, asc_deg)], "planets": build_set('lmh')},
            "jaimini_chart": [{**p, "karaka": ["Atmakaraka (AK)", "Amatyakaraka (AmK)", "Bhratrukaraka (BK)", "Matrukaraka (MK)", "Putrakaraka (PK)", "Gnatikaraka (GK)", "Darakaraka (DK)"][i]} for i, p in enumerate(sorted([{"planet": k, "degree": round(planets_raw[k].get("normDegree", 0) % 30, 2), "sign": RASHI_DATA.get(planets_raw[k].get("current_sign", 1))} for k in ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn"] if k in planets_raw], key=lambda x: x["degree"], reverse=True)) if i < 7],
            "yogakaraka": YOGAKARAKA_MAP.get(asc_sign_num, "None"),
            "yogas": {"d1": get_yogas('d1'), "d9": get_yogas('d9')},
            "indu_lagna": {"indu_lagna_sign": RASHI_DATA.get(count_houses(planets_raw.get("Moon", {}).get("current_sign", 1), (KALA_UNITS[SIGN_LORDS[count_houses(asc_sign_num, 9)]] + KALA_UNITS[SIGN_LORDS[count_houses(planets_raw.get("Moon", {}).get("current_sign", 1), 9)]]) % 12 or 12), "Unknown").split("(")[-1].replace(")","")},
            "arudha_lagna": {"final_al_sign": RASHI_DATA.get(fin_al, "Unknown").split("(")[-1].replace(")",""), "final_al_house": ((fin_al - asc_sign_num + 12) % 12) + 1},
            "upapada_lagna": {"ul_sign": RASHI_DATA[ul_s].split("(")[-1].replace(")","")},
            "bhrighu_bindu": {"sign": RASHI_DATA.get(bb_sign_num, "Unknown").split("(")[-1].replace(")",""), "degree": round(bb_a % 30, 2), "house": bb_house},
            "part_of_fortune": {"sign": RASHI_DATA.get(pof_sign_num, "Unknown").split("(")[-1].replace(")",""), "degree": round(pof_abs % 30, 2), "house": pof_house, "birth_type": pof_birth_type},
            "uma_shambhu": uma_shambhu,
            "karakamsha_lagna": {
                "ak_planet": ak_planet_name,
                "sign": RASHI_DATA.get(karakamsha_sign, "Unknown").split("(")[-1].replace(")","")
            },
            "karakamsha_chart": {
                "sun_sign": RASHI_DATA[planets_raw['Sun']['current_sign']],
                "moon_sign": RASHI_DATA[planets_raw['Moon']['current_sign']],
                "rising_sign": RASHI_DATA[karakamsha_sign],
                "planets": build_karakamsha_set()
            },
            "interpretation": f"<h3>Blueprint for {data['name']}</h3><p>🌟 Lagna: {RASHI_DATA.get(asc_sign_num, 'Unknown').split('(')[-1].replace(')','')}</p>"
        }
        db.session.add(BirthChartEntry(user_id=current_user.id, name=data['name'], birth_date=data['birth_date'], birth_time=data['birth_time'], city=data['birth_city'], timezone=data.get('timezone','Asia/Kolkata'), sun_sign=full_payload['chart']['sun_sign'], moon_sign=full_payload['chart']['moon_sign'], rising_sign=full_payload['chart']['rising_sign'], chart_data=json.dumps(full_payload)))
        db.session.commit()
        return jsonify({"success": True, **full_payload})
    except Exception as e: return jsonify({"success": False, "error": str(e)}), 500

if __name__ == "__main__":
    exit_code = pytest.main(["test_astrology.py", "-v", "-q"])

    if exit_code == 0:
        print("\n✅ ALL TESTS PASSED. LAUNCHING ASTRO VAULT...\n")
        app.run(host="127.0.0.1", port=5050, debug=True, use_reloader=False)
    else:
        print("\n❌ TESTS FAILED. FIX BEFORE LAUNCHING.\n")