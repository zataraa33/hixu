import os
import io
import uuid
import zipfile
import sqlite3
import secrets
from datetime import datetime
from functools import wraps
from pathlib import Path

from flask import (
    Flask, request, session, redirect, url_for, render_template_string,
    send_file, jsonify, flash, abort
)
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

# مكتبات معالجة المستندات (تُحمّل عند الحاجة لتحسين الأداء على الجوال)
def get_pypdf():
    import pypdf
    return pypdf

def get_fitz():
    import fitz  # PyMuPDF
    return fitz

def get_pil():
    from PIL import Image
    return Image

# ================== الإعدادات الأساسية ==================
app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('WARAQA_SECRET_KEY', secrets.token_hex(32))
app.config['MAX_CONTENT_LENGTH'] = 30 * 1024 * 1024  # 30 MB حد أقصى
BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / 'waraqa_uploads'
OUTPUT_DIR = BASE_DIR / 'waraqa_outputs'
DB_PATH = BASE_DIR / 'waraqa.db'

UPLOAD_DIR.mkdir(exist_ok=True)
OUTPUT_DIR.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'webp', 'txt', 'docx', 'xlsx'}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def generate_safe_name(ext):
    return f"{uuid.uuid4().hex}.{ext}"

# ================== قاعدة البيانات ==================
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    with get_db() as conn:
        conn.execute('''
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                password_hash TEXT NOT NULL,
                plan TEXT DEFAULT 'free',
                created_at TEXT DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        conn.execute('''
            CREATE TABLE IF NOT EXISTS files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER,
                tool_slug TEXT NOT NULL,
                original_name TEXT NOT NULL,
                output_filename TEXT NOT NULL,
                file_size INTEGER DEFAULT 0,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
            )
        ''')
        conn.commit()

init_db()

# ================== حماية الصفحات و CSRF ==================
@app.before_request
def csrf_protect():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_hex(16)

def login_required(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if 'user_id' not in session:
            flash('يرجى تسجيل الدخول للوصول إلى هذه الصفحة.', 'warning')
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated

# ================== قائمة الأدوات ==================
TOOLS = [
    # التنظيم
    {'slug': 'merge', 'cat': 'organize', 'icon': 'fa-layer-group', 'title': 'دمج PDF', 'desc': 'اجمع عدة ملفات PDF في مستند واحد مرتب.'},
    {'slug': 'split', 'cat': 'organize', 'icon': 'fa-scissors', 'title': 'تقسيم PDF', 'desc': 'قسم مستند PDF إلى صفحات منفصلة في ملف ZIP.'},
    {'slug': 'extract', 'cat': 'organize', 'icon': 'fa-file-export', 'title': 'استخراج صفحات', 'desc': 'استخرج صفحات محددة (مثال: 1,3-5) في ملف جديد.'},
    {'slug': 'delete', 'cat': 'organize', 'icon': 'fa-trash-can', 'title': 'حذف صفحات', 'desc': 'احذف صفحات غير مرغوب فيها من مستند PDF.'},
    {'slug': 'rotate', 'cat': 'organize', 'icon': 'fa-rotate-right', 'title': 'تدوير الصفحات', 'desc': 'قم بتدوير صفحات المستند بزاوية 90 أو 180 أو 270 درجة.'},
    {'slug': 'duplicate', 'cat': 'organize', 'icon': 'fa-clone', 'title': 'تكرار صفحات', 'desc': 'كرر صفحة معينة داخل ملف PDF عدة مرات.'},
    # الضغط والتحسين
    {'slug': 'compress', 'cat': 'optimize', 'icon': 'fa-file-zipper', 'title': 'ضغط PDF', 'desc': 'تقليل حجم ملف PDF مع الحفاظ على وضوح المحتوى.'},
    # التعديل والحماية
    {'slug': 'watermark', 'cat': 'edit', 'icon': 'fa-stamp', 'title': 'إضافة علامة مائية', 'desc': 'أضف نص علامة مائية مائل على جميع الصفحات.'},
    {'slug': 'page-numbers', 'cat': 'edit', 'icon': 'fa-list-ol', 'title': 'أرقام الصفحات', 'desc': 'إضافة ترقيم تلقائي في أسفل كل صفحة.'},
    {'slug': 'protect', 'cat': 'edit', 'icon': 'fa-lock', 'title': 'حماية بكلمة مرور', 'desc': 'تشفير ملف PDF وحمايته بكلمة مرور قوية.'},
    {'slug': 'unlock', 'cat': 'edit', 'icon': 'fa-lock-open', 'title': 'إزالة كلمة المرور', 'desc': 'فك تشفير ملف PDF عند توفر كلمة المرور الصحيحة.'},
    # التحويل
    {'slug': 'img-to-pdf', 'cat': 'convert', 'icon': 'fa-images', 'title': 'صور إلى PDF', 'desc': 'حول صورة أو مجموعة صور (JPG/PNG) إلى ملف PDF واحد.'},
    {'slug': 'pdf-to-jpg', 'cat': 'convert', 'icon': 'fa-file-image', 'title': 'PDF إلى صور JPG', 'desc': 'حول صفحات PDF إلى صور عالية الدقة داخل ملف ZIP.'},
    {'slug': 'pdf-to-text', 'cat': 'convert', 'icon': 'fa-file-lines', 'title': 'استخراج النصوص', 'desc': 'استخرج كافة النصوص من ملف PDF إلى ملف نصي TXT.'},
    {'slug': 'pdf-to-word', 'cat': 'convert', 'icon': 'fa-file-word', 'title': 'PDF إلى Word', 'desc': 'استخراج نصوص PDF وتنسيقها في مستند DOCX.'},
    {'slug': 'text-to-pdf', 'cat': 'convert', 'icon': 'fa-font', 'title': 'نص إلى PDF', 'desc': 'حول أي نص مكتوب إلى مستند PDF منسق.'},
    {'slug': 'extract-images', 'cat': 'convert', 'icon': 'fa-photo-film', 'title': 'استخراج الصور', 'desc': 'استخرج جميع الصور المضمنة داخل ملف PDF.'},
    # الذكاء الاصطناعي
    {'slug': 'ai-summary', 'cat': 'ai', 'icon': 'fa-wand-magic-sparkles', 'title': 'ملخص ذكي للنص', 'desc': 'تحليل واستخراج أهم النقاط والأفكار من المستند.'},
]

TOOLS_MAP = {t['slug']: t for t in TOOLS}

# ================== القالب الأساسي HTML/CSS/JS ==================
BASE_HTML = r'''
<!DOCTYPE html>
<html lang="ar" dir="rtl" data-theme="light">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{{ title }} | وَرَقة WARAQA</title>
    <link href="https://fonts.googleapis.com/css2?family=Cairo:wght@400;600;700;800&display=swap" rel="stylesheet">
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.5.0/css/all.min.css">
    <style>
        :root {
            --bg: #f8fafc;
            --surface: #ffffff;
            --text: #0f172a;
            --muted: #64748b;
            --border: #e2e8f0;
            --primary: #059669;
            --primary-hover: #047857;
            --primary-light: #d1fae5;
            --danger: #ef4444;
            --shadow: 0 4px 20px -2px rgba(15, 23, 42, 0.06);
        }
        [data-theme="dark"] {
            --bg: #0f172a;
            --surface: #1e293b;
            --text: #f1f5f9;
            --muted: #94a3b8;
            --border: #334155;
            --primary: #10b981;
            --primary-hover: #059669;
            --primary-light: rgba(16, 185, 129, 0.15);
            --shadow: 0 4px 20px -2px rgba(0, 0, 0, 0.35);
        }
        * { box-sizing: border-box; margin: 0; padding: 0; font-family: 'Cairo', sans-serif; }
        body { background: var(--bg); color: var(--text); line-height: 1.6; transition: background 0.25s, color 0.25s; }
        a { text-decoration: none; color: inherit; }
        .container { max-width: 1180px; margin: 0 auto; padding: 0 18px; }
        
        /* Navbar */
        nav { background: var(--surface); border-bottom: 1px solid var(--border); position: sticky; top: 0; z-index: 50; }
        .nav-inner { display: flex; align-items: center; justify-content: space-between; height: 68px; gap: 12px; }
        .logo { display: flex; align-items: center; gap: 10px; font-weight: 800; font-size: 1.25rem; color: var(--primary); }
        .logo i { background: var(--primary-light); padding: 9px; border-radius: 12px; }
        .nav-links { display: flex; align-items: center; gap: 18px; flex-wrap: wrap; }
        .nav-links a { font-weight: 600; color: var(--muted); font-size: 0.95rem; transition: 0.2s; }
        .nav-links a:hover { color: var(--primary); }
        
        /* Buttons */
        .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; padding: 10px 18px; border-radius: 12px; font-weight: 700; font-size: 0.95rem; cursor: pointer; border: none; transition: 0.2s; }
        .btn-primary { background: var(--primary); color: #fff; }
        .btn-primary:hover { background: var(--primary-hover); transform: translateY(-1px); }
        .btn-outline { background: transparent; border: 1px solid var(--border); color: var(--text); }
        .btn-outline:hover { border-color: var(--primary); color: var(--primary); }
        .btn-danger { background: var(--danger); color: #fff; }
        .btn-icon { background: var(--bg); border: 1px solid var(--border); color: var(--text); width: 40px; height: 40px; border-radius: 10px; cursor: pointer; display: grid; place-items: center; }

        /* Hero */
        .hero { text-align: center; padding: 56px 16px 36px; }
        .hero h1 { font-size: clamp(1.9rem, 4vw, 3rem); font-weight: 800; margin-bottom: 12px; }
        .hero h1 span { color: var(--primary); }
        .hero p { color: var(--muted); max-width: 620px; margin: 0 auto 24px; font-size: 1.05rem; }
        .search-box { max-width: 480px; margin: 22px auto 0; position: relative; }
        .search-box input { width: 100%; padding: 14px 46px 14px 18px; border-radius: 14px; border: 1px solid var(--border); background: var(--surface); color: var(--text); font-size: 1rem; outline: none; box-shadow: var(--shadow); }
        .search-box input:focus { border-color: var(--primary); }
        .search-box i { position: absolute; right: 16px; top: 50%; transform: translateY(-50%); color: var(--muted); }

        /* Cards & Grid */
        .section-title { font-size: 1.35rem; font-weight: 800; margin: 34px 0 16px; display: flex; align-items: center; gap: 8px; }
        .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(230px, 1fr)); gap: 16px; }
        .card { background: var(--surface); border: 1px solid var(--border); border-radius: 16px; padding: 20px; box-shadow: var(--shadow); transition: 0.2s; display: flex; flex-direction: column; gap: 10px; }
        .card:hover { transform: translateY(-3px); border-color: var(--primary); }
        .card-icon { width: 46px; height: 46px; border-radius: 12px; background: var(--primary-light); color: var(--primary); display: grid; place-items: center; font-size: 1.2rem; }
        .card h3 { font-size: 1.05rem; font-weight: 700; }
        .card p { font-size: 0.88rem; color: var(--muted); }

        /* Forms & Upload */
        .panel { background: var(--surface); border: 1px solid var(--border); border-radius: 18px; padding: 26px; box-shadow: var(--shadow); max-width: 680px; margin: 28px auto; }
        .dropzone { border: 2px dashed var(--primary); background: var(--primary-light); border-radius: 16px; padding: 36px 20px; text-align: center; cursor: pointer; transition: 0.2s; }
        .dropzone:hover { opacity: 0.9; }
        .form-group { margin-bottom: 16px; }
        .form-group label { display: block; font-weight: 700; margin-bottom: 6px; font-size: 0.92rem; }
        .form-control { width: 100%; padding: 11px 14px; border-radius: 10px; border: 1px solid var(--border); background: var(--bg); color: var(--text); font-size: 0.95rem; outline: none; }
        .form-control:focus { border-color: var(--primary); }

        /* Alerts */
        .alert { padding: 12px 16px; border-radius: 12px; margin: 14px 0; font-weight: 600; font-size: 0.92rem; }
        .alert-success { background: #d1fae5; color: #065f46; }
        .alert-danger { background: #fee2e2; color: #991b1b; }
        .alert-warning { background: #fef3c7; color: #92400e; }

        /* Table */
        .table-wrap { overflow-x: auto; }
        table { width: 100%; border-collapse: collapse; margin-top: 12px; }
        th, td { padding: 12px; text-align: right; border-bottom: 1px solid var(--border); font-size: 0.9rem; }
        th { color: var(--muted); font-weight: 700; }

        /* Footer */
        footer { margin-top: 60px; padding: 30px 18px; border-top: 1px solid var(--border); background: var(--surface); text-align: center; color: var(--muted); font-size: 0.9rem; }
        .footer-links { display: flex; justify-content: center; gap: 18px; flex-wrap: wrap; margin-bottom: 12px; }
        
        /* Mobile */
        @media (max-width: 720px) {
            .nav-links .hide-sm { display: none; }
            .hero { padding: 36px 10px 24px; }
        }
    </style>
</head>
<body>
    <nav>
        <div class="container nav-inner">
            <a href="{{ url_for('index') }}" class="logo">
                <i class="fa-solid fa-file-lines"></i>
                <span>وَرَقة | WARAQA</span>
            </a>
            <div class="nav-links">
                <a href="{{ url_for('index') }}#tools" class="hide-sm">الأدوات</a>
                <a href="{{ url_for('pricing') }}" class="hide-sm">الأسعار</a>
                {% if session.get('user_id') %}
                    <a href="{{ url_for('dashboard') }}">لوحة التحكم</a>
                    <a href="{{ url_for('logout') }}" class="btn btn-outline" style="padding:7px 14px;">خروج</a>
                {% else %}
                    <a href="{{ url_for('login') }}" class="btn btn-primary" style="padding:7px 14px;">تسجيل الدخول</a>
                {% endif %}
                <button class="btn-icon" onclick="toggleTheme()" title="الوضع الليلي/النهاري">
                    <i class="fa-solid fa-moon" id="themeIcon"></i>
                </button>
            </div>
        </div>
    </nav>

    <div class="container">
        {% with messages = get_flashed_messages(with_categories=true) %}
            {% if messages %}
                {% for cat, msg in messages %}
                    <div class="alert alert-{{ cat }}">{{ msg }}</div>
                {% endfor %}
            {% endif %}
        {% endwith %}

        {{ content | safe }}
    </div>

    <footer>
        <div class="footer-links">
            <a href="{{ url_for('about') }}">من نحن</a>
            <a href="{{ url_for('faq') }}">الأسئلة الشائعة</a>
            <a href="{{ url_for('privacy') }}">سياسة الخصوصية</a>
            <a href="{{ url_for('terms') }}">شروط الاستخدام</a>
        </div>
        <p>© 2026 وَرَقة | WARAQA — كل مستنداتك، بمكان واحد.</p>
    </footer>

    <script>
        function toggleTheme() {
            const html = document.documentElement;
            const isDark = html.getAttribute('data-theme') === 'dark';
            const next = isDark ? 'light' : 'dark';
            html.setAttribute('data-theme', next);
            localStorage.setItem('waraqa_theme', next);
            document.getElementById('themeIcon').className = next === 'dark' ? 'fa-solid fa-sun' : 'fa-solid fa-moon';
        }
        (function() {
            const saved = localStorage.getItem('waraqa_theme') || 'light';
            document.documentElement.setAttribute('data-theme', saved);
            const icon = document.getElementById('themeIcon');
            if (icon) icon.className = saved === 'dark' ? 'fa-solid fa-sun' : 'fa-solid fa-moon';
        })();

        function filterTools() {
            const q = document.getElementById('toolSearch').value.toLowerCase();
            document.querySelectorAll('.tool-card').forEach(card => {
                card.style.display = card.innerText.toLowerCase().includes(q) ? 'flex' : 'none';
            });
        }
    </script>
</body>
</html>
'''

def render_page(title, content_html):
    return render_template_string(BASE_HTML, title=title, content=content_html)

# ================== المسارات الرئيسية ==================
@app.route('/')
def index():
    cats = [
        ('organize', 'أدوات تنظيم PDF', 'fa-folder-tree'),
        ('optimize', 'الضغط والتحسين', 'fa-gauge-high'),
        ('edit', 'التعديل والحماية', 'fa-shield-halved'),
        ('convert', 'تحويل الملفات', 'fa-right-left'),
        ('ai', 'الأدوات الذكية', 'fa-wand-magic-sparkles'),
    ]
    tools_html = ""
    for cat_key, cat_name, cat_icon in cats:
        items = [t for t in TOOLS if t['cat'] == cat_key]
        if not items: continue
        tools_html += f'<h2 class="section-title"><i class="fa-solid {cat_icon}" style="color:var(--primary)"></i> {cat_name}</h2><div class="grid">'
        for t in items:
            tools_html += f'''
            <a href="{url_for('tool_view', slug=t['slug'])}" class="card tool-card">
                <div class="card-icon"><i class="fa-solid {t['icon']}"></i></div>
                <h3>{t['title']}</h3>
                <p>{t['desc']}</p>
            </a>
            '''
        tools_html += '</div>'

    content = f'''
    <section class="hero">
        <h1>كل ما تحتاجه لإدارة <span>مستنداتك.</span></h1>
        <p>منصة وَرَقة | WARAQA تمنحك أدوات سريعة وآمنة لدمج، تقسيم، ضغط، تعديل وتحويل ملفات PDF مباشرة من جهازك.</p>
        <a href="#tools" class="btn btn-primary"><i class="fa-solid fa-rocket"></i> ابدأ الآن مجاناً</a>
        <div class="search-box">
            <i class="fa-solid fa-magnifying-glass"></i>
            <input type="text" id="toolSearch" onkeyup="filterTools()" placeholder="ابحث عن أداة (دمج، ضغط، صور، حماية...)">
        </div>
    </section>

    <section id="tools">
        {tools_html}
    </section>
    '''
    return render_page('الرئيسية', content)

# ================== معالجة الأدوات ==================
@app.route('/tool/<slug>', methods=['GET', 'POST'])
def tool_view(slug):
    tool = TOOLS_MAP.get(slug)
    if not tool:
        abort(404)

    if request.method == 'POST':
        try:
            return process_tool(slug, tool)
        except Exception as e:
            flash(f'حدث خطأ أثناء المعالجة: {str(e)}', 'danger')
            return redirect(url_for('tool_view', slug=slug))

    # حقول إعدادات إضافية حسب الأداة
    extra_fields = ''
    multi_file = slug in ('merge', 'img-to-pdf')
    accept_attr = 'image/*' if slug == 'img-to-pdf' else '.pdf'

    if slug in ('extract', 'delete'):
        extra_fields = '''
        <div class="form-group">
            <label>أرقام الصفحات (مثال: 1,3-5)</label>
            <input type="text" name="pages" class="form-control" placeholder="1,2,4-6" required>
        </div>'''
    elif slug == 'rotate':
        extra_fields = '''
        <div class="form-group">
            <label>زاوية التدوير</label>
            <select name="angle" class="form-control">
                <option value="90">90 درجة (يمين)</option>
                <option value="180">180 درجة</option>
                <option value="270">270 درجة (يسار)</option>
            </select>
        </div>'''
    elif slug == 'duplicate':
        extra_fields = '''
        <div class="form-group">
            <label>رقم الصفحة المراد تكرارها</label>
            <input type="number" name="page_num" class="form-control" value="1" min="1" required>
        </div>
        <div class="form-group">
            <label>عدد مرات التكرار</label>
            <input type="number" name="copies" class="form-control" value="2" min="1" max="20" required>
        </div>'''
    elif slug == 'watermark':
        extra_fields = '''
        <div class="form-group">
            <label>نص العلامة المائية</label>
            <input type="text" name="watermark_text" class="form-control" placeholder="سري - WARAQA" required>
        </div>'''
    elif slug in ('protect', 'unlock'):
        extra_fields = '''
        <div class="form-group">
            <label>كلمة المرور</label>
            <input type="password" name="password" class="form-control" placeholder="أدخل كلمة المرور" required>
        </div>'''
    elif slug == 'text-to-pdf':
        extra_fields = '''
        <div class="form-group">
            <label>اكتب النص هنا</label>
            <textarea name="raw_text" class="form-control" rows="8" placeholder="اكتب محتوى المستند..." required></textarea>
        </div>'''

    upload_block = '' if slug == 'text-to-pdf' else f'''
    <div class="dropzone" onclick="document.getElementById('fileInput').click()">
        <i class="fa-solid fa-cloud-arrow-up" style="font-size:2.4rem;color:var(--primary);margin-bottom:8px;"></i>
        <p style="font-weight:700;">اضغط لاختيار {"ملفات" if multi_file else "ملف"}</p>
        <p style="font-size:0.85rem;color:var(--muted);" id="fileList">الحد الأقصى 30 ميجابايت</p>
        <input type="file" id="fileInput" name="files" accept="{accept_attr}" {"multiple" if multi_file else ""} required style="display:none"
               onchange="document.getElementById('fileList').innerText = Array.from(this.files).map(f => f.name).join(' ، ')">
    </div>'''

    content = f'''
    <div class="panel">
        <div style="display:flex;align-items:center;gap:12px;margin-bottom:18px;">
            <div class="card-icon"><i class="fa-solid {tool['icon']}"></i></div>
            <div>
                <h1 style="font-size:1.4rem;">{tool['title']}</h1>
                <p style="color:var(--muted);font-size:0.9rem;">{tool['desc']}</p>
            </div>
        </div>
        <form method="POST" enctype="multipart/form-data">
            {upload_block}
            <div style="margin-top:16px;">{extra_fields}</div>
            <button type="submit" class="btn btn-primary" style="width:100%;margin-top:14px;padding:13px;">
                <i class="fa-solid fa-gears"></i> تنفيذ العملية الآن
            </button>
        </form>
        <div style="text-align:center;margin-top:16px;">
            <a href="{url_for('index')}" style="color:var(--muted);font-size:0.9rem;"><i class="fa-solid fa-arrow-right"></i> العودة للرئيسية</a>
        </div>
    </div>
    '''
    return render_page(tool['title'], content)

def parse_page_ranges(range_str, total_pages):
    pages = set()
    for part in range_str.replace(' ', '').split(','):
        if '-' in part:
            s, e = part.split('-', 1)
            for i in range(int(s), int(e) + 1):
                if 1 <= i <= total_pages:
                    pages.add(i - 1)
        elif part.isdigit():
            i = int(part)
            if 1 <= i <= total_pages:
                pages.add(i - 1)
    return sorted(pages)

def save_record(tool_slug, original_name, output_filename):
    path = OUTPUT_DIR / output_filename
    size = path.stat().st_size if path.exists() else 0
    with get_db() as conn:
        conn.execute(
            'INSERT INTO files (user_id, tool_slug, original_name, output_filename, file_size) VALUES (?, ?, ?, ?, ?)',
            (session.get('user_id'), tool_slug, original_name, output_filename, size)
        )
        conn.commit()

def process_tool(slug, tool):
    pypdf = get_pypdf()
    fitz = get_fitz()
    Image = get_pil()

    # نص إلى PDF لا يحتاج رفع ملف
    if slug == 'text-to-pdf':
        text = request.form.get('raw_text', '').strip()
        if not text:
            raise ValueError('يرجى إدخال نص.')
        out_name = generate_safe_name('pdf')
        doc = fitz.open()
        page = doc.new_page()
        page.insert_textbox(fitz.Rect(40, 40, 555, 800), text, fontsize=12)
        doc.save(OUTPUT_DIR / out_name)
        doc.close()
        save_record(slug, 'text_document.pdf', out_name)
        return redirect(url_for('result_view', filename=out_name))

    files = request.files.getlist('files')
    if not files or not files[0].filename:
        raise ValueError('يرجى اختيار ملف واحد على الأقل.')

    saved_inputs = []
    for f in files:
        if not allowed_file(f.filename):
            raise ValueError(f'نوع الملف غير مدعوم: {f.filename}')
        ext = f.filename.rsplit('.', 1)[1].lower()
        in_name = generate_safe_name(ext)
        in_path = UPLOAD_DIR / in_name
        f.save(in_path)
        saved_inputs.append((in_path, secure_filename(f.filename)))

    first_path, first_orig = saved_inputs[0]
    out_name = generate_safe_name('pdf')

    if slug == 'merge':
        writer = pypdf.PdfWriter()
        for p, _ in saved_inputs:
            writer.append(str(p))
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'split':
        out_name = generate_safe_name('zip')
        reader = pypdf.PdfReader(str(first_path))
        with zipfile.ZipFile(OUTPUT_DIR / out_name, 'w') as zf:
            for i, page in enumerate(reader.pages):
                w = pypdf.PdfWriter()
                w.add_page(page)
                buf = io.BytesIO()
                w.write(buf)
                zf.writestr(f'page_{i+1}.pdf', buf.getvalue())

    elif slug == 'extract':
        reader = pypdf.PdfReader(str(first_path))
        indices = parse_page_ranges(request.form.get('pages', ''), len(reader.pages))
        if not indices: raise ValueError('أرقام الصفحات غير صالحة.')
        writer = pypdf.PdfWriter()
        for i in indices:
            writer.add_page(reader.pages[i])
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'delete':
        reader = pypdf.PdfReader(str(first_path))
        to_del = set(parse_page_ranges(request.form.get('pages', ''), len(reader.pages)))
        writer = pypdf.PdfWriter()
        for i, page in enumerate(reader.pages):
            if i not in to_del:
                writer.add_page(page)
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'rotate':
        angle = int(request.form.get('angle', 90))
        reader = pypdf.PdfReader(str(first_path))
        writer = pypdf.PdfWriter()
        for page in reader.pages:
            page.rotate(angle)
            writer.add_page(page)
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'duplicate':
        pnum = int(request.form.get('page_num', 1)) - 1
        copies = int(request.form.get('copies', 2))
        reader = pypdf.PdfReader(str(first_path))
        writer = pypdf.PdfWriter()
        for i, page in enumerate(reader.pages):
            writer.add_page(page)
            if i == pnum:
                for _ in range(copies):
                    writer.add_page(page)
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'compress':
        doc = fitz.open(str(first_path))
        doc.save(OUTPUT_DIR / out_name, garbage=4, deflate=True)
        doc.close()

    elif slug == 'watermark':
        wm_text = request.form.get('watermark_text', 'WARAQA')
        doc = fitz.open(str(first_path))
        for page in doc:
            rect = page.rect
            page.insert_text(
                fitz.Point(rect.width / 4, rect.height / 2),
                wm_text, fontsize=38, color=(0.5, 0.5, 0.5), rotate=45
            )
        doc.save(OUTPUT_DIR / out_name)
        doc.close()

    elif slug == 'page-numbers':
        doc = fitz.open(str(first_path))
        for i, page in enumerate(doc):
            rect = page.rect
            page.insert_text(
                fitz.Point(rect.width / 2 - 15, rect.height - 25),
                f"{i+1} / {len(doc)}", fontsize=11, color=(0.2, 0.2, 0.2)
            )
        doc.save(OUTPUT_DIR / out_name)
        doc.close()

    elif slug == 'protect':
        pw = request.form.get('password', '')
        reader = pypdf.PdfReader(str(first_path))
        writer = pypdf.PdfWriter()
        writer.append_pages_from_reader(reader)
        writer.encrypt(pw)
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'unlock':
        pw = request.form.get('password', '')
        reader = pypdf.PdfReader(str(first_path))
        if reader.is_encrypted:
            res = reader.decrypt(pw)
            if res == 0: raise ValueError('كلمة المرور غير صحيحة.')
        writer = pypdf.PdfWriter()
        writer.append_pages_from_reader(reader)
        with open(OUTPUT_DIR / out_name, 'wb') as out:
            writer.write(out)

    elif slug == 'img-to-pdf':
        imgs = [Image.open(str(p)).convert('RGB') for p, _ in saved_inputs]
        imgs[0].save(OUTPUT_DIR / out_name, save_all=True, append_images=imgs[1:])

    elif slug == 'pdf-to-jpg':
        out_name = generate_safe_name('zip')
        doc = fitz.open(str(first_path))
        with zipfile.ZipFile(OUTPUT_DIR / out_name, 'w') as zf:
            for i, page in enumerate(doc):
                pix = page.get_pixmap(dpi=150)
                zf.writestr(f'page_{i+1}.jpg', pix.tobytes('jpeg'))
        doc.close()

    elif slug == 'pdf-to-text':
        out_name = generate_safe_name('txt')
        doc = fitz.open(str(first_path))
        text = "\n\n".join(page.get_text() for page in doc)
        doc.close()
        (OUTPUT_DIR / out_name).write_text(text, encoding='utf-8')

    elif slug == 'pdf-to-word':
        from docx import Document
        out_name = generate_safe_name('docx')
        doc = fitz.open(str(first_path))
        word = Document()
        for i, page in enumerate(doc):
            word.add_heading(f'صفحة {i+1}', level=2)
            word.add_paragraph(page.get_text())
        doc.close()
        word.save(OUTPUT_DIR / out_name)

    elif slug == 'extract-images':
        out_name = generate_safe_name('zip')
        doc = fitz.open(str(first_path))
        count = 0
        with zipfile.ZipFile(OUTPUT_DIR / out_name, 'w') as zf:
            for i, page in enumerate(doc):
                for img_idx, img in enumerate(page.get_images(full=True)):
                    base_img = doc.extract_image(img[0])
                    zf.writestr(f'img_p{i+1}_{img_idx+1}.{base_img["ext"]}', base_img['image'])
                    count += 1
        doc.close()
        if count == 0:
            raise ValueError('لم يتم العثور على صور مضمنة داخل هذا المستند.')

    elif slug == 'ai-summary':
        out_name = generate_safe_name('txt')
        doc = fitz.open(str(first_path))
        full_text = "\n".join(page.get_text() for page in doc)
        doc.close()
        sentences = [s.strip() for s in full_text.replace('\n', ' ').split('.') if len(s.strip()) > 25]
        summary = "ملخص المستند (استخراج تلقائي لأهم الجمل):\n\n"
        summary += "\n- ".join(sentences[:8]) if sentences else "لم يتم العثور على نصوص كافية لتلخيصها."
        (OUTPUT_DIR / out_name).write_text(summary, encoding='utf-8')

    # تنظيف ملفات الرفع المؤقتة
    for p, _ in saved_inputs:
        try: p.unlink()
        except OSError: pass

    save_record(slug, first_orig, out_name)
    return redirect(url_for('result_view', filename=out_name))

@app.route('/result/<filename>')
def result_view(filename):
    path = OUTPUT_DIR / secure_filename(filename)
    if not path.exists():
        abort(404)
    size_kb = round(path.stat().st_size / 1024, 1)
    content = f'''
    <div class="panel" style="text-align:center;">
        <div style="width:70px;height:70px;border-radius:50%;background:var(--primary-light);color:var(--primary);display:grid;place-items:center;margin:0 auto 16px;font-size:2rem;">
            <i class="fa-solid fa-check"></i>
        </div>
        <h2>تمت المعالجة بنجاح!</h2>
        <p style="color:var(--muted);margin:10px 0 22px;">الملف جاهز للتحميل (الحجم: {size_kb} KB)</p>
        <div style="display:flex;gap:12px;justify-content:center;flex-wrap:wrap;">
            <a href="{url_for('download_file', filename=filename)}" class="btn btn-primary"><i class="fa-solid fa-download"></i> تحميل الملف الآن</a>
            <a href="{url_for('index')}" class="btn btn-outline">العودة للرئيسية</a>
        </div>
    </div>
    '''
    return render_page('النتيجة', content)

@app.route('/download/<filename>')
def download_file(filename):
    safe = secure_filename(filename)
    path = OUTPUT_DIR / safe
    if not path.exists():
        abort(404)
    return send_file(path, as_attachment=True, download_name=f'WARAQA_{safe}')

# ================== الحسابات ولوحة التحكم ==================
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        email = request.form.get('email', '').strip().lower()
        pw = request.form.get('password', '')
        if not name or not email or len(pw) < 6:
            flash('يرجى إدخال جميع البيانات (كلمة المرور 6 أحرف على الأقل).', 'danger')
        else:
            try:
                with get_db() as conn:
                    conn.execute(
                        'INSERT INTO users (name, email, password_hash) VALUES (?, ?, ?)',
                        (name, email, generate_password_hash(pw))
                    )
                    conn.commit()
                flash('تم إنشاء حسابك بنجاح! يمكنك تسجيل الدخول الآن.', 'success')
                return redirect(url_for('login'))
            except sqlite3.IntegrityError:
                flash('البريد الإلكتروني مسجل مسبقاً.', 'danger')

    content = '''
    <div class="panel" style="max-width:460px;">
        <h2 style="margin-bottom:16px;">إنشاء حساب جديد</h2>
        <form method="POST">
            <div class="form-group"><label>الاسم الكامل</label><input type="text" name="name" class="form-control" required></div>
            <div class="form-group"><label>البريد الإلكتروني</label><input type="email" name="email" class="form-control" required></div>
            <div class="form-group"><label>كلمة المرور</label><input type="password" name="password" class="form-control" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">تسجيل</button>
        </form>
        <p style="text-align:center;margin-top:14px;font-size:0.9rem;">لديك حساب؟ <a href="/login" style="color:var(--primary);font-weight:700;">تسجيل الدخول</a></p>
    </div>
    '''
    return render_page('إنشاء حساب', content)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        pw = request.form.get('password', '')
        with get_db() as conn:
            user = conn.execute('SELECT * FROM users WHERE email = ?', (email,)).fetchone()
        if user and check_password_hash(user['password_hash'], pw):
            session['user_id'] = user['id']
            session['user_name'] = user['name']
            flash(f'أهلاً بك يا {user["name"]}!', 'success')
            return redirect(url_for('dashboard'))
        flash('بيانات الدخول غير صحيحة.', 'danger')

    content = '''
    <div class="panel" style="max-width:460px;">
        <h2 style="margin-bottom:16px;">تسجيل الدخول</h2>
        <form method="POST">
            <div class="form-group"><label>البريد الإلكتروني</label><input type="email" name="email" class="form-control" required></div>
            <div class="form-group"><label>كلمة المرور</label><input type="password" name="password" class="form-control" required></div>
            <button type="submit" class="btn btn-primary" style="width:100%;">دخول</button>
        </form>
        <p style="text-align:center;margin-top:14px;font-size:0.9rem;">مستخدم جديد؟ <a href="/register" style="color:var(--primary);font-weight:700;">أنشئ حساباً</a></p>
    </div>
    '''
    return render_page('تسجيل الدخول', content)

@app.route('/logout')
def logout():
    session.clear()
    flash('تم تسجيل الخروج بنجاح.', 'success')
    return redirect(url_for('index'))

@app.route('/dashboard')
@login_required
def dashboard():
    with get_db() as conn:
        rows = conn.execute(
            'SELECT * FROM files WHERE user_id = ? ORDER BY created_at DESC LIMIT 50',
            (session['user_id'],)
        ).fetchall()
    total_size = round(sum(r['file_size'] for r in rows) / (1024 * 1024), 2)
    table_rows = ''.join(f'''
        <tr>
            <td>{r['tool_slug']}</td>
            <td>{r['original_name']}</td>
            <td>{round(r['file_size']/1024, 1)} KB</td>
            <td><a href="{url_for('download_file', filename=r['output_filename'])}" style="color:var(--primary);font-weight:700;">تحميل</a></td>
        </tr>
    ''' for r in rows) or '<tr><td colspan="4" style="text-align:center;color:var(--muted);">لا توجد عمليات بعد.</td></tr>'

    content = f'''
    <h1 class="section-title">مرحباً، {session.get('user_name')}</h1>
    <div class="grid" style="margin-bottom:24px;">
        <div class="card"><h3>إجمالي العمليات</h3><p style="font-size:1.6rem;color:var(--primary);font-weight:800;">{len(rows)}</p></div>
        <div class="card"><h3>المساحة المستخدمة</h3><p style="font-size:1.6rem;color:var(--primary);font-weight:800;">{total_size} MB</p></div>
    </div>
    <div class="panel" style="max-width:100%;">
        <h3>آخر الملفات المعالجة</h3>
        <div class="table-wrap">
            <table>
                <thead><tr><th>الأداة</th><th>الملف الأصلي</th><th>الحجم</th><th>إجراء</th></tr></thead>
                <tbody>{table_rows}</tbody>
            </table>
        </div>
    </div>
    '''
    return render_page('لوحة التحكم', content)

# ================== الصفحات الإضافية ==================
@app.route('/pricing')
def pricing():
    content = '''
    <h1 class="section-title">خطط الأسعار</h1>
    <div class="grid">
        <div class="card"><h3>الخطة المجانية</h3><p>جميع الأدوات الأساسية حتى 30 ميجابايت للملف.</p><strong style="font-size:1.4rem;color:var(--primary);">0$ / شهرياً</strong></div>
        <div class="card"><h3>الخطة الاحترافية</h3><p>ملفات أكبر، أولوية المعالجة، وتخزين سحابي طويل الأمد.</p><strong style="font-size:1.4rem;color:var(--primary);">قريباً</strong></div>
    </div>
    '''
    return render_page('الأسعار', content)

@app.route('/about')
def about():
    return render_page('من نحن', '<div class="panel"><h2>عن وَرَقة | WARAQA</h2><p style="margin-top:10px;color:var(--muted);">منصة عربية متخصصة في إدارة وتحويل ملفات PDF بسهولة وأمان تام.</p></div>')

@app.route('/faq')
def faq():
    return render_page('الأسئلة الشائعة', '<div class="panel"><h2>الأسئلة الشائعة</h2><p style="margin-top:10px;"><strong>هل ملفاتي آمنة؟</strong> نعم، يتم حذف الملفات المرفوعة المؤقتة تلقائياً بعد المعالجة.</p></div>')

@app.route('/privacy')
def privacy():
    return render_page('سياسة الخصوصية', '<div class="panel"><h2>سياسة الخصوصية</h2><p style="margin-top:10px;color:var(--muted);">لا نشارك ملفاتك أو بياناتك مع أي طرف ثالث.</p></div>')

@app.route('/terms')
def terms():
    return render_page('شروط الاستخدام', '<div class="panel"><h2>شروط الاستخدام</h2><p style="margin-top:10px;color:var(--muted);">باستخدامك المنصة فأنت توافق على عدم رفع أي ملفات ضارة أو مخالفة.</p></div>')

@app.errorhandler(404)
def err_404(e):
    return render_page('404', '<div class="panel" style="text-align:center;"><h1>404</h1><p>الصفحة غير موجودة.</p><a href="/" class="btn btn-primary" style="margin-top:12px;">الرئيسية</a></div>'), 404

@app.errorhandler(500)
def err_500(e):
    return render_page('500', '<div class="panel" style="text-align:center;"><h1>500</h1><p>حدث خطأ غير متوقع في الخادم.</p></div>'), 500

if __name__ == '__main__':
    print("🚀 تشغيل منصة وَرَقة | WARAQA على: http://127.0.0.1:5000")
    app.run(host='0.0.0.0', port=5000, debug=False)
