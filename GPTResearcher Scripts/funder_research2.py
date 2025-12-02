#!/usr/bin/env python3
import os
import asyncio
import logging
import shutil
from pathlib import Path
from dotenv import load_dotenv
from supabase import create_client, AsyncClient
from gpt_researcher.agent import GPTResearcher # Attempt to import GPTResearcher from gpt_researcher.agent

# Check for required environment variables
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY")
if not TAVILY_API_KEY:
    raise EnvironmentError("TAVILY_API_KEY environment variable is required for hybrid research mode")

logging.basicConfig(filename="funder_research.log", level=logging.DEBUG, format="%(asctime)s %(levelname)s:%(message)s")
load_dotenv(dotenv_path="gpt-researcher/.env")

SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")

async def run_server():
    supabase = AsyncClient(SUPABASE_URL, SUPABASE_KEY)
    try:
        await main(supabase)
    except Exception as e:
        logging.error(f"Exception in run_server: {e}")
        print(f"Exception in run_server: {e}")
    finally:
        # AsyncClient does not support aclose(), so we leave it as pass
        pass

async def fetch_funder_names(supabase):
    """Fetches funders with unprocessed state using async client."""
    logging.info("Fetching funders with unprocessed state...")
    try:
        # Get records where report_processed is null
        response = await (
            supabase.table("site_pages")
            .select("funder_name, unprocessed")
            .neq("funder_name", "")
            .is_("report_processed", "null")
            .eq("unprocessed", "LIMITED SCRAPE")  # Only get records where unprocessed column equals "LIMITED SCRAPE"
            .execute()
        )
        
        logging.info(f"Raw Supabase response: {response.data}")
        
        if not response.data:
            logging.info(f"No funders found with 'unprocessed' state.")
            return []
        
        funders_data = response.data

        # Filter out records where funder_name is None, empty, or "none" (case-insensitive)
        valid_funders_data = [
            record
            for record in funders_data
            if isinstance(record, dict)
            and record.get("funder_name")
            and record.get("funder_name").strip()
            and record.get("funder_name").strip().lower() != "none"
        ]

        # Use a set to get unique funder names
        funders = list({record["funder_name"] for record in valid_funders_data})
        logging.info(f"Found funders with unprocessed state: {funders}")
        return funders

    except Exception as e:
        logging.error(f"Exception fetching funders: {e}")
        print(f"Exception fetching funders: {e}")
        return []
    
async def fetch_funder_pages(supabase, funder_name: str) -> list:
    """
    Fetch all scraped pages for the given funder from the Supabase database.
    Assumes a 'site_pages' table with columns 'funder_name' and 'content'.
    """
    logging.info(f"Fetching pages for funder: {funder_name}")
    query = supabase.table("site_pages").select("content", "url").eq("funder_name", funder_name).eq("unprocessed", "LIMITED SCRAPE")
    logging.info(f"Supabase query: {query}")
    response = await query.execute()
    records = response.data if response.data else []
    logging.info(f"Number of records returned: {len(records)}")
    pages_data = []
    for record in records:
        url = record.get('url', '')
        content = record.get('content', '')
        
        # Skip empty or very short content
        if not content or len(content) < 100:
            logging.warning(f"Skipping URL {url} due to insufficient content length: {len(content) if content else 0} characters")
            continue
            
        logging.info(f"Processing URL: {url}")
        logging.info(f"Content length: {len(content)} characters")
        pages_data.append({
            "content": content,
            "url": url
        })
    
    return pages_data

async def process_funder(supabase, funder_name: str):
    """
    Process a single funder: fetch scraped pages, build a custom prompt,
    invoke GPT Researcher to extract details, and store the final report.
    """
    logging.info(f"Processing funder: {funder_name}")
    pages_data = await fetch_funder_pages(supabase, funder_name)
    documents = [page_item["content"] for page_item in pages_data]
    source_urls = [page_item["url"] for page_item in pages_data]
    if not documents:
        logging.warning(f"No documents found for funder: {funder_name}")
        return

    subtopics = [
        "Deadlines",
        "Application form questions",
        "URL location of the application form",
        "URL location of the guidance documents",
        "Text on mission and objectives",
        "Specific funding programmes",
        "Estimated time to complete the application",
        "Eligibility requirements",
        "Turnaround time",
        "Application requirements",
        "Active UK grant maker",
    ]

    prompt = f"""
For the funder '{funder_name}', please extract and report the following information:

1. Deadlines – include new, recurrent, and old deadlines.
2. Application form questions.
3. URL location of the application form.
4. URL location of the guidance documents.
5. Text on mission and objectives.
6. Specific funding programmes.
7. Estimated time to complete the application.
8. Eligibility requirements.
9. Turnaround time.
10. Application requirements (e.g. whether it's a letter of inquiry, an email, or an application form).
11. Is this entity actually an active UK grantsmaking trust or foundation that has provided multiple grants to multiple organisations in the last year? If it simply supports one entity like a school or church, then the answer is no. Provide evidence and links.
"""
        
    print(f"Processing {len(documents)} documents for {funder_name}")
    print("URLs being processed:")
    for url in source_urls:
        print(f"- {url}")


    if len(documents) < 20:
        logging.warning(f"Not enough valid pages found for {funder_name}. Found {len(pages_data)} pages with sufficient content. Need at least 20.")
        # Use hybrid report for funders with fewer than 20 pages
        try:
            # Create my-docs directory if it doesn't exist
            my_docs_dir = Path("my-docs")
            my_docs_dir.mkdir(exist_ok=True)
            
            # Clean any existing files in my-docs
            for file in my_docs_dir.glob("*"):
                file.unlink()
            
            # Save documents to files in my-docs
            for i, (doc, url) in enumerate(zip(documents, source_urls)):
                doc_path = my_docs_dir / f"doc_{i}.txt"
                with open(doc_path, "w", encoding="utf-8") as f:
                    f.write(f"Source URL: {url}\n\n")
                    f.write(doc)
            
            logging.info(f"Saved {len(documents)} documents to my-docs directory")
            
            from datetime import datetime, timezone
            now_utc = datetime.now(timezone.utc)
            timestamp_str = now_utc.isoformat()
            
            # Initialize GPTResearcher in hybrid mode
            researcher = GPTResearcher(
                query=prompt,
                report_type="subtopic_report",
                report_source="hybrid",
                subtopics=subtopics
            )
            
            logging.info("GPTResearcher initialized with hybrid configuration")
            research_result = await researcher.conduct_research()
            report = await researcher.write_report()
            
            # Clean up my-docs directory
            shutil.rmtree(my_docs_dir)
            logging.info("Cleaned up my-docs directory")
            
            response = (
                await supabase.table("site_pages")
                .update({"report_processed": timestamp_str, "unprocessed": "Hybrid Report Generated"})
                .eq("funder_name", funder_name)
                .execute()
            )
            logging.info(f"Marked {funder_name} as Hybrid Report Generated")
            
        except Exception as e:
            logging.error(f"Error in hybrid research mode: {e}")
            # Ensure my-docs is cleaned up even if there's an error
            if Path("my-docs").exists():
                shutil.rmtree("my-docs")
            logging.info("Cleaned up my-docs directory after error")
        return

    # Log document details before research
    logging.info(f"Document details for {funder_name}:")
    for i, (doc, url) in enumerate(zip(documents, source_urls)):
        logging.info(f"Document {i+1}:")
        logging.info(f"URL: {url}")
        logging.info(f"Content preview: {doc[:200]}...")  # First 200 chars
        print(f"Processing document {i+1} from URL: {url}")

    # Use local-only report for funders with 20+ pages
    try:
        from datetime import datetime, timezone
        now_utc = datetime.now(timezone.utc)
        timestamp_str = now_utc.isoformat()
        researcher = GPTResearcher(
            query=prompt,
            report_type="subtopic_report",
            report_source="local_documents",
            documents=documents,
            source_urls=source_urls,
            subtopics=subtopics,
        )
        logging.info("GPTResearcher initialized with local configuration:")
        logging.info(f"Number of documents: {len(documents)}")
        logging.info(f"Number of URLs: {len(source_urls)}")
        research_result = await researcher.conduct_research()
        report = await researcher.write_report()
        response = (
            await supabase.table("site_pages")
            .update({"report_processed": timestamp_str, "unprocessed": "Local Report Generated"})
            .eq("funder_name", funder_name)
            .execute()
        )
        logging.info(f"Marked {funder_name} as Local Report Generated")
    except Exception as e:
        logging.error(f"Error marking {funder_name} as Local Report Generated: {e}")
    return 


async def main(supabase):
    logging.info("Starting funder_research2.py in async mode")
    print("Starting funder_research2.py in async mode")

    funders = await fetch_funder_names(supabase)
    if not funders:
        logging.info("No funders with unprocessed state found. Exiting.")
        print("No funders with unprocessed state found. Exiting.")
        return

    for funder_name in funders:
        await process_funder(supabase, funder_name)


if __name__ == "__main__":
    asyncio.run(run_server())
