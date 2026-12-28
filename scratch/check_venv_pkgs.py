import sys

pkgs = ['numpy', 'pandas', 'matplotlib', 'seaborn', 'jupyter', 'nbformat', 'nbclient', 'ipykernel']
print(f"Python Executable: {sys.executable}")
print(f"Python Version: {sys.version}")

for p in pkgs:
    try:
        mod = __import__(p)
        print(f"{p}: {getattr(mod, '__version__', 'installed')}")
    except ImportError:
        print(f"{p}: NOT INSTALLED")

