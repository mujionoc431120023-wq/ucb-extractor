#!/usr/bin/env python3
"""
Universal Project Extractor - Web Version
Mengubah ekstraktor markdown menjadi aplikasi web Flask.
"""

import os
import re
import json
import zipfile
import tempfile
import shutil
from datetime import datetime
from collections import defaultdict
from pathlib import Path
from flask import Flask, render_template_string, request, send_file, redirect, url_for, flash

app = Flask(__name__)
app.secret_key = 'supersecretkey123'  # Ganti dengan kunci rahasia Anda

# ============================================================================
# DATABASE PROYEK (sama seperti versi GUI)
# ============================================================================
PROJECT_TYPES = {
    "os_kernel": {"name": "OS Kernel Development", "patterns": [r"kernel/", r"arch/"], "root_folders": ["kernel", "arch", "drivers", "include"], "makefile_type": "kernel"},
    "webapp_flask": {"name": "Flask Web App", "patterns": [r"app\.py", r"templates/"], "root_folders": ["app", "templates", "static"], "makefile_type": "flask"},
    "react_vite": {"name": "React + Vite", "patterns": [r"vite\.config", r"\.jsx"], "root_folders": ["src", "public", "components"], "makefile_type": "node"},
    "python_package": {"name": "Python Package", "patterns": [r"setup\.py", r"__init__\.py"], "root_folders": ["src", "tests", "docs"], "makefile_type": "python"},
    "cpp_project": {"name": "C++ Project", "patterns": [r"\.cpp$", r"CMakeLists\.txt"], "root_folders": ["src", "include", "lib"], "makefile_type": "cmake"},
    "web_static": {"name": "Static Website", "patterns": [r"\.html$", r"index\.html"], "root_folders": ["assets", "css", "js"], "makefile_type": "static"},
    "unknown": {"name": "Unknown / Default", "patterns": [], "root_folders": [], "makefile_type": "default"}
}

# ============================================================================
# FUNGSI EKSTRAKSI (sama seperti versi GUI)
# ============================================================================
def clean_filename(filename):
    if not filename:
        return ""
    filename = filename.replace('\\', '/').strip()
    filename = re.sub(r'[\x00-\x1f\x7f]', '', filename)
    filename = filename.lstrip('/')
    return filename

def extract_clean_path(raw_string):
    clean = clean_filename(raw_string)
    match = re.search(r'([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8})', clean)
    if match:
        extracted = match.group(1)
        extracted = re.sub(r'^\.+/', '', extracted)
        return extracted
    clean_no_ext = re.split(r'[\s\-:_|\(]', clean)[0]
    return clean_no_ext

def extract_files_from_markdown(markdown_content):
    extracted = []
    # Format 1: Heading dengan nama file
    pattern1 = r'#{1,4}\s+\*{0,2}([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8})\*{0,2}.*?\n[\s\S]*?```(\w*)\n(.*?)```'
    matches = re.findall(pattern1, markdown_content)
    for filename, lang, code in matches:
        filename = extract_clean_path(filename)
        if filename:
            extracted.append((filename, code.strip(), lang))
    # Format 2: Komentar di baris pertama code block
    pattern2 = r'```(\w*)\n\s*(?://|#|--|;;|%|REM|<!--|/\*)\s*(?:File:\s*)?([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8}).*?\n(.*?)```'
    matches = re.findall(pattern2, markdown_content, re.DOTALL)
    for lang, filename, code in matches:
        filename = extract_clean_path(filename)
        if filename:
            extracted.append((filename, code.strip(), lang))
    # Format 3: Baris pertama tanpa komentar
    pattern3 = r'```(\w*)\n\s*(?:File|File:\s*)?([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8}).*?\n(.*?)```'
    matches = re.findall(pattern3, markdown_content, re.DOTALL)
    for lang, filename, code in matches:
        filename = extract_clean_path(filename)
        if filename and not filename.startswith(('//', '#', '--', '/*', '<!--')):
            extracted.append((filename, code.strip(), lang))
    # Format 4: Fallback heading tanpa ekstensi
    existing_filenames = {f for f, _, _ in extracted}
    block_positions = []
    for match in re.finditer(r'```(\w*)\n(.*?)```', markdown_content, re.DOTALL):
        lang = match.group(1)
        code = match.group(2)
        pos = match.start()
        block_positions.append((pos, lang, code))
    lang_to_ext = {
        'c': '.c', 'cpp': '.cpp', 'h': '.h', 'hpp': '.hpp', 'asm': '.asm', 's': '.s',
        'python': '.py', 'py': '.py', 'javascript': '.js', 'js': '.js',
        'typescript': '.ts', 'ts': '.ts', 'tsx': '.tsx', 'jsx': '.jsx',
        'bash': '.sh', 'sh': '.sh', 'html': '.html', 'css': '.css',
        'yaml': '.yaml', 'yml': '.yml', 'json': '.json'
    }
    for pos, lang, code in block_positions:
        before_code = markdown_content[:pos]
        headings = re.findall(r'^#{1,4}\s+(.+)$', before_code, re.MULTILINE)
        if headings:
            heading = headings[-1].strip()
            filename = extract_clean_path(heading)
            if '.' not in filename:
                clean_name = re.sub(r'[^\w\-]', '_', re.split(r'[\s\-:_|\(]', heading)[0]).strip('_')
                ext = lang_to_ext.get(lang.lower(), f'.{lang}' if lang else '.txt')
                filename = f"{clean_name}{ext}" if clean_name else f"file{ext}"
            filename = extract_clean_path(filename)
            if filename and filename not in existing_filenames:
                extracted.append((filename, code.strip(), lang))
                existing_filenames.add(filename)
    # Eliminasi duplikat
    seen = {}
    for filename, code, lang in extracted:
        seen[filename] = (code, lang)
    return [(f, c, l) for f, (c, l) in seen.items()]

def detect_project_type(file_paths, code_contents):
    scores = defaultdict(int)
    file_paths_str = " ".join(file_paths)
    content_str = " ".join(code_contents[:10])
    for proj_type, config in PROJECT_TYPES.items():
        score = 0
        for pattern in config["patterns"]:
            if re.search(pattern, file_paths_str, re.IGNORECASE):
                score += 3
            if re.search(pattern, content_str, re.IGNORECASE):
                score += 2
            for folder in config["root_folders"]:
                if re.search(rf"{folder}/", file_paths_str, re.IGNORECASE):
                    score += 1
        if score > 0:
            scores[proj_type] = score
    if not scores:
        return "unknown", 0
    sorted_scores = sorted(scores.items(), key=lambda x: x[1], reverse=True)
    return sorted_scores[0][0], sorted_scores[0][1]

def create_zip_from_files(files, proj_type, output_dir):
    """Membuat file ZIP dari daftar file yang diekstrak."""
    zip_path = os.path.join(output_dir, "extracted_project.zip")
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for filename, code, lang in files:
            # Normalisasi path
            filename = filename.replace('\\', '/').strip().lstrip('/')
            zf.writestr(filename, code)
        # Tambahkan file info proyek
        info = {
            "project_type": proj_type,
            "total_files": len(files),
            "extraction_time": datetime.now().isoformat()
        }
        zf.writestr("_project_info.json", json.dumps(info, indent=2))
    return zip_path

# ============================================================================
# ROUTES FLASK
# ============================================================================
HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Universal Project Extractor</title>
    <style>
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #1e1e2e;
            color: #cdd6f4;
            margin: 0;
            padding: 20px;
        }
        .container {
            max-width: 800px;
            margin: auto;
            background: #313244;
            padding: 30px;
            border-radius: 12px;
            box-shadow: 0 4px 15px rgba(0,0,0,0.5);
        }
        h1 {
            color: #89b4fa;
            text-align: center;
        }
        label {
            display: block;
            margin: 15px 0 5px;
            font-weight: bold;
        }
        input[type="file"], textarea {
            width: 100%;
            padding: 10px;
            background: #45475a;
            border: 1px solid #585b70;
            border-radius: 6px;
            color: #cdd6f4;
            font-size: 14px;
        }
        textarea {
            min-height: 150px;
            font-family: monospace;
        }
        button {
            background: #a6e3a1;
            color: #1e1e2e;
            border: none;
            padding: 12px 25px;
            font-size: 16px;
            font-weight: bold;
            border-radius: 8px;
            cursor: pointer;
            margin-top: 15px;
            transition: 0.2s;
        }
        button:hover {
            background: #89dceb;
        }
        .flash {
            background: #f38ba8;
            color: #1e1e2e;
            padding: 10px;
            border-radius: 6px;
            margin: 10px 0;
        }
        .result {
            background: #45475a;
            padding: 15px;
            border-radius: 8px;
            margin-top: 20px;
        }
        .result ul {
            list-style: none;
            padding: 0;
        }
        .result li {
            padding: 5px 0;
            border-bottom: 1px solid #585b70;
        }
        .download-btn {
            background: #89b4fa;
            color: #1e1e2e;
            padding: 10px 20px;
            text-decoration: none;
            border-radius: 6px;
            display: inline-block;
            margin-top: 15px;
        }
        .info {
            color: #a6adc8;
            font-size: 0.9em;
        }
    </style>
</head>
<body>
    <div class="container">
        <h1>🛠️ Universal Project Extractor</h1>
        <p class="info">Unggah file Markdown (.md) atau tempel konten Markdown untuk mengekstrak kode dan struktur folder.</p>
        
        {% with messages = get_flashed_messages() %}
          {% if messages %}
            {% for message in messages %}
              <div class="flash">{{ message }}</div>
            {% endfor %}
          {% endif %}
        {% endwith %}
        
        <form method="POST" enctype="multipart/form-data">
            <label for="file">Pilih file Markdown:</label>
            <input type="file" name="file" accept=".md,.markdown,.txt,.rst">
            
            <label for="content">Atau tempel konten Markdown:</label>
            <textarea name="content" placeholder="Tempel konten Markdown di sini..."></textarea>
            
            <button type="submit">🔍 Ekstrak</button>
        </form>
        
        {% if files %}
        <div class="result">
            <h2>✅ Hasil Ekstraksi</h2>
            <p>Tipe proyek terdeteksi: <strong>{{ proj_type }}</strong></p>
            <p>Jumlah file: <strong>{{ files|length }}</strong></p>
            <ul>
                {% for f in files %}
                <li>{{ f[0] }} ({{ f[2] }})</li>
                {% endfor %}
            </ul>
            <a href="{{ url_for('download', filename=zip_filename) }}" class="download-btn">📦 Download ZIP</a>
        </div>
        {% endif %}
    </div>
</body>
</html>
"""

@app.route('/', methods=['GET', 'POST'])
def index():
    if request.method == 'POST':
        # Ambil input: file atau teks
        uploaded_file = request.files.get('file')
        content = request.form.get('content', '')
        
        if uploaded_file and uploaded_file.filename != '':
            content = uploaded_file.read().decode('utf-8')
        elif not content.strip():
            flash('Silakan unggah file atau tempel konten Markdown.')
            return redirect(url_for('index'))
        
        # Ekstrak file
        files = extract_files_from_markdown(content)
        if not files:
            flash('Tidak ada kode atau file yang ditemukan dalam Markdown.')
            return redirect(url_for('index'))
        
        # Deteksi tipe proyek
        file_paths = [f[0] for f in files]
        code_contents = [f[1] for f in files]
        proj_type, _ = detect_project_type(file_paths, code_contents)
        
        # Buat folder sementara untuk ZIP
        temp_dir = tempfile.mkdtemp()
        zip_path = create_zip_from_files(files, proj_type, temp_dir)
        zip_filename = os.path.basename(zip_path)
        
        # Simpan path ZIP di session atau gunakan parameter query
        # Untuk sederhana, kita simpan di folder static sementara
        static_dir = os.path.join(app.root_path, 'static', 'downloads')
        os.makedirs(static_dir, exist_ok=True)
        final_zip = os.path.join(static_dir, zip_filename)
        shutil.move(zip_path, final_zip)
        shutil.rmtree(temp_dir)
        
        return render_template_string(
            HTML_TEMPLATE,
            files=files,
            proj_type=proj_type,
            zip_filename=zip_filename
        )
    
    return render_template_string(HTML_TEMPLATE, files=None)

@app.route('/download/<filename>')
def download(filename):
    static_dir = os.path.join(app.root_path, 'static', 'downloads')
    file_path = os.path.join(static_dir, filename)
    if os.path.exists(file_path):
        return send_file(file_path, as_attachment=True, download_name='extracted_project.zip')
    else:
        flash('File tidak ditemukan atau sudah kadaluwarsa.')
        return redirect(url_for('index'))

import os

if __name__ == '__main__':
    # Membaca PORT dari environment variable (default 5000)
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)
