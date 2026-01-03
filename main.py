import sys
import json
import zipfile
import os
import shutil
from pathlib import Path
import platform
import py_compile
import pyc
import marshal
import zlib
import subprocess
from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                               QHBoxLayout, QPushButton, QLineEdit, QLabel, 
                               QTextEdit, QFileDialog, QCheckBox, QGroupBox,
                               QMessageBox, QComboBox)
from PySide6.QtCore import QThread, Signal


class BuildThread(QThread):
    progress = Signal(str)
    finished = Signal(bool, str)
    
    def __init__(self, config):
        super().__init__()
        self.config = config
    
    def run(self):
        try:
            requirement = self.config.get('requirement', '')
            main_file = self.config.get('main_file', '')
            embed_dir = self.config.get('embed_dir', '')
            output_dir = self.config.get('output_dir', '')
            
            compress = self.config.get('compress', True)
            null_varnames = self.config.get('null_varnames', True)
            erase_headers = self.config.get('erase_headers', False)
            pattern_debloat = self.config.get('pattern_debloat', 'extreme.json')
            specified_debloat = self.config.get('specified_debloat', True)
            remove_tests = self.config.get('remove_tests', True)
            collect_licenses = self.config.get('collect_licenses', True)
            use_upx = self.config.get('use_upx', True)
            upx_commandline = self.config.get('upx_commandline', '-q -f -9')
            
            if os.path.exists(output_dir):
                shutil.rmtree(output_dir)
            os.makedirs(output_dir, exist_ok=True)
            
            self.progress.emit("Копирование embed в build...")
            for i in os.listdir(embed_dir):
                shutil.copy(os.path.join(embed_dir, i), os.path.join(output_dir, i))
            
            self.progress.emit("Поиск Lib...")
            lib = ""
            for i in os.listdir(output_dir):
                if i.endswith(".zip"):
                    lib = i
                    break
            
            if lib == "":
                self.finished.emit(False, "Lib не найден!")
                return
            
            self.progress.emit(f"Найден Lib: {lib}")
            
            self.progress.emit("Установка pip в embed...")
            pip_pyz = os.path.join(os.path.dirname(__file__), "pip.pyz")
            if os.path.exists(pip_pyz):
                shutil.copy(pip_pyz, os.path.join(output_dir, "pip.pyz"))
            
            self.progress.emit("Извлечение Lib...")
            lib_dir = os.path.join(output_dir, "Lib")
            if not os.path.exists(lib_dir):
                os.makedirs(lib_dir)
            
            with zipfile.ZipFile(os.path.join(output_dir, lib), 'r') as zip_ref:
                zip_ref.extractall(lib_dir)
            
            self.progress.emit("Установка requirements...")
            if requirement and os.path.exists(requirement):
                shutil.copy(requirement, os.path.join(output_dir, "reqs.txt"))
                old_cwd = os.getcwd()
                os.chdir(output_dir)
                subprocess.run(["python.exe", "pip.pyz", "install", "-r", "reqs.txt", "--target", "Lib2"], 
                            check=False, capture_output=True)
                os.chdir(old_cwd)
            
            self.progress.emit("Удаление старого Lib...")
            os.remove(os.path.join(output_dir, lib))
            
            self.progress.emit("Удаление pip...")
            reqs_file = os.path.join(output_dir, "reqs.txt")
            pip_file = os.path.join(output_dir, "pip.pyz")
            if os.path.exists(reqs_file):
                os.remove(reqs_file)
            if os.path.exists(pip_file):
                os.remove(pip_file)
            
            def get_dir_size(path):
                total = 0
                for dirpath, dirnames, filenames in os.walk(path):
                    for filename in filenames:
                        filepath = os.path.join(dirpath, filename)
                        if os.path.exists(filepath):
                            total += os.path.getsize(filepath)
                return total
            
            self.progress.emit("Измерение размера до оптимизаций...")
            size_before = get_dir_size(output_dir)
            size_before_mb = size_before / 1024 / 1024

            
            if collect_licenses:
                self.progress.emit("Сбор лицензий...")
                license_zip = zipfile.ZipFile('licenses.zip', 'w', compression=zipfile.ZIP_LZMA)
                license_lst = list(map(str.lower, ['LICENSE', 'LICENSE.txt', 'LICENSE.md', 'LICENSE.rst',
                                   'COPYING', 'COPYING.txt', 'AUTHORS', 'AUTHORS.txt',
                                   'NOTICE', 'NOTICE.txt']))
                
                def walk_licenses(path2):
                    for i in os.listdir(path2):
                        a = os.path.join(path2, i)
                        if os.path.isdir(a):
                            if i == "licenses":
                                for path in Path(a).rglob("*"):
                                    if path.is_file():
                                        license_zip.write(str(path), arcname=str(path.relative_to(path2)))
                                shutil.rmtree(a)
                            else:
                                walk_licenses(a)
                        else:
                            if i.lower() in license_lst:
                                license_zip.write(a, arcname=os.path.relpath(a, output_dir))
                                os.remove(a)
                
                walk_licenses(output_dir)
                license_zip.close()
                shutil.move("licenses.zip", os.path.join(output_dir, "licenses.zip"))

            self.progress.emit("Очистка install info...")
            lib2_dir = os.path.join(output_dir, "Lib2")
            if os.path.exists(lib2_dir):
                for i in os.listdir(lib2_dir):
                    if i.endswith(".dist-info") or i.endswith(".egg-info"):
                        shutil.rmtree(os.path.join(lib2_dir, i))
            
            if specified_debloat:
                self.progress.emit("Debloat (specified)...")
                specified_path = os.path.join(os.path.dirname(__file__), "debloat_specified.json")
                if os.path.exists(specified_path):
                    with open(specified_path, 'r', encoding='utf-8') as f:
                        specified_data = json.load(f)
                    if isinstance(specified_data, dict) and 'list' in specified_data:
                        specified_list = specified_data['list']
                    else:
                        specified_list = specified_data if isinstance(specified_data, list) else []
                    for i in specified_list:
                        lib2_item = os.path.join(lib2_dir, i)
                        if os.path.exists(lib2_item):
                            if os.path.isfile(lib2_item):
                                os.remove(lib2_item)
                            else:
                                shutil.rmtree(lib2_item)
            
            self.progress.emit("Использование debloat профиля...")
            patterns_dir = os.path.join(os.path.dirname(__file__), "debloat_patterns")
            profile_path = os.path.join(patterns_dir, pattern_debloat)
            if os.path.exists(profile_path):
                with open(profile_path, 'r', encoding='utf-8') as f:
                    profile = json.load(f)
                
                def debloat_1(fold, extr="Lib/"):
                    full_path = os.path.join(output_dir, extr)
                    for i in fold:
                        item_path = os.path.join(full_path, i)
                        if os.path.exists(item_path):
                            if os.path.isfile(item_path):
                                os.remove(item_path)
                            else:
                                shutil.rmtree(item_path)
                
                if 'all' in profile:
                    debloat_1(profile['all'], extr="Lib/")
                    if os.path.exists(lib2_dir):
                        debloat_1(profile['all'], extr="Lib2/")
                
                if 'sys' in profile and profile['sys'].get(platform.system()):
                    debloat_1(profile['sys'][platform.system()], extr="Lib/")
                    if os.path.exists(lib2_dir):
                        debloat_1(profile['sys'][platform.system()], extr="Lib2/")
                
                def walk_profile(path, profile):
                    for i in os.listdir(path):
                        a = os.path.join(path, i)
                        if os.path.isdir(a):
                            if i in profile.get('dirnames', []) or (remove_tests and i.lower() in ['examples', 'example', 'samples', 'sample', 'demos', 'demo', 'test', 'tests']):
                                shutil.rmtree(a)
                            else:
                                walk_profile(a, profile)
                        else:
                            if i.lower() in profile.get('filenames', []):
                                os.remove(a)
                            ext = i.split(".")[-1].lower()
                            if ext in profile.get('extensions', []) or ext in profile.get('filetypes', []):
                                os.remove(a)
                
                walk_profile(os.path.join(output_dir, "Lib"), profile)
                if os.path.exists(lib2_dir):
                    walk_profile(lib2_dir, profile)
            
            self.progress.emit("Компиляция bytecode...")
            
            def walk_compilation(path):
                for i in os.listdir(path):
                    a = os.path.join(path, i)
                    if os.path.isdir(a):
                        walk_compilation(a)
                    else:
                        if i.split(".")[-1].lower() == "py":
                            new = "".join(a.split(".")[:-1])+".pyc"
                            py_compile.compile(a, new, optimize=2)
                            os.remove(a)
            
            if os.path.exists(lib2_dir):
                walk_compilation(lib2_dir)
            
            if main_file and os.path.exists(main_file):
                self.progress.emit("Установка главного файла в build...")
                main_dest = os.path.join(output_dir, os.path.basename(main_file))
                shutil.copy(main_file, main_dest)
                new = os.path.basename(main_file)
                if os.path.basename(main_file).split(".")[-1].lower() == "py":
                    new = "".join(new.split(".")[:-1]) + ".pyc"
                    py_compile.compile(main_dest, os.path.join(output_dir, new), optimize=2)
                    os.remove(main_dest)
            
                self.progress.emit("Выбор правильного интерпретатора...")
                if os.path.basename(main_file).split(".")[-1].lower() == "pyw":
                    extra_letter = "w"
                    pythonw_exe = os.path.join(output_dir, "pythonw.exe")
                    if os.path.exists(pythonw_exe):
                        os.remove(os.path.join(output_dir, "python.exe"))
                else:
                    extra_letter = ""
                    if os.path.exists(os.path.join(output_dir, "pythonw.exe")):
                        os.remove(os.path.join(output_dir, "pythonw.exe"))

                self.progress.emit("Генерация run скрипта...")
                run_file = os.path.join(output_dir, "run.cmd")
                with open(run_file, "w") as f:
                    main_name = os.path.basename(main_file)
                    if main_name.endswith('.py'):
                        main_name = main_name[:-3] + '.pyc'
                    f.write(f"@echo off\ntitle Buildex\npython{extra_letter}.exe {main_name}")
            
            self.progress.emit("Оптимизация размера...")
            
            def walk_optimizer(path):
                for i in os.listdir(path):
                    a = os.path.join(path, i)
                    if os.path.isdir(a):
                        walk_optimizer(a)
                    else:
                        extension = i.split(".")[-1].lower()
                        if use_upx and extension in ["pyd", "dll", "exe"] and i != "vcruntime140.dll":
                            upx_exe = os.path.join(os.path.dirname(__file__), "upx.exe")
                            if os.path.exists(upx_exe):
                                subprocess.run([upx_exe] + upx_commandline.split() + [a], 
                                             check=False, capture_output=True)
                        
                        if extension == "pyc":
                            content = open(a, "rb").read()
                            try:
                                header = pyc.PycHeader()
                                header.analyze_header(content[:16])
                            except Exception:
                                continue
                            try:
                                code = pyc.get_code_info(content, header)
                            except:
                                continue
                            
                            if null_varnames:
                                code = code.replace(co_varnames=tuple(["" for i in range(len(code.co_varnames))]))
                            
                            if erase_headers:
                                code = code.replace(co_filename="",
                                                    co_name="",
                                                    co_qualname="",
                                                    co_linetable=b"",
                                                    co_firstlineno=0)

                            
                            if compress:
                                def stub():
                                    exec(__import__("marshal").loads(__import__("zlib").decompress(b"<PLACEHOLDER>")))
                                stub = stub.__code__
                                stub = stub.replace(co_filename="",
                                     co_name="",
                                     co_qualname="",
                                     co_linetable=b"",
                                     co_firstlineno=0)
                                
                                new_co_consts = []
                                for i in stub.co_consts:
                                    if i == b"<PLACEHOLDER>":
                                        new_co_consts.append(zlib.compress(marshal.dumps(code), 9))
                                    else:
                                        new_co_consts.append(i)
                                
                                code = stub.replace(co_consts=tuple(new_co_consts))
                            
                            new_pyc = header.get_header()
                            new_pyc += marshal.dumps(code)
                            open(a, "wb").write(new_pyc)
            
            walk_optimizer(output_dir)
            
            self.progress.emit("Измерение размера после оптимизаций...")
            size_after = get_dir_size(output_dir)
            size_after_mb = size_after / 1024 / 1024
            ratio = (1 - size_after / size_before) * 100 if size_before > 0 else 0
            self.progress.emit(f"Размер до оптимизаций: {size_before_mb:.2f} MB")
            self.progress.emit(f"Размер после оптимизаций: {size_after_mb:.2f} MB")
            self.progress.emit(f"Ratio: {ratio:.2f}% уменьшение ({size_before_mb - size_after_mb:.2f} MB сэкономлено)")
            
            self.progress.emit("Объединение Lib с Lib2...")
            
            def check_for_bins(dir_path):
                if os.path.isfile(dir_path):
                    return dir_path.split(".")[-1].lower() == "pyc"
                result = []
                for i in os.listdir(dir_path):
                    a = os.path.join(dir_path, i)
                    if os.path.isdir(a):
                        result.append(check_for_bins(a))
                    else:
                        result.append(i.split(".")[-1].lower() == "pyc")
                return all(result)
            
            if os.path.exists(lib2_dir):
                for i in os.listdir(lib2_dir):
                    lib2_item = os.path.join(lib2_dir, i)
                    if not check_for_bins(lib2_item):
                        shutil.move(lib2_item, os.path.join(output_dir, i))
                    else:
                        shutil.move(lib2_item, os.path.join(output_dir, 'Lib', i))
                
                try:
                    os.rmdir(lib2_dir)
                except:
                    pass
            
            self.progress.emit("Пересборка Lib...")
            shutil.make_archive(
                "r",
                "zip",
                output_dir + "/Lib",
            )
            shutil.move("r.zip", output_dir + "/" + lib)
            shutil.rmtree(output_dir + "/Lib")

            self.progress.emit("Сборка завершена!")
            self.finished.emit(True, f"Сборка успешно создана: {output_dir}")
            
        except Exception as e:
            self.finished.emit(False, f"Ошибка: {str(e)}")

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Buildex v1.0")
        self.setGeometry(100, 100, 800, 700)
        
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        layout = QVBoxLayout(central_widget)
        
        embed_group = QGroupBox("Embed Python")
        embed_layout = QVBoxLayout()
        embed_path_layout = QHBoxLayout()
        self.embed_dir_edit = QLineEdit()
        self.embed_dir_btn = QPushButton("Выбрать")
        self.embed_dir_btn.clicked.connect(self.select_embed_dir)
        embed_path_layout.addWidget(self.embed_dir_edit)
        embed_path_layout.addWidget(self.embed_dir_btn)
        embed_layout.addLayout(embed_path_layout)
        embed_group.setLayout(embed_layout)
        layout.addWidget(embed_group)
        
        req_group = QGroupBox("Requirements")
        req_layout = QVBoxLayout()
        req_path_layout = QHBoxLayout()
        self.requirement_edit = QLineEdit()
        self.requirement_btn = QPushButton("Выбрать")
        self.requirement_btn.clicked.connect(self.select_requirement)
        req_path_layout.addWidget(self.requirement_edit)
        req_path_layout.addWidget(self.requirement_btn)
        req_layout.addLayout(req_path_layout)
        req_group.setLayout(req_layout)
        layout.addWidget(req_group)
        
        main_group = QGroupBox("Главный файл")
        main_layout = QVBoxLayout()
        main_path_layout = QHBoxLayout()
        self.main_file_edit = QLineEdit()
        self.main_file_btn = QPushButton("Выбрать")
        self.main_file_btn.clicked.connect(self.select_main_file)
        main_path_layout.addWidget(self.main_file_edit)
        main_path_layout.addWidget(self.main_file_btn)
        main_layout.addLayout(main_path_layout)
        main_group.setLayout(main_layout)
        layout.addWidget(main_group)
        
        output_group = QGroupBox("Выходная папка")
        output_layout = QVBoxLayout()
        output_path_layout = QHBoxLayout()
        self.output_dir_edit = QLineEdit()
        self.output_dir_btn = QPushButton("Выбрать")
        self.output_dir_btn.clicked.connect(self.select_output_dir)
        output_path_layout.addWidget(self.output_dir_edit)
        output_path_layout.addWidget(self.output_dir_btn)
        output_layout.addLayout(output_path_layout)
        output_group.setLayout(output_layout)
        layout.addWidget(output_group)
        
        pyc_group = QGroupBox("PYC Оптимизации")
        pyc_layout = QVBoxLayout()
        self.compress_check = QCheckBox("Сжимать PYC")
        self.compress_check.setChecked(True)
        pyc_layout.addWidget(self.compress_check)
        self.null_varnames_check = QCheckBox("Обнулить varnames (может сломать код с использованием функций globals() и locals(), проверки на это пока нет)")
        self.null_varnames_check.setChecked(True)
        pyc_layout.addWidget(self.null_varnames_check)
        self.erase_headers_check = QCheckBox("Удалить дебаг информацию (убивает трейсбеки, инфу об ошибках и всё такое)")
        pyc_layout.addWidget(self.erase_headers_check)
        pyc_group.setLayout(pyc_layout)
        layout.addWidget(pyc_group)
        
        debloat_group = QGroupBox("Очистка")
        debloat_layout = QVBoxLayout()
        profile_layout = QHBoxLayout()
        profile_layout.addWidget(QLabel("Профиль:"))
        self.pattern_debloat_combo = QComboBox()
        patterns_dir = os.path.join(os.path.dirname(__file__), "debloat_patterns")
        if os.path.exists(patterns_dir):
            for file in os.listdir(patterns_dir):
                if file.endswith('.json'):
                    self.pattern_debloat_combo.addItem(file)
        profile_layout.addWidget(self.pattern_debloat_combo)
        profile_layout.addStretch()
        debloat_layout.addLayout(profile_layout)
        self.specified_debloat_check = QCheckBox("Специфическая очистка (вручную настроенная под модули)")
        self.specified_debloat_check.setChecked(True)
        debloat_layout.addWidget(self.specified_debloat_check)
        self.remove_tests_check = QCheckBox("Вырезать тесты и демки")
        self.remove_tests_check.setChecked(True)
        debloat_layout.addWidget(self.remove_tests_check)
        debloat_group.setLayout(debloat_layout)
        layout.addWidget(debloat_group)
        
        options_group = QGroupBox("Дополнительные опции")
        options_layout = QVBoxLayout()
        self.collect_licenses_check = QCheckBox("Собрать лицензии (для редистрибуции)")
        self.collect_licenses_check.setChecked(True)
        options_layout.addWidget(self.collect_licenses_check)
        self.use_upx_check = QCheckBox("Сжимать испольняемые файлы с помощью UPX")
        self.use_upx_check.setChecked(True)
        options_layout.addWidget(self.use_upx_check)
        upx_cmd_layout = QHBoxLayout()
        upx_cmd_layout.addWidget(QLabel("UPX аргументы:"))
        self.upx_commandline_edit = QLineEdit()
        self.upx_commandline_edit.setText("-q -f -9")
        upx_cmd_layout.addWidget(self.upx_commandline_edit)
        options_layout.addLayout(upx_cmd_layout)
        options_group.setLayout(options_layout)
        layout.addWidget(options_group)
        
        self.log_text = QTextEdit()
        self.log_text.setReadOnly(True)
        layout.addWidget(self.log_text)
        
        button_layout = QHBoxLayout()
        self.build_btn = QPushButton("Собрать")
        self.build_btn.clicked.connect(self.start_build)
        self.build_btn.setStyleSheet("background-color: #4CAF50; color: white; font-weight: bold; padding: 10px;")
        button_layout.addWidget(self.build_btn)
        layout.addLayout(button_layout)
        
        self.build_thread = None
    
    def select_embed_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Выберите папку embed Python")
        if path:
            self.embed_dir_edit.setText(path)
    
    def select_requirement(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выберите requirements.txt", "", "Text Files (*.txt)")
        if path:
            self.requirement_edit.setText(path)
    
    def select_main_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "Выберите главный файл", "", "Python Files (*.py *.pyw)")
        if path:
            self.main_file_edit.setText(path)
    
    def select_output_dir(self):
        path = QFileDialog.getExistingDirectory(self, "Выберите выходную папку")
        if path:
            self.output_dir_edit.setText(path)
    
    def start_build(self):
        if not self.embed_dir_edit.text():
            QMessageBox.warning(self, "Ошибка", "Укажите папку embed Python")
            return
        
        if not self.output_dir_edit.text():
            QMessageBox.warning(self, "Ошибка", "Укажите выходную папку")
            return
        
        if not os.path.exists(self.embed_dir_edit.text()):
            QMessageBox.warning(self, "Ошибка", "Путь к embed Python не существует")
            return
        
        config = {
            'requirement': self.requirement_edit.text() if self.requirement_edit.text() else '',
            'main_file': self.main_file_edit.text() if self.main_file_edit.text() else '',
            'embed_dir': self.embed_dir_edit.text(),
            'output_dir': self.output_dir_edit.text(),
            'compress': self.compress_check.isChecked(),
            'null_varnames': self.null_varnames_check.isChecked(),
            'erase_headers': self.erase_headers_check.isChecked(),
            'pattern_debloat': self.pattern_debloat_combo.currentText(),
            'specified_debloat': self.specified_debloat_check.isChecked(),
            'remove_tests': self.remove_tests_check.isChecked(),
            'collect_licenses': self.collect_licenses_check.isChecked(),
            'use_upx': self.use_upx_check.isChecked(),
            'upx_commandline': self.upx_commandline_edit.text()
        }
        
        self.build_btn.setEnabled(False)
        self.log_text.clear()
        
        self.build_thread = BuildThread(config)
        self.build_thread.progress.connect(self.update_log)
        self.build_thread.finished.connect(self.build_finished)
        self.build_thread.start()
    
    def update_log(self, message):
        self.log_text.append(message)
    
    def build_finished(self, success, message):
        self.build_btn.setEnabled(True)
        
        if success:
            QMessageBox.information(self, "Успех", message)
        else:
            QMessageBox.critical(self, "Ошибка", message)

if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())

