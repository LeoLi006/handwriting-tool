"""Windowed macOS bundle entry; all mutable state stays outside the app."""
import os
from pathlib import Path
import sys


def main():
    state = Path(os.environ.get('MOJIAN_ISOLATED_STATE',
                 Path.home()/'Library'/'Application Support'/'Mojian'))
    state.mkdir(parents=True, exist_ok=True)
    os.environ.update(MOJIAN_STATE_DIR=str(state), MOJIAN_PORTABLE='1',
                      MPLCONFIGDIR=str(state/'matplotlib'), PYTHONNOUSERSITE='1')
    try:
        if '--self-test' in sys.argv:
            from mac_verification import verify
            verify(Path(__file__).resolve().parent, Path(sys.argv[-1]))
        else:
            import gui
            gui.main()
    except Exception as exc:
        import traceback
        log = state/'startup.log'
        log.write_text(traceback.format_exc(), encoding='utf-8')
        if '--self-test' in sys.argv:
            raise
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk(); root.withdraw()
        messagebox.showerror('墨笺启动失败', f'{exc}\n请完整重新解压应用。日志：{log}')
        root.destroy()
        sys.exit(1)


if __name__ == '__main__':
    main()
