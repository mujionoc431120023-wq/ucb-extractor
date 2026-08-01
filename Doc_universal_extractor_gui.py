#!/usr/bin/env python3
"""
Universal Project Extractor GUI v3.2
- FIX: Pemotongan nama file presisi (menghapus teks tambahan setelah ekstensi file seperti .asm, .c, dll.)
- Mempertahankan struktur path/folder asli tanpa perubahan.
"""

import tkinter as tk
from tkinter import ttk, filedialog, messagebox, scrolledtext
import threading
import sys
import os
import re
import json
import glob
from pathlib import Path
from collections import defaultdict
from datetime import datetime
import queue

# ============================================================================
# DATABASE PROYEK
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
# FUNGSI EKSTRAKSI DENGAN PERBAIKAN PEMOTONGAN NAMA FILE
# ============================================================================

def clean_filename(filename):
    """
    Membersihkan karakter ilegal dan menormalisasi slash.
    """
    if not filename:
        return ""
    filename = filename.replace('\\', '/').strip()
    filename = re.sub(r'[\x00-\x1f\x7f]', '', filename)
    filename = filename.lstrip('/')
    return filename

def extract_clean_path(raw_string):
    """
    PERBAIKAN UTAMA:
    Mengekstrak path + nama file + ekstensi secara presisi.
    Memotong semua teks tambahan di belakang ekstensi (misal: 'gdt.asm - GDT Setup' -> 'gdt.asm').
    """
    clean = clean_filename(raw_string)
    
    # Regex mencari pola: path/nama_file.ekstensi (ekstensi 1-8 karakter alfanumerik)
    # [a-zA-Z0-9] setelah titik memastikan pemotongan berhenti persis saat ekstensi selesai
    match = re.search(r'([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8})', clean)
    if match:
        extracted = match.group(1)
        # Bersihkan titik ganda di depan jika ada
        extracted = re.sub(r'^\.+/', '', extracted)
        return extracted
        
    # Jika file tidak memiliki ekstensi (contoh: Makefile, Dockerfile)
    clean_no_ext = re.split(r'[\s\-:_|\(]', clean)[0]
    return clean_no_ext

def extract_files_from_markdown(markdown_content):
    """
    Membaca struktur path/file dari Markdown tanpa membawa deskripsi heading.
    """
    extracted = []
    
    # Format 1: Heading yang memuat nama file (misal: ### path/to/gdt.asm - GDT Setup)
    pattern1 = r'#{1,4}\s+\*{0,2}([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8})\*{0,2}.*?\n[\s\S]*?```(\w*)\n(.*?)```'
    matches = re.findall(pattern1, markdown_content)
    for filename, lang, code in matches:
        filename = extract_clean_path(filename)
        if filename:
            extracted.append((filename, code.strip(), lang))
    
    # Format 2: Komentar di baris pertama Code block (// gdt.asm atau # path/gdt.asm)
    pattern2 = r'```(\w*)\n\s*(?://|#|--|;;|%|REM|<!--|/\*)\s*(?:File:\s*)?([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8}).*?\n(.*?)```'
    matches = re.findall(pattern2, markdown_content, re.DOTALL)
    for lang, filename, code in matches:
        filename = extract_clean_path(filename)
        if filename:
            extracted.append((filename, code.strip(), lang))
    
    # Format 3: Baris pertama tanpa komentar (File: path/to/gdt.asm)
    pattern3 = r'```(\w*)\n\s*(?:File|File:\s*)?([a-zA-Z0-9_\-\.\/]+\.[a-zA-Z0-9]{1,8}).*?\n(.*?)```'
    matches = re.findall(pattern3, markdown_content, re.DOTALL)
    for lang, filename, code in matches:
        filename = extract_clean_path(filename)
        if filename and not filename.startswith(('//', '#', '--', '/*', '<!--')):
            extracted.append((filename, code.strip(), lang))
    
    # Format 4: Fallback untuk Heading tanpa ekstensi langsung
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
            # Ekstrak path/file langsung dari heading
            filename = extract_clean_path(heading)
            
            # Jika heading tidak memiliki ekstensi file, gunakan ekstensi dari bahasa pemrograman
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

def place_file_in_structure(filename, code, proj_type, output_dir):
    """
    Menyimpan file tepat sesuai dengan path dan nama filenya.
    """
    filename = filename.replace('\\', '/').strip().lstrip('/')
    full_path = os.path.join(output_dir, filename)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    return full_path

def find_documentation_files(directory, recursive=False):
    extensions = ['*.md', '*.markdown', '*.rst', '*.txt', '*.html', '*.htm']
    files = []
    for ext in extensions:
        if recursive:
            pattern = os.path.join(directory, '**', ext)
            files.extend(glob.glob(pattern, recursive=True))
        else:
            pattern = os.path.join(directory, ext)
            files.extend(glob.glob(pattern))
    files.sort()
    return files

# ============================================================================
# REDIRECT OUTPUT KE LOG
# ============================================================================

class TextRedirector:
    def __init__(self, text_widget, queue):
        self.text_widget = text_widget
        self.queue = queue

    def write(self, string):
        self.queue.put(string)
        self.text_widget.after(0, self._update)

    def _update(self):
        try:
            while True:
                msg = self.queue.get_nowait()
                self.text_widget.insert(tk.END, msg)
                self.text_widget.see(tk.END)
                self.text_widget.update_idletasks()
        except queue.Empty:
            pass

    def flush(self):
        pass

# ============================================================================
# GUI UTAMA
# ============================================================================

class UniversalExtractorGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("Universal Project Extractor v3.2")
        self.root.geometry("700x500")
        self.root.minsize(500,300)
        
        try:
            self.root.iconbitmap("icon.ico")
        except:
            pass
        
        self.bg_color = "#1e1e2e"
        self.fg_color = "#cdd6f4"
        self.accent_color = "#89b4fa"
        self.button_bg = "#45475a"
        self.button_fg = "#cdd6f4"
        self.entry_bg = "#313244"
        self.entry_fg = "#cdd6f4"
        
        self.root.configure(bg=self.bg_color)
        
        self.log_queue = queue.Queue()
        
        self.input_path = tk.StringVar()
        self.output_path = tk.StringVar(value=os.path.join(os.getcwd(), "output"))
        self.recursive = tk.BooleanVar(value=False)
        self.force_type = tk.StringVar(value="auto")
        self.running = False
        
        self._setup_ui()
        self._setup_menu()
        self._bind_shortcuts()
        
        sys.stdout = TextRedirector(self.log_text, self.log_queue)
        sys.stderr = TextRedirector(self.log_text, self.log_queue)
        
        print("🚀 Universal Project Extractor v3.2 Siap!")
        print("✅ Pemotong Nama File Presisi Aktif (Bebas dari karakter tambahan di belakang ekstensi)")
        print("-" * 50)
    
    def _setup_menu(self):
        menubar = tk.Menu(self.root, bg=self.bg_color, fg=self.fg_color)
        self.root.config(menu=menubar)
        
        file_menu = tk.Menu(menubar, tearoff=0, bg=self.bg_color, fg=self.fg_color)
        menubar.add_cascade(label="File", menu=file_menu)
        file_menu.add_command(label="Open Input Folder", command=self._browse_input)
        file_menu.add_command(label="Open Output Folder", command=self._browse_output)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.root.quit)
        
        help_menu = tk.Menu(menubar, tearoff=0, bg=self.bg_color, fg=self.fg_color)
        menubar.add_cascade(label="Help", menu=help_menu)
        help_menu.add_command(label="About", command=self._show_about)
    
    def _setup_ui(self):
        title_frame = tk.Frame(self.root, bg=self.bg_color)
        title_frame.pack(fill=tk.X, padx=10, pady=(10, 5))
        
        tk.Label(
            title_frame, 
            text="🛠️ Universal Project Extractor", 
            font=("Segoe UI", 16, "bold"),
            bg=self.bg_color,
            fg=self.accent_color
        ).pack(side=tk.LEFT)
        
        tk.Label(
            title_frame,
            text="v3.2",
            font=("Segoe UI", 10),
            bg=self.bg_color,
            fg=self.fg_color
        ).pack(side=tk.LEFT, padx=5)
        
        input_frame = tk.LabelFrame(
            self.root, 
            text="📂 Input Configuration",
            font=("Segoe UI", 10, "bold"),
            bg=self.bg_color,
            fg=self.accent_color,
            padx=10,
            pady=10
        )
        input_frame.pack(fill=tk.X, padx=10, pady=5)
        
        row1 = tk.Frame(input_frame, bg=self.bg_color)
        row1.pack(fill=tk.X, pady=2)
        tk.Label(row1, text="Source Folder:", bg=self.bg_color, fg=self.fg_color, width=15, anchor=tk.W).pack(side=tk.LEFT)
        tk.Entry(row1, textvariable=self.input_path, bg=self.entry_bg, fg=self.entry_fg, insertbackground=self.fg_color, relief=tk.FLAT, bd=3).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        tk.Button(row1, text="📁 Browse", command=self._browse_input, bg=self.button_bg, fg=self.button_fg, relief=tk.FLAT, padx=10, cursor="hand2").pack(side=tk.RIGHT)
        
        row2 = tk.Frame(input_frame, bg=self.bg_color)
        row2.pack(fill=tk.X, pady=2)
        tk.Checkbutton(
            row2, 
            text="Search recursively (include subdirectories)", 
            variable=self.recursive,
            bg=self.bg_color,
            fg=self.fg_color,
            selectcolor=self.bg_color,
            activebackground=self.bg_color,
            activeforeground=self.fg_color
        ).pack(anchor=tk.W, padx=20)
        
        output_frame = tk.LabelFrame(
            self.root, 
            text="📁 Output Configuration",
            font=("Segoe UI", 10, "bold"),
            bg=self.bg_color,
            fg=self.accent_color,
            padx=10,
            pady=10
        )
        output_frame.pack(fill=tk.X, padx=10, pady=5)
        
        row3 = tk.Frame(output_frame, bg=self.bg_color)
        row3.pack(fill=tk.X, pady=2)
        tk.Label(row3, text="Output Folder:", bg=self.bg_color, fg=self.fg_color, width=15, anchor=tk.W).pack(side=tk.LEFT)
        tk.Entry(row3, textvariable=self.output_path, bg=self.entry_bg, fg=self.entry_fg, insertbackground=self.fg_color, relief=tk.FLAT, bd=3).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        tk.Button(row3, text="📁 Browse", command=self._browse_output, bg=self.button_bg, fg=self.button_fg, relief=tk.FLAT, padx=10, cursor="hand2").pack(side=tk.RIGHT)
        tk.Button(row3, text="📂 Open", command=self._open_output, bg=self.button_bg, fg=self.button_fg, relief=tk.FLAT, padx=10, cursor="hand2").pack(side=tk.RIGHT, padx=2)
        
        row4 = tk.Frame(output_frame, bg=self.bg_color)
        row4.pack(fill=tk.X, pady=2)
        tk.Label(row4, text="Force Type:", bg=self.bg_color, fg=self.fg_color, width=15, anchor=tk.W).pack(side=tk.LEFT)
        type_combo = ttk.Combobox(
            row4, 
            textvariable=self.force_type,
            values=["auto"] + list(PROJECT_TYPES.keys()),
            state="readonly",
            width=30
        )
        type_combo.pack(side=tk.LEFT, padx=5)
        tk.Label(row4, text="(auto = auto-detect)", bg=self.bg_color, fg="#a6adc8", font=("Segoe UI", 9)).pack(side=tk.LEFT)
        
        action_frame = tk.Frame(self.root, bg=self.bg_color)
        action_frame.pack(fill=tk.X, padx=10, pady=5)
        
        self.start_button = tk.Button(
            action_frame,
            text="▶ Start Extraction",
            command=self._start_extraction,
            bg="#a6e3a1",
            fg="#1e1e2e",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            padx=20,
            pady=5,
            cursor="hand2"
        )
        self.start_button.pack(side=tk.LEFT, padx=2)
        
        self.stop_button = tk.Button(
            action_frame,
            text="⏹ Stop",
            command=self._stop_extraction,
            bg="#f38ba8",
            fg="#1e1e2e",
            font=("Segoe UI", 10, "bold"),
            relief=tk.FLAT,
            padx=20,
            pady=5,
            state=tk.DISABLED,
            cursor="hand2"
        )
        self.stop_button.pack(side=tk.LEFT, padx=2)
        
        tk.Button(
            action_frame,
            text="🧹 Clear Log",
            command=self._clear_log,
            bg=self.button_bg,
            fg=self.button_fg,
            relief=tk.FLAT,
            padx=10,
            cursor="hand2"
        ).pack(side=tk.RIGHT, padx=2)
        
        progress_frame = tk.Frame(self.root, bg=self.bg_color)
        progress_frame.pack(fill=tk.X, padx=10, pady=2)
        
        self.progress = ttk.Progressbar(progress_frame, mode='indeterminate', length=100)
        self.progress.pack(fill=tk.X, expand=True)
        self.progress.pack_forget()
        
        log_frame = tk.LabelFrame(
            self.root, 
            text="📋 Terminal Log",
            font=("Segoe UI", 10, "bold"),
            bg=self.bg_color,
            fg=self.accent_color,
            padx=10,
            pady=10
        )
        log_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        
        self.log_text = scrolledtext.ScrolledText(
            log_frame,
            bg="#1e1e2e",
            fg="#cdd6f4",
            insertbackground="#cdd6f4",
            font=("Consolas", 10),
            wrap=tk.WORD,
            relief=tk.FLAT,
            bd=0,
            state=tk.NORMAL
        )
        self.log_text.pack(fill=tk.BOTH, expand=True)
        
        status_frame = tk.Frame(self.root, bg=self.bg_color)
        status_frame.pack(fill=tk.X, padx=10, pady=(0, 5))
        
        self.status_label = tk.Label(
            status_frame,
            text="Ready",
            bg=self.bg_color,
            fg=self.fg_color,
            font=("Segoe UI", 9),
            anchor=tk.W
        )
        self.status_label.pack(side=tk.LEFT)
        
        self.file_count_label = tk.Label(
            status_frame,
            text="Files: 0",
            bg=self.bg_color,
            fg=self.fg_color,
            font=("Segoe UI", 9),
            anchor=tk.E
        )
        self.file_count_label.pack(side=tk.RIGHT)
    
    def _bind_shortcuts(self):
        self.root.bind('<Control-o>', lambda e: self._browse_input())
        self.root.bind('<Control-s>', lambda e: self._start_extraction())
        self.root.bind('<Control-l>', lambda e: self._clear_log())
        self.root.bind('<Escape>', lambda e: self.root.quit())
    
    def _browse_input(self):
        folder = filedialog.askdirectory(title="Select Source Folder")
        if folder:
            self.input_path.set(folder)
            self._update_file_count()
    
    def _browse_output(self):
        folder = filedialog.askdirectory(title="Select Output Destination Folder")
        if folder:
            self.output_path.set(folder)
    
    def _open_output(self):
        path = self.output_path.get()
        if os.path.exists(path):
            os.startfile(path) if os.name == 'nt' else os.system(f'xdg-open "{path}"')
        else:
            messagebox.showerror("Error", "Output folder does not exist yet.")
    
    def _update_file_count(self):
        path = self.input_path.get()
        if path and os.path.isdir(path):
            files = find_documentation_files(path, self.recursive.get())
            self.file_count_label.config(text=f"Files: {len(files)}")
        else:
            self.file_count_label.config(text="Files: 0")
    
    def _clear_log(self):
        self.log_text.delete(1.0, tk.END)
        print("🧹 Log cleared.")
    
    def _show_about(self):
        messagebox.showinfo(
            "About Universal Project Extractor",
            "Universal Project Extractor v3.2\n\n"
            "Features:\n"
            "- Exact file name extraction (strips heading titles)\n"
            "- Full subfolder structure preservation"
        )
    
    def _start_extraction(self):
        if self.running:
            return
        
        input_path = self.input_path.get()
        output_path = self.output_path.get()
        
        if not input_path or not os.path.isdir(input_path):
            messagebox.showerror("Error", "Please select a valid source folder!")
            return
        
        if not output_path:
            messagebox.showerror("Error", "Please select an output destination!")
            return
        
        self.running = True
        self.start_button.config(state=tk.DISABLED, text="⏳ Processing...")
        self.stop_button.config(state=tk.NORMAL)
        self.progress.pack(fill=tk.X, expand=True, padx=10, pady=2)
        self.progress.start()
        self.status_label.config(text="Extracting...")
        
        thread = threading.Thread(
            target=self._extraction_worker,
            args=(input_path, output_path),
            daemon=True
        )
        thread.start()
    
    def _extraction_worker(self, input_path, output_path):
        try:
            recursive = self.recursive.get()
            force_type = self.force_type.get()
            if force_type == "auto":
                force_type = None
            
            doc_files = find_documentation_files(input_path, recursive)
            
            if not doc_files:
                print("❌ No documentation files found!")
                self.root.after(0, self._extraction_done)
                return
            
            print(f"📁 Found {len(doc_files)} documentation files")
            print("-" * 50)
            
            for i, doc_file in enumerate(doc_files, 1):
                if not self.running:
                    print("⏹ Extraction stopped by user.")
                    break
                
                base_name = Path(doc_file).stem
                folder_name = re.sub(r'[^\w\s-]', '', base_name).strip().replace(' ', '_')
                doc_output = os.path.join(output_path, folder_name)
                
                print(f"\n[{i}/{len(doc_files)}] Processing: {os.path.basename(doc_file)}")
                
                try:
                    with open(doc_file, 'r', encoding='utf-8') as f:
                        content = f.read()
                    
                    files = extract_files_from_markdown(content)
                    
                    if not files:
                        print("   ⚠️ No valid code blocks or filenames found.")
                        continue
                    
                    print(f"   📦 Extracted {len(files)} files")
                    
                    file_paths = [f for f, _, _ in files]
                    code_contents = [c for _, c, _ in files]
                    
                    proj_type = force_type if force_type else detect_project_type(file_paths, code_contents)[0]
                    os.makedirs(doc_output, exist_ok=True)
                    
                    for filename, code, lang in files:
                        try:
                            full_path = place_file_in_structure(filename, code, proj_type, doc_output)
                            with open(full_path, 'w', encoding='utf-8') as f:
                                f.write(code)
                            print(f"   ✅ Created: {os.path.relpath(full_path, doc_output)}")
                        except Exception as e:
                            print(f"   ❌ Error saving {filename}: {e}")
                    
                    info = {
                        "project_type": proj_type,
                        "total_files": len(files),
                        "source_file": doc_file,
                        "extraction_time": datetime.now().isoformat()
                    }
                    with open(os.path.join(doc_output, "_project_info.json"), 'w') as f:
                        json.dump(info, f, indent=2)
                    
                except Exception as e:
                    print(f"   ❌ Error processing document {doc_file}: {e}")
            
            print("\n" + "=" * 50)
            print("✅ All files extracted cleanly!")
            
        except Exception as e:
            print(f"\n❌ Fatal error: {e}")
        finally:
            self.root.after(0, self._extraction_done)
    
    def _extraction_done(self):
        self.running = False
        self.start_button.config(state=tk.NORMAL, text="▶ Start Extraction")
        self.stop_button.config(state=tk.DISABLED)
        self.progress.stop()
        self.progress.pack_forget()
        self.status_label.config(text="Done")
        messagebox.showinfo("Success", "Extraction complete! All filenames stripped clean.")
    
    def _stop_extraction(self):
        self.running = False
        self.status_label.config(text="Stopping...")

if __name__ == "__main__":
    root = tk.Tk()
    app = UniversalExtractorGUI(root)
    root.mainloop()