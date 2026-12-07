#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
MOD 批量打包引擎 - 简化版本
基于《批量打包mod.bat》和《一键搞定.bat》的逻辑
"""

import os
import shutil
import struct
import subprocess
import time
import traceback
from pathlib import Path
from typing import List, Dict, Optional, Callable, Any
from dataclasses import dataclass, field
from enum import Enum

from settings import settings, FALLBACKS
import paths
import boundary  # R10：写操作统一走 safe_* 网关

# ============================================================================
# 配置变量（在文件开头，便于修改）
# ============================================================================

# 默认配置
#
# ★ 路径一律从 settings.ini / paths 读取，这里不写任何具体路径。
#   留空 = 未配置，由调用方提示用户填写或自动探测。
#   output_dir / temp_dir 是"程序自己的目录"，与个人环境无关，由 paths 统一算。
DEFAULT_CONFIG = {
    "source_root": settings.get("cooked_mods_root", ""),
    "output_dir": paths.OUTPUT_DIR,
    "temp_dir": paths.TEMP_DIR,
    "unreal_pak_path": settings.get("unreal_pak_path", ""),
    # 目标游戏工程名：pak 内的顶层目录名（../../../<工程名>/Content/Mods/...）
    "project_name": settings.get("project_name", FALLBACKS["project_name"]),
    # 合并包：True = 所有选中 MOD 打进同一个 pak；False = 每个 MOD 一个 pak
    "merge": False,
    # 合并包输出文件名（不含 .pak），为空时默认 MergedMods
    "output_name": ""
}

# 默认工程名（设置里没配、UI 也没填时的兜底）
DEFAULT_PROJECT_NAME = settings.get("project_name", FALLBACKS["project_name"])

# ★ pak 格式版本（FPakInfo::Version）
#   实测结论：游戏 / UE4SS 只能正常加载 **version 3** 的 pak，
#   也就是 UE4 时代那份 2016 年的 UnrealPak.exe 产出的格式。
#   引擎自带的 UE5.4 UnrealPak.exe 产出的是 version 11，游戏加载失败。
#   所以打包后会强制校验版本，不对就报错，避免静默产出坏包。
EXPECTED_PAK_VERSION = 3

# 小于这个体积就当空包。UnrealPak 在 "Collected 0 files" 时仍会返回退出码 0，
# 并留下一个 54 字节的空 pak —— 属于静默失败，必须认出来。
EMPTY_PAK_BYTES = 200

# 调试开关
DEBUG_MODE = True

# ============================================================================
# 数据结构定义
# ============================================================================

class PackerStatus(Enum):
    """打包状态枚举"""
    PREPARING = "准备中"
    COPYING_FILES = "复制文件"
    GENERATING_LIST = "生成文件列表"
    PACKING = "打包中"
    COMPLETED = "已完成"
    FAILED = "失败"
    CANCELLED = "已取消"

@dataclass
class PackingProgress:
    """打包进度信息"""
    current_mod: str                     # 当前处理的MOD名称
    current_step: PackerStatus          # 当前步骤
    progress_percentage: float          # 进度百分比 (0-100)
    current_file: str = ""              # 当前处理的文件
    total_files: int = 0                # 总文件数
    processed_files: int = 0            # 已处理文件数
    elapsed_time: float = 0.0           # 已用时间（秒）
    estimated_time: float = 0.0         # 预计剩余时间（秒）

@dataclass
class PackingResult:
    """打包结果"""
    mod_name: str                      # MOD名称
    status: PackerStatus               # 状态
    output_file: str = ""              # 输出文件路径
    error_message: str = ""            # 错误信息
    file_size: int = 0                 # 输出文件大小（字节）
    processing_time: float = 0.0       # 处理时间（秒）

# ============================================================================
# 异常类
# ============================================================================

class PackerError(Exception):
    """打包异常基类"""
    pass

class PathError(PackerError):
    """路径错误"""
    pass

class CopyError(PackerError):
    """文件复制错误"""
    pass

class UnrealPakError(PackerError):
    """UnrealPak打包错误"""
    pass

# ============================================================================
# 辅助函数
# ============================================================================

def debug_log(message: str):
    """调试日志输出"""
    if DEBUG_MODE:
        timestamp = time.strftime("%H:%M:%S", time.localtime())
        print(f"[{timestamp}] {message}")


def read_pak_version(pak_path: str):
    """
    读取 pak 的格式版本号（FPakInfo::Version）。

    FPakInfo 写在 pak 文件**末尾**（不是文件头），所以从尾部倒着找 magic。

    返回：版本号(int)；读不出来返回 None
    """
    try:
        MAGIC = 0x5A6F12E1
        with open(pak_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 256))
            tail = f.read()
        idx = tail.rfind(struct.pack("<I", MAGIC))
        if idx < 0:
            return None
        return struct.unpack_from("<i", tail, idx + 4)[0]
    except Exception:
        return None

def format_size(bytes_size: int) -> str:
    """格式化文件大小"""
    for unit in ['B', 'KB', 'MB', 'GB']:
        if bytes_size < 1024.0:
            return f"{bytes_size:.1f} {unit}"
        bytes_size /= 1024.0
    return f"{bytes_size:.1f} TB"

def format_time(seconds: float) -> str:
    """格式化时间"""
    if seconds < 60:
        return f"{seconds:.1f} 秒"
    elif seconds < 3600:
        minutes = seconds / 60
        return f"{minutes:.1f} 分钟"
    else:
        hours = seconds / 3600
        return f"{hours:.1f} 小时"

# ============================================================================
# 核心打包类
# ============================================================================

class ModPacker:
    """单个MOD打包器"""
    
    def __init__(self, config: Dict[str, Any]):
        """
        初始化打包器
        
        参数:
            config: 配置字典
        """
        self.config = config
        self._cancelled = False
        self.start_time = time.time()

        # 目标游戏工程名（pak 内顶层目录）
        self.project_name = (config.get("project_name") or DEFAULT_PROJECT_NAME).strip().strip("\\/")
        if not self.project_name:
            self.project_name = DEFAULT_PROJECT_NAME

        # 验证配置
        self._validate_config()
    
    def _validate_config(self):
        """验证配置"""
        required_keys = ["source_root", "output_dir", "temp_dir", "unreal_pak_path"]
        missing_keys = [key for key in required_keys if key not in self.config]
        
        if missing_keys:
            raise PackerError(f"配置缺少必要键: {missing_keys}")
        
        # 验证 UnrealPak.exe 是否存在
        if not os.path.exists(self.config["unreal_pak_path"]):
            raise PathError(f"UnrealPak.exe 不存在: {self.config['unreal_pak_path']}")
    
    def cancel(self):
        """取消打包"""
        self._cancelled = True
    
    def pack_single_mod(self, mod_name: str, 
                        progress_callback: Optional[Callable[[PackingProgress, str], None]] = None) -> PackingResult:
        """打包单个MOD"""
        # 初始化结果对象
        result = PackingResult(mod_name=mod_name, status=PackerStatus.PREPARING)
        result.start_time = time.time()
        
        try:
            # 步骤1: 准备源路径和临时路径
            mod_source_path = os.path.join(self.config["source_root"], mod_name)
            mod_temp_base = os.path.join(self.config["temp_dir"], mod_name)  # _TempWorking\MOD_NAME
            
            debug_log(f"开始打包: {mod_name}")
            debug_log(f"源路径: {mod_source_path}")
            debug_log(f"临时基础路径: {mod_temp_base}")
            
            # 检查源路径是否存在
            if not os.path.exists(mod_source_path):
                raise FileNotFoundError(f"源路径不存在: {mod_source_path}")
            
            # 步骤2: 复制文件
            self._update_progress(progress_callback, mod_name, PackerStatus.COPYING_FILES, 20, "复制文件...")
            
            copied_files = self._copy_mod_files(mod_source_path, mod_temp_base, mod_name)
            
            if copied_files == 0:
                raise PackerError(f"没有找到文件可复制: {mod_name}")
            
            debug_log(f"复制完成: {copied_files} 个文件")
            
            # 步骤3: 生成响应文件
            self._update_progress(progress_callback, mod_name, PackerStatus.GENERATING_LIST, 60, "生成响应文件...")
            

            # 在 pack_single_mod 方法中添加调试
            debug_log(f"=== 传入 _generate_response_file 的参数 ===")
            debug_log(f"1. mod_temp_base: {mod_temp_base}")
            debug_log(f"2. 计算完整路径: {os.path.join(mod_temp_base, self.project_name, 'Content', 'Mods', mod_name)}")
            debug_log(f"3. 完整路径是否存在: {os.path.exists(os.path.join(mod_temp_base, self.project_name, 'Content', 'Mods', mod_name))}")


            response_file = self._generate_response_file(mod_temp_base, mod_name)
            
            if self._cancelled:
                result.status = PackerStatus.CANCELLED
                result.processing_time = time.time() - result.start_time
                return result
            
            # 步骤4: 执行打包
            self._update_progress(progress_callback, mod_name, PackerStatus.PACKING, 80, "调用UnrealPak打包...")
            
            output_file = self._run_unreal_pak(mod_name, response_file ,mod_temp_base)
            
            if self._cancelled:
                result.status = PackerStatus.CANCELLED
                result.processing_time = time.time() - result.start_time
                return result
            
            # 步骤5: 完成
            result.status = PackerStatus.COMPLETED
            result.output_file = output_file
            result.file_size = os.path.getsize(output_file) if os.path.exists(output_file) else 0
            result.processing_time = time.time() - result.start_time
            
            debug_log(f"打包完成: {mod_name} ({format_size(result.file_size)})")
            
            # 清理临时文件
            #if os.path.exists(mod_temp_base):
            #    shutil.rmtree(mod_temp_base)
            #    debug_log(f"清理临时目录: {mod_temp_base}")
            #注释掉上面这三行可以不删除临时文件


        except Exception as e:
            result.status = PackerStatus.FAILED
            result.error_message = str(e)
            result.processing_time = time.time() - result.start_time
            debug_log(f"打包失败: {mod_name} - {str(e)}")
        
        return result
    
    def _copy_mod_files(self, source_path: str, dest_base: str, mod_name: str) -> int:
        r"""
        复制MOD文件到正确的临时目录结构

        参数:
            source_path: 源MOD文件夹路径
            dest_base: 目标基础路径（_TempWorking\MOD_NAME）
            mod_name: MOD名称

        返回:
            复制的文件数量
        """

        debug_log(f"=== 详细调试: {mod_name} ===")

        # 1. 检查文件扩展名分布
        ext_dist = {}
        for root, dirs, files in os.walk(source_path):
            for file in files:
                ext = os.path.splitext(file)[1].lower()
                ext_dist[ext] = ext_dist.get(ext, 0) + 1
        
        debug_log(f"文件扩展名分布: {ext_dist}")

        # 2. 检查文件名中的特殊字符
        special_files = []
        for root, dirs, files in os.walk(source_path):
            for file in files[:20]:  # 只检查前20个
                if any(c in file for c in ' 中文[](){}<>!@#$%^&*'):
                    special_files.append(os.path.join(root, file))
        
        if special_files:
            debug_log(f"包含特殊字符的文件: {special_files[:5]}")
        
        # 3. 检查路径深度
        max_depth = 0
        for root, dirs, files in os.walk(source_path):
            depth = root.replace(source_path, '').count(os.sep)
            if depth > max_depth:
                max_depth = depth
        
        debug_log(f"最大路径深度: {max_depth}")
        


        if not os.path.exists(source_path):
            raise FileNotFoundError(f"源路径不存在: {source_path}")
        
        # 构建完整的目标路径：<临时根>/<工程名>/Content/Mods/<MOD名>
        full_dest_path = os.path.join(dest_base, self.project_name, "Content", "Mods", mod_name)
        
        debug_log(f"复制文件:")
        debug_log(f"  源路径: {source_path}")
        debug_log(f"  目标路径: {full_dest_path}")
        
        # 确保目标目录存在
        boundary.safe_makedirs(full_dest_path)
        
        # 获取源文件夹中的所有文件
        all_files = []
        for root, dirs, files in os.walk(source_path):
            for file in files:
                src_file = os.path.join(root, file)
                all_files.append(src_file)
        
        total_files = len(all_files)
        debug_log(f"找到 {total_files} 个文件需要复制")
        
        if total_files == 0:
            return 0
        
        # 复制文件
        copied_count = 0
        for src_file in all_files:
            try:
                # 计算目标文件路径
                rel_path = os.path.relpath(src_file, source_path)
                dst_file = os.path.join(full_dest_path, rel_path)
                
                # 确保目标目录存在
                boundary.safe_makedirs(os.path.dirname(dst_file))

                # 复制文件
                boundary.safe_copy2(src_file, dst_file)
                copied_count += 1
                
            except Exception as e:
                debug_log(f"复制失败 {src_file}: {str(e)}")
        
        debug_log(f"成功复制 {copied_count}/{total_files} 个文件")
        return copied_count
    
    def _generate_response_file(self, mod_temp_path: str, mod_name: str) -> str:
        r"""
        生成响应文件 - 完全按照BAT文件格式

        格式: "相对路径\*.*" "..\..\..\*.*"
        """
        debug_log(f"=== _generate_response_file 接收参数 ===")
        debug_log(f"1. 接收的 mod_temp_path: {mod_temp_path}")
        debug_log(f"2. 接收的 mod_name: {mod_name}")
        debug_log(f"3. 临时目录配置: {self.config['temp_dir']}")




        response_file = os.path.join(self.config["temp_dir"], f"{mod_name}_files.txt")
        
        # 计算相对于临时目录的路径
        temp_dir = self.config["temp_dir"]
        rel_path = os.path.relpath(mod_temp_path, temp_dir)

        debug_log(f"4. 计算的相对路径: {rel_path}")

        rel_path = rel_path.replace('/', '\\')
        
        # BAT简洁格式
        response_content = f'"{rel_path}\\*.*" "..\\..\\..\\*.*"'
        
        debug_log(f"生成响应文件: {response_file}")
        debug_log(f"临时目录: {temp_dir}")
        debug_log(f"MOD相对路径: {rel_path}")
        debug_log(f"响应内容: {response_content}")
        
        # 以二进制模式写入ASCII编码
        with boundary.safe_open(response_file, 'wb') as f:
            f.write(response_content.encode('ascii'))
        
        return response_file
    
    def _write_response_file(self, response_file: str, content: str, encoding: str):
        """
        写响应文件（UnrealPak -create= 用的那个文本文件）。

        ★ 编码是个坑：这份 UE4 时代的 UnrealPak.exe 读响应文件时不按 UTF-8 处理，
          路径里一旦出现中文，写 ascii 会当场 UnicodeEncodeError，写 utf-8 又可能
          "Collected 0 files" 然后静默产出 54 字节空包。
          所以这里对非 ASCII 内容按 utf-8 → utf-8-sig → gbk 依次重试，
          直到真的打出非空包为止（见 _run_unreal_pak）。
        """
        with boundary.safe_open(response_file, "w", encoding=encoding) as f:
            f.write(content)

    def _run_unreal_pak(self, mod_name: str, response_file: str, mod_temp_base: str) -> str:
        r"""
        调用 UnrealPak 打包。

        临时目录结构是 <temp>/<工程名>/Content/... ，
        响应文件里用 ..\..\..\*.* 把挂载点剥掉，
        于是 pak 内路径就是 ../../../<工程名>/Content/... ——和挂载点要求一致。

        ★ 必须用绝对路径，且执行时要切到输出目录（相对路径会 Collected 0 files）。
        ★ 含非 ASCII 路径时会自动换编码重试，避免"成功退出但产出空包"。
        """
        output_dir = self.config["output_dir"]
        output_file = os.path.join(output_dir, f"{mod_name}.pak")

        # 切换到输出目录（关键！）
        original_dir = os.getcwd()
        os.chdir(output_dir)

        try:
            response_file = os.path.join(output_dir, f"{mod_name}_files.txt")
            response_content = f'"{mod_temp_base}\\*.*" "..\\..\\..\\*.*"'

            debug_log(f"生成响应文件: {response_file}")
            debug_log(f"响应内容: {response_content}")

            # 能过 ascii 就用 ascii（和以前一样最稳）；过不了就逐个试别的编码
            try:
                response_content.encode("ascii")
                encodings = ["ascii"]
            except UnicodeEncodeError:
                encodings = ["utf-8", "utf-8-sig", "gbk"]
                debug_log("路径含非 ASCII 字符，将依次尝试多种响应文件编码")

            last = None
            for enc in encodings:
                # 上一轮可能留下坏产物，清掉再试，否则会把空包当成功
                if os.path.exists(output_file):
                    try:
                        boundary.safe_remove(output_file,
                                             purpose="重试前清理上轮坏产物")
                    except Exception:
                        pass

                self._write_response_file(response_file, response_content, enc)

                cmd = f'"{self.config["unreal_pak_path"]}" "{output_file}" -create="{response_file}" -compress'
                debug_log(f"执行命令: {cmd}")

                last = subprocess.run(
                    cmd,
                    shell=True,
                    capture_output=True,
                    text=True,
                    encoding="gbk",
                    errors="replace",
                    timeout=900,   # 大包/大量文件时 300 秒不够
                )

                if last.stdout:
                    for line in last.stdout.split("\n"):
                        if ("Added" in line or "Collected" in line
                                or "Error" in line or "Failed" in line):
                            debug_log(f"[UnrealPak] {line}")

                size = os.path.getsize(output_file) if os.path.exists(output_file) else 0
                debug_log(f"返回码: {last.returncode} | 产物 {size} 字节 | 响应编码 {enc}")
                if size >= EMPTY_PAK_BYTES:
                    break   # 打出来了，收工

            # 到这里还是空 → 交给统一自检给出人话解释
            if last is not None and last.returncode != 0:
                size = os.path.getsize(output_file) if os.path.exists(output_file) else 0
                if size < EMPTY_PAK_BYTES:
                    raise RuntimeError(
                        f"打包失败: {last.stderr or last.stdout or '未知原因'}")

            # ---- 产物自检：空包 + pak 格式版本（静默产出坏包是最坑的）----
            self._verify_output(output_file)

            return output_file

        finally:
            # 恢复原始目录
            os.chdir(original_dir)

            # 清理响应文件
            if os.path.exists(response_file):
                try:
                    boundary.safe_remove(response_file, purpose="清理响应文件")
                except Exception as e:
                    debug_log(f"响应文件清理失败（不影响产物）: {e}")

        """unreal_pak_path = self.config["unreal_pak_path"]
        output_dir = self.config["output_dir"]
        
        # 构建输出文件路径
        output_file = os.path.join(output_dir, f"{mod_name}.pak")
        
        debug_log(f"=== 开始打包 {mod_name} ===")
        debug_log(f"响应文件: {response_file}")
        debug_log(f"输出文件: {output_file}")
        debug_log(f"UnrealPak路径: {unreal_pak_path}")
        
        # 验证响应文件存在
        if not os.path.exists(response_file):
            raise FileNotFoundError(f"响应文件不存在: {response_file}")
        
        # 读取并显示响应文件内容
        with open(response_file, 'rb') as f:
            content = f.read().decode('ascii', errors='ignore')
            debug_log(f"响应文件内容: {content.strip()}")
        
        # 构建命令
        cmd = f'"{unreal_pak_path}" "{output_file}" -create="{response_file}" -compress'
        debug_log(f"执行命令: {cmd}")
        
        # 切换到输出目录执行
        original_dir = os.getcwd()

        debug_log(f"1. 当前工作目录: {original_dir}")
        debug_log(f"2. 要切换到的输出目录: {output_dir}")

        os.chdir(output_dir)

        debug_log(f"3. 切换后工作目录: {os.getcwd()}")

        try:
            result = subprocess.run(
                cmd,
                shell=True,
                capture_output=True,
                text=True,
                encoding='ascii',
                timeout=300
            )
            
            debug_log(f"返回码: {result.returncode}")
            
            # 输出UnrealPak的关键信息
            if result.stdout:
                lines = result.stdout.split('\n')
                for line in lines:
                    if 'Added' in line or 'Collected' in line or 'Error' in line or 'Failed' in line:
                        debug_log(f"[UnrealPak] {line}")
            
            if result.stderr:
                for line in result.stderr.split('\n')[:5]:
                    if line.strip():
                        debug_log(f"[ERROR] {line}")
            
            if result.returncode != 0:
                raise UnrealPakError(f"UnrealPak执行失败: {result.stderr}")
            
            return output_file
            
        finally:
            # 恢复原始目录
            os.chdir(original_dir)"""
    
    def _verify_output(self, output_file: str):
        """
        产物自检。两件事：

        1. 空包 —— UnrealPak 在 "Collected 0 files" 时仍会返回退出码 0，
           并产出一个 54 字节的空 pak。属于静默失败，必须拦住。
        2. pak 格式版本 —— 必须是 EXPECTED_PAK_VERSION(3)。
           误用引擎自带的 UE5 版 UnrealPak.exe 会打出 version 11，游戏加载不了。

        R09：任一自检失败都必须删掉半成品，否则坏包留在 output 里可能被误装。
        """
        def _reject(msg: str):
            # 失败即清理半成品，避免残留坏 pak 被安装面板/一键安装选中。
            # 复审 P2：删除走 boundary 网关保持策略一致；失败要留日志不静默吞。
            try:
                if os.path.isfile(output_file):
                    try:
                        import boundary
                        boundary.safe_remove(
                            output_file, purpose="清理自检失败的半成品 pak")
                    except Exception as e2:
                        # 半成品就在打包器自己的 output 里，网关拦截时兜底直删。
                        debug_log(f"safe_remove 被拒，回退直接删除半成品: {e2}")
                        os.remove(output_file)
                    debug_log(f"已清理自检失败的半成品: {output_file}")
            except Exception as e:
                debug_log(f"半成品清理失败（文件可能被占用，请手动删除）: "
                          f"{output_file} - {e}")
            raise UnrealPakError(msg)

        if not os.path.exists(output_file):
            raise UnrealPakError(f"未生成 pak 文件: {output_file}")

        size = os.path.getsize(output_file)
        if size < EMPTY_PAK_BYTES:
            _reject(
                f"产出的是空包（{size} 字节）—— UnrealPak 没有收集到任何文件。\n"
                f"常见原因：打包源路径不对，或响应文件路径含中文却按 ascii 写入。\n"
                f"文件: {output_file}"
            )

        ver = read_pak_version(output_file)
        if ver is None:
            _reject(f"无法解析 pak 格式版本，产物可能已损坏: {output_file}")

        if ver != EXPECTED_PAK_VERSION:
            _reject(
                f"pak 格式版本不对：本次产出 version {ver}，但游戏只能加载 "
                f"version {EXPECTED_PAK_VERSION}。\n"
                f"原因：用了引擎自带的 UnrealPak.exe（UE5 版会打出 version 11）。\n"
                f"请改用 UE4 版 UnrealPak.exe（2016 年那份，约 6 MB）。\n"
                f"文件: {output_file}"
            )

        debug_log(f"产物自检通过: version {ver}, {format_size(size)}")

    def _update_progress(self, callback: Optional[Callable], mod_name: str, 
                        status: PackerStatus, percentage: float, message: str = ""):
        """更新进度"""
        if callback:
            elapsed = time.time() - self.start_time if hasattr(self, 'start_time') else 0
            
            progress = PackingProgress(
                current_mod=mod_name,
                current_step=status,
                progress_percentage=min(100, max(0, percentage)),
                elapsed_time=elapsed
            )
            
            try:
                callback(progress, message)
            except Exception as e:
                debug_log(f"进度回调失败: {str(e)}")

# ============================================================================
# 高级模式打包器：按 Content 相对路径打包
# ============================================================================

def safe_filename(name: str) -> str:
    """
    把用户输入的名字清成一个能当文件名的安全串。

    Windows 文件名不许出现 \\ / : * ? " < > | ，末尾还不能有空格和点。
    这里只保证能在本机落盘，不做别的加工。
    """
    bad = '\\/:*?"<>|'
    cleaned = "".join(("_" if ch in bad else ch) for ch in (name or "").strip())
    cleaned = cleaned.rstrip(". ").strip()
    return cleaned or "MergedMods"


def has_path_separator(name: str) -> bool:
    """R14（时空拍板 B）：pak 名只拦路径分隔符 —— / 或 \\ 会改变落盘位置，
    属于必须拒绝的输入；其余字符交给调用方按需提示。"""
    return ("/" in (name or "")) or ("\\" in (name or ""))


class ContentPacker:
    r"""
    把一个"打包配置"里的若干项目（Content 下的目录或单个资产）打成一个 pak。

    与 ModPacker 的关键区别 —— **挂载路径保持原样**：

        pak 名        MyUI.pak
        输入          /Game/UI/UI_Attention_NoGore1.uasset
        pak 内路径    ../../../<工程名>/Content/UI/UI_Attention_NoGore1.uasset

    包名只决定输出文件名，**不**参与 pak 内的目录结构。因为资产之间的引用是按
    原包路径存的，一旦重挂到别的目录，引用就断了，加载会直接失败。

    临时结构：
        <temp>/_Adv_<包名>/<工程名>/Content/<rel>/...
    """

    # 只收这些扩展名。cooked 目录里偶尔混着编辑期残留、缓存之类的杂物，
    # 无脑 *.* 会把垃圾一起打进去。
    ASSET_EXTS = (".uasset", ".uexp", ".ubulk", ".ufont", ".uptnl")

    def __init__(self, config: Dict[str, Any]):
        self.config = config
        self.project_name = (
            (config.get("project_name") or DEFAULT_PROJECT_NAME).strip().strip("\\/")
            or DEFAULT_PROJECT_NAME)
        if not os.path.exists(config.get("unreal_pak_path", "")):
            raise PathError(f"UnrealPak.exe 不存在: {config.get('unreal_pak_path')}")
        # 借用 ModPacker 的 UnrealPak 调用 / 进度回调（那段逻辑是一样的）。
        # ModPacker 校验必填键时会要求 source_root，这里用不上，补个空的即可。
        inner_cfg = dict(config)
        inner_cfg.setdefault("source_root", "")
        self.inner = ModPacker(inner_cfg)
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    # ---------------- 文件铺设 ----------------

    def _copy_tree(self, src_dir: str, dst_dir: str) -> int:
        """按扩展名白名单复制一棵子树，返回复制的文件数"""
        n = 0
        for root, _dirs, files in os.walk(src_dir):
            rel = os.path.relpath(root, src_dir)
            target = dst_dir if rel == "." else os.path.join(dst_dir, rel)
            for f in files:
                if os.path.splitext(f)[1].lower() not in self.ASSET_EXTS:
                    continue
                boundary.safe_makedirs(target)
                boundary.safe_copy2(os.path.join(root, f), os.path.join(target, f))
                n += 1
        return n

    def stage(self, source_content_root: str, items: list, staging_root: str) -> tuple:
        r"""
        把 items 铺到 <staging_root>/<工程名>/Content/<rel>/ 下。

        参数:
            source_content_root: 已烘焙输出里的 Content 目录
            items:  [{"type": "dir"|"asset", "rel": "UI"}, ...]
            staging_root: 本次的临时根目录

        返回: (复制的文件数, 找不到的 rel 列表)
        """
        if os.path.exists(staging_root):
            try:
                boundary.safe_rmtree(staging_root, purpose="清理上轮铺设目录")
            except Exception:
                pass

        root = os.path.join(staging_root, self.project_name, "Content")
        boundary.safe_makedirs(root)

        total = 0
        missing = []

        for item in items:
            if self._cancelled:
                break
            # 兼容裸字符串（配置里 items 可能写成 "UI/xxx.uasset"）
            if not isinstance(item, dict):
                item = {"rel": str(item or ""),
                        "type": ("asset"
                                 if os.path.splitext(str(item or ""))[1].lower()
                                 in self.ASSET_EXTS else "dir")}
            rel = (item.get("rel") or "").strip().strip("/\\")
            itype = item.get("type") or "dir"
            if not rel:
                continue

            src_dir = os.path.join(source_content_root, rel)
            # ★ 类型标错也要能救：库里确实没有这个目录，就按单个资产再试一次。
            #   （配置里写成裸字符串时没有后缀可判，只能落到这里兜底。）
            if itype == "asset" or not os.path.isdir(src_dir):
                copied = self._copy_asset(source_content_root, rel, root)
                if copied == 0:
                    missing.append(rel)
                total += copied
            else:
                copied = self._copy_tree(src_dir, os.path.join(root, rel))
                if copied == 0:
                    missing.append(rel)
                total += copied
                debug_log(f"  目录入包: {rel}（{copied} 个文件）")

        return total, missing

    def _copy_asset(self, source_content_root: str, rel: str,
                    staging_content: str) -> int:
        """
        收单个资产，连同它的兄弟姐妹一起收 —— UE5 会把 *.uexp / *.ubulk
        拆成单独文件，只拿 .uasset 的话资源是残缺的。返回复制的文件数。
        """
        src_dir = os.path.join(source_content_root, os.path.dirname(rel))
        base = os.path.basename(rel)
        hits = []
        if os.path.isdir(src_dir):
            try:
                for entry in os.listdir(src_dir):
                    stem, ext = os.path.splitext(entry)
                    if stem == base and ext.lower() in self.ASSET_EXTS:
                        hits.append(entry)
            except Exception:
                pass
        if not hits:
            return 0

        dst_dir = os.path.join(staging_content, os.path.dirname(rel))
        boundary.safe_makedirs(dst_dir)
        for entry in hits:
            boundary.safe_copy2(os.path.join(src_dir, entry),
                                os.path.join(dst_dir, entry))
            debug_log(f"  资产入包: {rel}\\{entry}")
        return len(hits)

    # ---------------- 打包 ----------------

    def pack(self, source_content_root: str, items: list, output_name: str,
             progress_callback: Optional[Callable] = None) -> PackingResult:
        """
        铺文件 → 调 UnrealPak 打成单个 pak → 产物自检。
        """
        start = time.time()
        result = PackingResult(mod_name=output_name, status=PackerStatus.PREPARING)
        result.start_time = start

        staging = os.path.join(self.config["temp_dir"],
                               "_Adv_" + safe_filename(output_name))
        debug_log(f"高级打包: {len(items)} 个项目 -> {output_name}.pak")
        debug_log(f"临时目录: {staging}")

        try:
            self.inner._update_progress(
                progress_callback, output_name, PackerStatus.COPYING_FILES, 15,
                f"铺设 {len(items)} 个项目到临时目录...")

            total, missing = self.stage(source_content_root, items, staging)
            if missing:
                raise PackerError(
                    "这些项目在已烘焙产物里找不到（是不是没烤出来）：\n  "
                    + "\n  ".join(missing))
            if total == 0:
                raise PackerError("没有任何文件可打包")

            debug_log(f"共铺设 {total} 个文件")

            self.inner._update_progress(
                progress_callback, output_name, PackerStatus.GENERATING_LIST, 55,
                "生成响应文件...")
            self.inner._update_progress(
                progress_callback, output_name, PackerStatus.PACKING, 70,
                "调用UnrealPak打包...")

            output_file = self.inner._run_unreal_pak(output_name, None, staging)

            result.status = PackerStatus.COMPLETED
            result.output_file = output_file
            result.file_size = os.path.getsize(output_file) if os.path.exists(output_file) else 0
            result.processing_time = time.time() - start
            debug_log(f"高级打包完成: {output_file} ({format_size(result.file_size)})")

        except Exception as e:
            result.status = PackerStatus.FAILED
            result.error_message = str(e)
            result.processing_time = time.time() - start
            debug_log(f"高级打包失败: {str(e)}")

        return result


# ============================================================================
# 批量打包器
# ============================================================================

class BatchPacker:
    """批量打包器"""
    
    def __init__(self, config: Dict[str, Any]):
        """
        初始化批量打包器
        
        参数:
            config: 配置字典（同ModPacker）
        """
        self.config = config
        self.packer = ModPacker(config)
        self._cancelled = False
        self._start_time = time.time()

    def _update_progress(self, callback: Optional[Callable], mod_name: str,
                         status: PackerStatus, percentage: float, message: str = ""):
        """更新进度"""
        if callback:
            progress = PackingProgress(
                current_mod=mod_name,
                current_step=status,
                progress_percentage=min(100, max(0, percentage)),
                elapsed_time=time.time() - self._start_time
            )
            try:
                callback(progress, message)
            except Exception as e:
                debug_log(f"进度回调失败: {str(e)}")

    def pack_merged(self, mod_list: List[str], output_name: str,
                    progress_callback: Optional[Callable[[PackingProgress, str], None]] = None) -> PackingResult:
        """
        把多个 MOD 合并打包进同一个 pak

        临时结构：
            <temp_dir>/_Merged/<工程名>/Content/Mods/<MOD_A>/...
                                              <MOD_B>/...
        pak 内路径（与单个打包完全一致）：
            ../../../<工程名>/Content/Mods/<MOD_A>/...
            ../../../<工程名>/Content/Mods/<MOD_B>/...

        参数:
            mod_list: MOD名称列表
            output_name: 输出的 pak 文件名（不含扩展名）
            progress_callback: 进度回调

        返回:
            单个 PackingResult
        """
        start_time = time.time()
        result = PackingResult(mod_name=output_name, status=PackerStatus.PREPARING)
        result.start_time = start_time

        temp_base = os.path.join(self.config["temp_dir"], "_Merged")
        debug_log(f"合并打包: {len(mod_list)} 个MOD -> {output_name}.pak")
        debug_log(f"合并临时根目录: {temp_base}")

        try:
            # 清理上次的合并临时目录，防止残留 MOD 混进本次 pak
            if os.path.exists(temp_base):
                try:
                    boundary.safe_rmtree(temp_base, purpose="清理合并临时目录")
                except Exception:
                    pass
                debug_log("已清理旧的合并临时目录")

            # 检查所有源目录
            missing = [m for m in mod_list
                       if not os.path.exists(os.path.join(self.config["source_root"], m))]
            if missing:
                raise PathError(f"源路径不存在: {', '.join(missing)}")

            total = len(mod_list)
            copied_total = 0

            for i, mod_name in enumerate(mod_list):
                if self._cancelled:
                    result.status = PackerStatus.CANCELLED
                    result.processing_time = time.time() - start_time
                    return result

                src = os.path.join(self.config["source_root"], mod_name)
                self._update_progress(
                    progress_callback, mod_name, PackerStatus.COPYING_FILES,
                    (i / total) * 90, f"合并复制 {i+1}/{total}: {mod_name}"
                )
                copied_total += self.packer._copy_mod_files(src, temp_base, mod_name)
                debug_log(f"  已并入: {mod_name}")

            if copied_total == 0:
                raise PackerError("没有找到文件可复制")

            debug_log(f"合并包共复制 {copied_total} 个文件")

            # 生成响应文件并调用 UnrealPak（与单个打包同一套结构）
            self._update_progress(
                progress_callback, output_name, PackerStatus.GENERATING_LIST, 92,
                "生成响应文件..."
            )
            self._update_progress(
                progress_callback, output_name, PackerStatus.PACKING, 95,
                "调用UnrealPak打包合并包..."
            )

            output_file = self.packer._run_unreal_pak(output_name, None, temp_base)

            result.status = PackerStatus.COMPLETED
            result.output_file = output_file
            result.file_size = os.path.getsize(output_file) if os.path.exists(output_file) else 0
            result.processing_time = time.time() - start_time
            debug_log(f"合并包完成: {output_file} ({format_size(result.file_size)})")

        except Exception as e:
            result.status = PackerStatus.FAILED
            result.error_message = str(e)
            result.processing_time = time.time() - start_time
            debug_log(f"合并包失败: {str(e)}")

        return result

    def cancel(self):
        """取消批量打包"""
        self._cancelled = True
        self.packer.cancel()
    
    def pack_mods(self, mod_list: List[str], 
                 progress_callback: Optional[Callable[[PackingProgress, str], None]] = None,
                 mod_complete_callback: Optional[Callable[[PackingResult], None]] = None) -> List[PackingResult]:
        """
        批量打包多个MOD
        
        参数:
            mod_list: MOD名称列表
            progress_callback: 进度回调函数
            mod_complete_callback: 单个MOD完成回调函数
        
        返回:
            打包结果列表
        """
        results = []
        total_mods = len(mod_list)
        batch_start_time = time.time()
        self._start_time = batch_start_time

        # ---- 合并包模式：所有选中 MOD 打进同一个 pak ----
        if self.config.get("merge"):
            output_name = (self.config.get("output_name") or "MergedMods").strip()
            debug_log(f"开始合并打包，共 {total_mods} 个MOD -> {output_name}.pak")

            if progress_callback:
                progress_callback(
                    PackingProgress(
                        current_mod=output_name,
                        current_step=PackerStatus.PREPARING,
                        progress_percentage=0,
                        elapsed_time=0
                    ),
                    f"开始合并打包: {total_mods} 个MOD -> {output_name}.pak"
                )

            merged_result = self.pack_merged(mod_list, output_name, progress_callback)
            results.append(merged_result)

            if mod_complete_callback:
                mod_complete_callback(merged_result)

            debug_log(
                f"合并打包完成: {merged_result.status.value}, "
                f"耗时: {format_time(time.time() - batch_start_time)}"
            )
            return results

        debug_log(f"开始批量打包，共 {total_mods} 个MOD")
        
        for i, mod_name in enumerate(mod_list):
            if self._cancelled:
                debug_log("用户取消批量打包")
                break
            
            # 更新整体进度
            overall_progress = (i / total_mods) * 100
            
            if progress_callback:
                progress = PackingProgress(
                    current_mod=mod_name,
                    current_step=PackerStatus.PREPARING,
                    progress_percentage=overall_progress,
                    elapsed_time=time.time() - batch_start_time
                )
                progress_callback(progress, f"开始处理: {mod_name} ({i+1}/{total_mods})")
            
            # 打包单个MOD
            result = self.packer.pack_single_mod(mod_name, progress_callback)
            results.append(result)
            
            # 单个MOD完成回调
            if mod_complete_callback:
                mod_complete_callback(result)
            
            # 如果失败
            if result.status == PackerStatus.FAILED:
                error_msg = f"打包失败: {mod_name}"
                if result.error_message:
                    error_msg += f" ({result.error_message})"
                debug_log(error_msg)
        
        # 统计结果
        total_time = time.time() - batch_start_time
        success_count = sum(1 for r in results if r.status == PackerStatus.COMPLETED)
        fail_count = sum(1 for r in results if r.status == PackerStatus.FAILED)
        
        debug_log(f"批量打包完成: 成功 {success_count} 个, 失败 {fail_count} 个, 耗时: {format_time(total_time)}")
        
        return results

# ============================================================================
# 工具函数
# ============================================================================

def create_config(source_root: str = None, output_dir: str = None,
                  temp_dir: str = None, unreal_pak_path: str = None,
                  project_name: str = None, merge: bool = None,
                  output_name: str = None) -> Dict[str, Any]:
    """
    创建配置字典
    
    参数:
        source_root: MOD源路径（其下每个子文件夹即一个 MOD）
        output_dir: 输出目录
        temp_dir: 临时目录
        unreal_pak_path: UnrealPak.exe路径
        project_name: 目标游戏工程名（pak 内顶层目录）
        merge: 是否合并为一个 pak
        output_name: 合并包输出名（不含扩展名）
    """
    config = DEFAULT_CONFIG.copy()
    
    if source_root:
        config["source_root"] = source_root
    if output_dir:
        config["output_dir"] = output_dir
    if temp_dir:
        config["temp_dir"] = temp_dir
    if unreal_pak_path:
        config["unreal_pak_path"] = unreal_pak_path
    if project_name:
        config["project_name"] = project_name
    if merge is not None:
        config["merge"] = merge
    if output_name:
        config["output_name"] = output_name
    
    return config

def test_single_mod(config: Dict[str, Any] = None, mod_name: str = "Invincible3"):
    """测试单个MOD打包"""
    print("=== 测试单个MOD打包 ===")
    
    if config is None:
        config = DEFAULT_CONFIG
    
    packer = ModPacker(config)
    
    def progress_callback(progress: PackingProgress, message: str):
        if progress:
            print(f"[{progress.current_step.value}] {progress.progress_percentage:.1f}% - {message}")
        else:
            print(f"[INFO] {message}")
    
    try:
        result = packer.pack_single_mod(mod_name, progress_callback)
        
        print(f"\n=== 打包结果 ===")
        print(f"MOD: {result.mod_name}")
        print(f"状态: {result.status.value}")
        print(f"输出文件: {result.output_file}")
        if result.file_size > 0:
            print(f"文件大小: {format_size(result.file_size)}")
        print(f"处理时间: {format_time(result.processing_time)}")
        
        if result.status == PackerStatus.FAILED:
            print(f"错误信息: {result.error_message}")
        
    except Exception as e:
        print(f"测试失败: {str(e)}")
        traceback.print_exc()

def test_batch_pack(config: Dict[str, Any] = None, mod_list: List[str] = None):
    """测试批量打包"""
    print("=== 测试批量打包 ===")
    
    if config is None:
        config = DEFAULT_CONFIG
    
    if mod_list is None:
        mod_list = ["Invincible3", "Bride"]  # 测试MOD列表
    
    batch_packer = BatchPacker(config)
    
    def progress_callback(progress: PackingProgress, message: str):
        if progress:
            print(f"[{progress.current_mod}] {progress.current_step.value} {progress.progress_percentage:.1f}% - {message}")
        else:
            print(f"[INFO] {message}")
    
    def mod_complete_callback(result: PackingResult):
        status_icon = "✅" if result.status == PackerStatus.COMPLETED else "❌"
        print(f"{status_icon} {result.mod_name}: {result.status.value}")
    
    try:
        results = batch_packer.pack_mods(mod_list, progress_callback, mod_complete_callback)
        
        print(f"\n=== 批量打包结果 ===")
        for result in results:
            status_icon = "✅" if result.status == PackerStatus.COMPLETED else "❌"
            print(f"{status_icon} {result.mod_name}: {result.status.value} ({format_time(result.processing_time)})")
        
    except Exception as e:
        print(f"批量打包测试失败: {str(e)}")
        traceback.print_exc()

if __name__ == "__main__":
    # 测试单个MOD打包
    test_single_mod()
    
    # 或者测试批量打包
    # test_batch_pack()