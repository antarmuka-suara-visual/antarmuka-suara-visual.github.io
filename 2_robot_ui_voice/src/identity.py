"""Identitas robot: satu tempat untuk nama (ucapan, layar, prompt LLM). Ganti lewat ROBOT_NAME di config.jetson.env."""
import os

NAMA = (os.environ.get('ROBOT_NAME') or 'Tela').strip() or 'Tela'
