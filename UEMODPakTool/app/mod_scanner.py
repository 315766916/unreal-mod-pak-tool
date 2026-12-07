#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MOD 扫描器模块
功能：扫描指定路径下的 MOD 文件夹，返回 MOD 列表
"""

import os
import sys
from typing import List, Dict, Optional
from PyQt6.QtWidgets import QWidget, QListWidget, QListWidgetItem, QMessageBox
from PyQt6.QtCore import Qt, QThread, pyqtSignal

class ModScanner:
    """MOD 扫描器类"""
    
    def __init__(self, parent_widget: Optional[QWidget] = None):
        self.parent_widget = parent_widget
    
    def scan_mod_folders(self, base_path: str) -> List[str]:
        """
        扫描指定路径下的 MOD 文件夹
        
        参数:
            base_path: 基础路径（如 UE 项目路径）
        
        返回:
            包含 MOD 文件夹名称的列表
        """
        if not os.path.exists(base_path):
            return []
        
        # MOD 文件夹的预期路径结构
        mods_base_path = os.path.join(base_path, "Mods")
        
        if not os.path.exists(mods_base_path):
            return []
        
        # 扫描 MOD 文件夹
        mod_folders = []
        
        try:
            for item in os.listdir(mods_base_path):
                item_path = os.path.join(mods_base_path, item)
                
                # 只处理文件夹，忽略文件
                if os.path.isdir(item_path):
                    # 跳过隐藏文件夹和系统文件夹
                    if not item.startswith('.'):
                        mod_folders.append(item)
            
            # 按字母顺序排序
            mod_folders.sort()
            
        except Exception as e:
            # 不在后台线程中显示对话框
            print(f"扫描错误: {str(e)}")
        
        return mod_folders
    
    def populate_list_widget(self, list_widget: QListWidget, mod_folders: List[str],
                             checked=None):
        """
        将 MOD 文件夹填充到 QListWidget 中。

        checked: 本会话内已勾选的 MOD 名集合；传入时恢复勾选（R10）。
        提示项/扫描中项带 UserRole="hint"，绝不当 MOD 勾选。
        """
        if list_widget is None:
            return

        # 主线程里由调用方触发；工作线程只负责扫描，不碰控件。
        list_widget.clear()

        for mod_name in mod_folders:
            item = QListWidgetItem(mod_name)
            item.setData(Qt.ItemDataRole.UserRole, "mod")
            state = (Qt.CheckState.Checked
                     if checked and mod_name in checked
                     else Qt.CheckState.Unchecked)
            item.setCheckState(state)
            list_widget.addItem(item)


class ScannerWorker(QThread):
    """后台扫描工作线程（避免界面卡顿）"""
    
    # 定义信号
    scan_completed = pyqtSignal(list)  # 扫描完成信号
    scan_error = pyqtSignal(str)       # 扫描错误信号
    status_update = pyqtSignal(str)    # 状态更新信号
    
    def __init__(self, base_path: str):
        super().__init__()
        self.base_path = base_path
    
    def run(self):
        """线程执行函数"""
        try:
            # 发送扫描开始状态
            self.status_update.emit("开始扫描...")
            
            scanner = ModScanner()
            mod_folders = scanner.scan_mod_folders(self.base_path)
            
            # 发送扫描结果
            self.status_update.emit(f"扫描完成，找到 {len(mod_folders)} 个MOD")
            self.scan_completed.emit(mod_folders)
            
        except Exception as e:
            error_msg = f"扫描失败: {str(e)}"
            self.status_update.emit(error_msg)
            self.scan_error.emit(error_msg)