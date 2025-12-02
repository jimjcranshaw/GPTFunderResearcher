import os
import asyncio
from supabase import create_client, AsyncClient
from dotenv import load_dotenv

load_dotenv(dotenv_path="./docker_GPTResearcher/.env")

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

async def count_funders():
    print(f"SUPABASE_URL: {SUPABASE_URL}")
    supabase = AsyncClient(SUPABASE_URL, SUPABASE_KEY)
    unique_funders = set()
    offset = 0
    limit = 1000

    while True:
        response = await supabase.table("site_pages2").select("funder_name").range(offset, offset + limit - 1).execute()
        rows = response.data
        if not rows:
            break
        unique_funders.update(record["funder_name"] for record in rows if record["funder_name"])
        offset += limit
        print(f"Retrieved {len(rows)} rows, total unique funders so far: {len(unique_funders)}")

    print(f"Total distinct funders in site_pages2: {len(unique_funders)}")
    print(f"Total funders in site_pages2: {response.count}")

asyncio.run(count_funders())