import sys
import os
import tempfile
import platform
import subprocess
import time
import shutil
import re

# Attempt to import Windows libraries
try:
    import win32print
    import win32api
    HAS_WIN32 = True
except ImportError:
    HAS_WIN32 = False
    win32print = None
    win32api = None

# Attempt to import WeasyPrint
try:
    from weasyprint import HTML
except ImportError:
    HTML = None

def get_sumatra_path():
    """Checks for SumatraPDF.exe in common locations."""
    current_dir_exe = os.path.join(os.getcwd(), 'SumatraPDF.exe')
    if os.path.exists(current_dir_exe):
        return current_dir_exe
    
    prog_files = os.environ.get('ProgramFiles', 'C:\\Program Files')
    path1 = os.path.join(prog_files, 'SumatraPDF', 'SumatraPDF.exe')
    if os.path.exists(path1):
        return path1
        
    prog_files_x86 = os.environ.get('ProgramFiles(x86)', 'C:\\Program Files (x86)')
    path2 = os.path.join(prog_files_x86, 'SumatraPDF', 'SumatraPDF.exe')
    if os.path.exists(path2):
        return path2

    return shutil.which('SumatraPDF.exe')

def get_available_printers():
    """Returns a list of available printer names based on the OS."""
    printers = []
    system_name = platform.system().lower()

    try:
        if 'windows' in system_name:
            if HAS_WIN32:
                data = win32print.EnumPrinters(2 | 4)
                for printer in data:
                    name = printer[2]
                    printers.append((name, name))
            else:
                return [('', 'تنبيه: مكتبة pywin32 غير مثبتة')]
        else:
            try:
                output = subprocess.check_output(['lpstat', '-p'], universal_newlines=True)
                for line in output.split('\n'):
                    if 'printer' in line:
                        parts = line.split()
                        if len(parts) > 1:
                            name = parts[1]
                            printers.append((name, name))
            except Exception:
                pass
    except Exception as e:
        return [('', f'خطأ: {str(e)}')]

    if not printers:
        printers.append(('', 'لا توجد طابعات مثبتة'))
    return printers

def inject_local_assets(html_content):
    """
    Attempts to read local CSS files and inject them directly into the HTML 
    to prevent WeasyPrint from failing to load assets via URL.
    """
    project_root = os.getcwd()
    
    # 1. Look for common CSS locations
    # Adjust these paths to match your actual static file structure
    css_paths = [
        os.path.join(project_root, 'static', 'css', 'style.css'),
        os.path.join(project_root, 'assets', 'css', 'style.css'),
    ]
    
    injected_css = ""
    for p in css_paths:
        if os.path.exists(p):
            with open(p, 'r', encoding='utf-8') as f:
                injected_css += f"\n/* Injected from {os.path.basename(p)} */\n"
                injected_css += f.read()
    
    if injected_css:
        # Inject before the closing </head> tag
        html_content = html_content.replace('</head>', f'<style>{injected_css}</style></head>')
    
    return html_content

def print_html_to_backend(html_content, printer_name, base_url=None):
    """
    Converts HTML to PDF and prints it directly using OS commands.
    Uses Injected Assets and SumatraPDF for maximum reliability.
    """
    if not HTML:
        return False, "مكتبة WeasyPrint غير مثبتة."

    if not printer_name:
        return False, "لم يتم تحديد طابعة في الإعدادات."

    pdf_path = None
    try:
        # --- ASSET INJECTION ---
        # We manually inject CSS from the disk to bypass the dev-server deadlock
        html_content = inject_local_assets(html_content)
        
        # 1. Create Temporary PDF
        fd, pdf_path = tempfile.mkstemp(suffix='.pdf')
        os.close(fd)
            
        # 2. Generate PDF
        # We set base_url to the current folder so file-based assets (like logos) work
        HTML(string=html_content, base_url=os.getcwd()).write_pdf(pdf_path)

        # 3. Send to Printer
        system_name = platform.system().lower()
        
        if 'windows' in system_name:
            sumatra_path = get_sumatra_path()
            if sumatra_path:
                try:
                    cmd = [sumatra_path, '-print-to', printer_name, '-silent', pdf_path]
                    subprocess.run(cmd, check=True)
                    return True, f"تم الطباعة بنجاح: {printer_name}"
                except Exception as e:
                    return False, f"فشل SumatraPDF: {str(e)}"

            # PowerShell Fallback
            try:
                ps_cmd = (
                    f'Start-Process -FilePath "{pdf_path}" -Verb PrintTo '
                    f'-ArgumentList "{printer_name}" -PassThru | '
                    f'%{{sleep 5; $_}} | Stop-Process'
                )
                subprocess.run(['powershell', '-Command', ps_cmd], check=True)
                return True, f"تم الإرسال للطابعة: {printer_name}"
            except:
                if HAS_WIN32:
                    try:
                        win32api.ShellExecute(0, "printto", pdf_path, f'"{printer_name}"', ".", 0)
                        return True, f"تم الإرسال (ShellExecute): {printer_name}"
                    except:
                        return False, "فشل في الطباعة. يرجى تثبيت SumatraPDF."
                return False, "فشل الطباعة."

        else:
            subprocess.run(['lp', '-d', printer_name, pdf_path], check=True)
            return True, f"تم الإرسال للطابعة: {printer_name}"

    except Exception as e:
        return False, f"خطأ: {str(e)}"
    
    finally:
        if pdf_path and os.path.exists(pdf_path):
            try:
                time.sleep(2) 
                os.remove(pdf_path)
            except:
                pass