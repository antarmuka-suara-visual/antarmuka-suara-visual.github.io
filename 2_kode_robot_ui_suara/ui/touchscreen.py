"""Entry point kompatibel; menggunakan UI v9, bukan UI lama."""
import runpy
from pathlib import Path
runpy.run_path(str(Path(__file__).resolve().parent.parent/'Robot_Pemandu_v9.py'),run_name='__main__')
