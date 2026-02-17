import os
import urllib.request
from pathlib import Path

# Build paths
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / 'static'
CSS_DIR = STATIC_DIR / 'css'

# Create directories if they don't exist
if not CSS_DIR.exists():
    print(f"Creating directory: {CSS_DIR}")
    os.makedirs(CSS_DIR)

# URL provided by you (Tailwind v2.2.16)
CSS_URL = "https://cdn.jsdelivr.net/npm/tailwindcss@2.2.16/dist/tailwind.min.css"
DESTINATION = CSS_DIR / 'style.css'

print(f"Downloading Tailwind CSS from: {CSS_URL}")
print("Please wait...")

try:
    urllib.request.urlretrieve(CSS_URL, DESTINATION)
    print("--------------------------------------------------")
    print("SUCCESS! File saved to: static/css/style.css")
    print("--------------------------------------------------")
except Exception as e:
    print(f"ERROR: Could not download file. {e}")
    print("Check your internet connection for this one-time download.")