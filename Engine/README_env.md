# Engine / 运行环境

本目录放 PakTool2 的 **Python 运行环境**（虚拟环境 `.venv`）。

本交付 zip **不含** venv —— 第三方库体积大、且含机器相关路径，请按下方自行创建。

## 方式一：自建 venv（推荐，干净隔离）

在 `PakTool2` 目录下执行：

```bat
Engine\.venv\Scripts\python.exe -m venv Engine\.venv
Engine\.venv\Scripts\pip install PyQt6
```

> 若还没有 `python.exe` 可用，先装一个 Python 3.11+（从 python.org 或 Microsoft Store），
> 用它的解释器来跑上面第一条 `python -m venv` 即可。

## 方式二：用系统 Python

确保系统 `PATH` 里有 Python 3.11+ 且已 `pip install PyQt6`，
启动器会跳过 venv 直接用当前解释器。

## 验证

```bat
Engine\.venv\Scripts\python.exe -c "import PyQt6, sys; print(sys.version)"
```

能正常打印 Python 版本且不报 `ModuleNotFoundError: PyQt6` 即说明环境就绪。

## 然后

双击根目录的 `run.bat` 即可启动。启动器会优先用 `Engine\.venv` 里的解释器。
