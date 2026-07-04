import os

print("Enter your OpenAI API key (starts with sk-proj- or sk-):")
api_key = input().strip()

if not api_key:
    print("❌ No API key provided!")
    exit(1)

if not api_key.startswith("sk-"):
    print("⚠️  Warning: API key should start with 'sk-'")
    print("Continue anyway? (y/n)")
    if input().lower() != 'y':
        exit(1)

content = f"""OPENAI_API_KEY={api_key}
DATABASE_URL=sqlite:///./qa_app.db
UPLOAD_DIR=./uploads
"""

# Delete old .env
if os.path.exists('.env'):
    os.remove('.env')
    print("✓ Deleted old .env")

# Create new .env with UTF-8, no BOM
with open('.env', 'w', encoding='utf-8', newline='\n') as f:
    f.write(content.strip() + '\n')

print("✓ Created new .env file")

# Verify
print("\nVerifying...")
with open('.env', 'rb') as f:
    first_bytes = f.read(3)
    if first_bytes == b'\xef\xbb\xbf':
        print("❌ Still has BOM!")
    else:
        print("✓ No BOM detected")

# Test loading
from dotenv import load_dotenv
load_dotenv()

loaded_key = os.getenv("OPENAI_API_KEY")
if loaded_key:
    print(f"✓ API key loaded successfully!")
    print(f"  Starts with: {loaded_key[:10]}...")
    print(f"  Length: {len(loaded_key)} chars")
else:
    print("❌ Failed to load API key")

print("\n✅ Done! Now run: uvicorn main:app --reload")