#!/usr/bin/env python3showMinimized
# -*- coding: utf-8 -*-
"""
进度对话框 - 简化版本
直接使用 packer.py 的 BatchPacker 实现打包逻辑
"""

import sys
import time
import threading
from PyQt6.QtWidgets import QMainWindow, QFileDialog, QMessageBox, QVBoxLayout, QWidget
from PyQt6.QtCore import Qt, pyqtSignal, QTimer
from ProgressDialog_ui import Ui_ProgressDialog
from packer import BatchPacker, PackingProgress, PackingResult
from settings import settings, FALLBACKS


class ProgressDialog(QMainWindow):
    """进度对话框 - 简化版本"""
    
    # 定义信号
    log_signal = pyqtSignal(str)  # 日志信号
    status_signal = pyqtSignal(str)  # 状态信号
    progress_signal = pyqtSignal(float)  # 进度信号
    close_signal = pyqtSignal()  # 关闭信号
    # 打包安装测试用：打包结束后回传 (是否全部成功, 成功产出的 pak 路径列表)
    finished_signal = pyqtSignal(bool, list)

    def __init__(self, config, mod_list, parent=None, on_finished=None, quiet=False):
        """
        初始化进度对话框
        
        参数:
            config: 打包配置字典
            mod_list: MOD名称列表
            parent: 父窗口
            quiet: 打包安装测试用——完成后不弹「打包完成」框，自动关闭进度窗
        """
        super().__init__(parent)
        
        # 保存参数
        self.config = config
        self.mod_list = mod_list
        self.quiet = bool(quiet)
        self.on_finished = on_finished   # 打包安装测试：完成回调
        if on_finished:
            self.finished_signal.connect(on_finished)

        # 初始化UI
        self.ui = Ui_ProgressDialog()
        self.ui.setupUi(self)
        
        # 初始化变量
        self.batch_packer = None
        self.packing_thread = None
        self.is_cancelled = False
        self.start_time = time.time()
        self.results = []
        self._last_pct = 0.0
        
        # 合并包开关
        self.merge = bool(config.get("merge")) if isinstance(config, dict) else False
        self.output_name = (config.get("output_name") or "MergedMods") if isinstance(config, dict) else "MergedMods"

        # 设置窗口属性
        if self.merge:
            self.setWindowTitle(f"合并打包进度 ({len(mod_list)}个MOD → 1个pak)")
        else:
            self.setWindowTitle(f"批量打包进度 ({len(mod_list)}个MOD)")
        
        # 连接信号和槽
        self._connect_signals()
        
        # 初始化UI状态
        self._init_ui()
        
        # 开始打包
        self.start_packing()
    
    def _connect_signals(self):
        """连接信号和槽"""
        # 连接自定义信号
        self.log_signal.connect(self.log_message)
        self.status_signal.connect(self.update_status)
        self.progress_signal.connect(self.update_progress)
        self.close_signal.connect(self.close)
        
        # 连接按钮信号
        self.ui.cancelButton.clicked.connect(self.on_cancel_clicked)
        self.ui.minimizeButton.clicked.connect(self.showMinimized)
        
        # 连接菜单项信号
        if hasattr(self.ui, 'actionSaveLog'):
            self.ui.actionSaveLog.triggered.connect(self.save_log)
        if hasattr(self.ui, 'actionShowModProgress'):
            self.ui.actionShowModProgress.triggered.connect(
                self.on_show_mod_progress_changed
            )
    
    def _init_ui(self):
        """初始化UI状态"""
        # R21：真实进度/耗时，1 秒刷新一次（原来 timeLabel 是静态占位）
        self.ui_timer = QTimer(self)
        self.ui_timer.timeout.connect(self.update_time_label)
        self.ui_timer.start(1000)

        # 设置进度条
        self.ui.progressBar.setValue(0)
        
        # 更新状态
        self.update_status("准备开始...")
        
        # 更新统计
        self.update_stats(0, 0, 0)
        
        # 设置日志区为只读
        if hasattr(self.ui, 'logTextEdit'):
            self.ui.logTextEdit.setReadOnly(True)
        
        # 记录开始信息
        self.log_message("=" * 50)
        self.log_message(f"批量打包工具启动 - {time.strftime('%Y-%m-%d %H:%M:%S')}")
        # 工程名：优先用传入的配置，没有就从设置里取
        project_name = (self.config.get("project_name") if isinstance(self.config, dict) else "") \
            or settings.get("project_name", FALLBACKS["project_name"])
        self.log_message(f"目标工程名: {project_name}")
        self.log_message(f"pak 内路径: ../../../{project_name}/Content/Mods/<MOD名>/")

        if self.merge:
            self.log_message(f"合并包模式：{len(self.mod_list)} 个MOD -> {self.output_name}.pak")
        else:
            self.log_message(f"分别打包模式：准备打包 {len(self.mod_list)} 个MOD")
        self.log_message("=" * 50)
        
        for i, mod_name in enumerate(self.mod_list, 1):
            self.log_message(f"{i:2d}. {mod_name}")
    
    def start_packing(self):
        """开始打包"""
        try:
            # 验证配置
            self._validate_config()
            
            # 创建批量打包器
            self.batch_packer = BatchPacker(self.config)
            
            # 在新线程中执行打包
            self.packing_thread = threading.Thread(
                target=self._run_packing,
                daemon=True
            )
            self.packing_thread.start()
            
            self.log_message("打包线程已启动")
            
        except Exception as e:
            error_msg = f"启动打包失败: {str(e)}"
            self.log_message(f"❌ {error_msg}")
            self.update_status("启动失败")
            QMessageBox.critical(self, "启动失败", error_msg)
    
    def _validate_config(self):
        """验证配置"""
        required_keys = ["source_root", "output_dir", "temp_dir", "unreal_pak_path"]
        missing_keys = [key for key in required_keys if key not in self.config]
        
        if missing_keys:
            raise ValueError(f"配置缺少必要键: {missing_keys}")
        
        # 验证路径
        if not self.config.get("source_root"):
            raise ValueError("源路径未设置")
        
        if not self.config.get("unreal_pak_path"):
            raise ValueError("UnrealPak.exe路径未设置")
    
    def _run_packing(self):
        """在新线程中运行打包逻辑"""
        try:
            # 定义进度回调
            def on_progress(progress: PackingProgress, message: str):
                """进度回调函数"""
                if self.is_cancelled:
                    return
                
                # 通过信号更新UI（线程安全）
                if progress:
                    self.progress_signal.emit(progress.progress_percentage)
                    self.status_signal.emit(f"{progress.current_step.value}: {progress.current_mod}")
                
                if message:
                    self.log_signal.emit(message)
            
            # 定义MOD完成回调
            def on_mod_complete(result: PackingResult):
                """单个MOD完成回调"""
                if self.is_cancelled:
                    return
                
                # 保存结果
                self.results.append(result)
                
                # 更新统计
                success_count = sum(1 for r in self.results if r.status.value == "已完成")
                fail_count = sum(1 for r in self.results if r.status.value == "失败")
                
                # 发送信号更新UI
                self.log_signal.emit(f"{result.mod_name} - {result.status.value}")
                
                if result.status.value == "失败" and result.error_message:
                    self.log_signal.emit(f"    错误: {result.error_message}")
            
            # 执行批量打包
            self.log_signal.emit("开始批量打包...")
            self.status_signal.emit("开始打包...")
            
            results = self.batch_packer.pack_mods(
                self.mod_list, on_progress, on_mod_complete
            )
            
            # 处理完成
            self._handle_completion(results)
            
        except Exception as e:
            error_msg = f"打包过程中出错: {str(e)}"
            self.log_signal.emit(f"❌ {error_msg}")
            self.status_signal.emit("打包出错")
            
            # 打包安装测试：失败也要通知（上游据此跳过安装/启动）
            self.finished_signal.emit(False, [])

            # 在主线程中显示错误（打包安装测试由主窗日志汇总，不再弹窗打断）
            if not getattr(self, "quiet", False):
                QTimer.singleShot(0, lambda: QMessageBox.critical(
                    self, "打包出错", error_msg
                ))
    
    def _handle_completion(self, results):
        """处理打包完成"""
        # 统计结果
        success_count = sum(1 for r in results if r.status.value == "已完成")
        fail_count = sum(1 for r in results if r.status.value == "失败")
        cancelled_count = sum(1 for r in results if r.status.value == "已取消")
        
        # 计算总耗时
        total_time = time.time() - self.start_time
        
        # 更新UI
        self.progress_signal.emit(100.0)
        self.status_signal.emit("打包完成")
        
        # 显示结果
        result_msg = (
            f"\n{'='*50}\n"
            f"批量打包完成！\n"
            f"成功: {success_count}个\n"
            f"失败: {fail_count}个\n"
            f"取消: {cancelled_count}个\n"
            f"总耗时: {total_time:.1f}秒\n"
            f"{'='*50}"
        )
        self.log_signal.emit(result_msg)
        
        # 更新取消按钮文本
        self.ui.cancelButton.setText("取消")
        self.ui.cancelButton.setEnabled(True)

        # ★ 打包安装测试：成功且没取消时，把本次产出的 pak 回传上游。
        #   有任何一个失败就整体判 False —— 绝不拿部分产物去安装测试。
        succeeded = [r.output_file for r in results
                     if r.status.value == "已完成" and r.output_file]
        all_ok = (fail_count == 0 and cancelled_count == 0
                  and success_count > 0 and bool(succeeded))
        self.finished_signal.emit(all_ok, succeeded if all_ok else [])

        # 打包安装测试：不弹「打包完成」框，进度窗自动关闭；普通打包照旧提示。
        finish_msg = f"批量打包完成\n成功: {success_count}个, 失败: {fail_count}个\n耗时: {total_time:.1f}秒"
        if not getattr(self, "quiet", False):
            QTimer.singleShot(0, lambda: QMessageBox.information(
                self, "打包完成", finish_msg
            ))
        QTimer.singleShot(0, self.close)

    
    def on_cancel_clicked(self):
        """取消按钮点击"""
        if self.batch_packer and not self.is_cancelled:
            # 取消打包
            self.is_cancelled = True
            self.batch_packer.cancel()
            self.update_status("正在取消...")
            self.ui.cancelButton.setEnabled(False)
            self.log_message("用户取消打包")
        else:
            # 关闭窗口
            self.close()
            
    
    def on_show_mod_progress_changed(self, checked):
        """显示/隐藏单个MOD进度条"""
        if hasattr(self.ui, 'modProgressBar'):
            self.ui.modProgressBar.setVisible(checked)
    
    def save_log(self):
        """保存日志到文件"""
        if not hasattr(self.ui, 'logTextEdit'):
            return
        
        filename, _ = QFileDialog.getSaveFileName(
            self, "保存日志", "", "文本文件 (*.txt);;所有文件 (*)"
        )
        if filename:
            try:
                with open(filename, 'w', encoding='utf-8') as f:
                    f.write(self.ui.logTextEdit.toPlainText())
                self.log_message(f"✅ 日志已保存到: {filename}")
            except Exception as e:
                QMessageBox.critical(self, "保存失败", f"保存日志失败:\n{str(e)}")
    
    def log_message(self, message: str):
        """添加日志消息（槽函数）"""
        if hasattr(self.ui, 'logTextEdit'):
            timestamp = time.strftime("%H:%M:%S", time.localtime())
            self.ui.logTextEdit.append(f"[{timestamp}] {message}")
            
            # 自动滚动到底部
            if hasattr(self.ui, 'actionAutoScroll') and self.ui.actionAutoScroll.isChecked():
                scrollbar = self.ui.logTextEdit.verticalScrollBar()
                scrollbar.setValue(scrollbar.maximum())
    
    def update_status(self, message: str):
        """更新状态（槽函数）；currentFileLabel 接真实当前 MOD。"""
        if hasattr(self.ui, 'statusLabel'):
            self.ui.statusLabel.setText(f"状态: {message}")
        if hasattr(self.ui, 'currentFileLabel'):
            current = message.split(": ", 1)[1] if ": " in message else message
            self.ui.currentFileLabel.setText(f"当前文件: {current}")

    def update_progress(self, percentage: float):
        """更新进度条（槽函数）"""
        self._last_pct = float(percentage or 0)
        if hasattr(self.ui, 'progressBar'):
            self.ui.progressBar.setValue(int(self._last_pct))
        self.update_time_label()
    
    def update_stats(self, total, success, fail):
        """更新统计信息"""
        if hasattr(self.ui, 'statsLabel'):
            self.ui.statsLabel.setText(f"总计: {total} | 成功: {success} | 失败: {fail}")
    
    def update_time_label(self):
        """R21：耗时 + 按当前百分比估算剩余时间（真实进度，不再静态占位）"""
        if hasattr(self.ui, 'timeLabel'):
            elapsed = time.time() - self.start_time
            elapsed_str = time.strftime("%H:%M:%S", time.gmtime(elapsed))
            pct = max(0.0, min(100.0, self._last_pct))
            if pct >= 1:
                remain = elapsed * (100 - pct) / pct
                remain_str = time.strftime("%H:%M:%S", time.gmtime(remain))
            else:
                remain_str = "--:--:--"
            self.ui.timeLabel.setText(
                f"耗时: {elapsed_str} | 进度: {int(pct)}% | 预计剩余: {remain_str}")
    
    def closeEvent(self, event):
        """窗口关闭事件"""
        if hasattr(self, "ui_timer"):
            self.ui_timer.stop()
        if self.packing_thread and self.packing_thread.is_alive():
            reply = QMessageBox.question(
                self, "确认关闭",
                "打包仍在进行中，确定要关闭窗口吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )
            
            if reply == QMessageBox.StandardButton.Yes:
                self.is_cancelled = True
                if self.batch_packer:
                    self.batch_packer.cancel()
                self.close_signal.emit()
                event.accept()
            else:
                event.ignore()
        else:
            self.close_signal.emit()
            event.accept()


def test_simple():
    """
    简单测试函数

    ★ 这里不写任何真实路径 —— 路径留空由程序自动探测，
      或从 settings.ini 读。测试用例只是演示窗口长什么样。
    """
    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv)

    # 测试配置（路径留空，交由默认逻辑处理）
    config = {
        "source_root": settings.get("cooked_mods_root", ""),
        "output_dir": ".",
        "temp_dir": "_TempWorking",
        "unreal_pak_path": settings.get("unreal_pak_path", ""),
        "project_name": settings.get("project_name", FALLBACKS["project_name"]),
        "merge": False,
        "output_name": "",
    }

    # 测试MOD列表（示例名字，不是真实 MOD）
    mod_list = ["SampleModA", "SampleModB", "SampleModC"]

    # 创建并显示窗口
    dialog = ProgressDialog(config, mod_list)
    dialog.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    test_simple()