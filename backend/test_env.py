from dotenv import load_dotenv
import os
from pathlib import Path

print("Current directory:", os.getcwd())
print()

# Check if .env exists
env_file = Path(".env")
print(f".env exists: {env_file.exists()}")

if env_file.exists():
    print(f".env location: {env_file.absolute()}")
    print()
    print(".env contents:")
    with open(env_file, 'r') as f:
        for line in f:
            if line.strip() and not line.startswith('#'):
                key = line.split('=')[0]
                print(f"  {key}=***")
    print()

# Try to load
print("Loading .env...")
result = load_dotenv(verbose=True)
print(f"load_dotenv() returned: {result}")
print()

# Check if loaded
api_key = os.getenv("OPENAI_API_KEY")
print(f"OPENAI_API_KEY loaded: {bool(api_key)}")
if api_key:
    print(f"Key starts with: {api_key[:10]}...")
    print(f"Key length: {len(api_key)}")
else:
    print("❌ API KEY NOT FOUND!")
    print()
    print("Try setting manually:")
    print('  set OPENAI_API_KEY=your-key')
    print('  OR')
    print('  $env:OPENAI_API_KEY="your-key"')