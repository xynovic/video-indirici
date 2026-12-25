"""Start with Windows: one entry in the user's own Run key, no administrator needed."""

import sys
import winreg

KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
NAME = "VideoIndirici"


def command() -> str:
    return f'"{sys.executable}" --tray'


def is_on(name: str = NAME) -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY) as k:
            return winreg.QueryValueEx(k, name)[0] == command()
    except OSError:
        return False


def set_on(on: bool, name: str = NAME) -> None:
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, command())
        else:
            try:
                winreg.DeleteValue(k, name)
            except FileNotFoundError:
                pass
