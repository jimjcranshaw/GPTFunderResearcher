#!/usr/bin/env python3
import os
import asyncio
import logging
import shutil
import json # Added
import markdown # Added
import redis # Added
import argparse # Added
import sqlite3 # Added for SQLite integration
from pathlib import Path
from dotenv import load_dotenv
from gpt_researcher.agent import GPTResearcher
import google.generativeai as genai # Added
from pydantic import BaseModel, Field # Added
from typing import Optional, List # Added
from bs4 import BeautifulSoup # Added
from datetime import datetime, timezone # Added for timestamp consistency

# Check for required environment variables
TAVILY_API_KEY = os.environ.get("TAVILY_API_KEY")
if not TAVILY_API_KEY:
    raise EnvironmentError("TAVILY_API_KEY environment variable is required for hybrid research mode")

# Added GOOGLE_API_KEY check (optional for current parser, but good practice if using Gemini later)
GOOGLE_API_KEY = os.environ.get("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    logging.warning("GOOGLE_API_KEY environment variable not found. Gemini features may not work.")
    # raise EnvironmentError("GOOGLE_API_KEY environment variable is required") # Uncomment if Gemini is strictly needed

# Configure logging
logging.basicConfig(filename="funder_research_integrated.log", level=logging.INFO, format="%(asctime)s %(levelname)s:%(message)s") # Changed log filename and level

# Redis Configuration
REDIS_HOST = os.environ.get("REDIS_HOST", "localhost")
REDIS_PORT = int(os.environ.get("REDIS_PORT", 6379))
REDIS_QUEUE_NAME = "funder_queue"
logging.info(f"Connecting to Redis at {REDIS_HOST}:{REDIS_PORT}")

# SQLite Configuration
SQLITE_DB_PATH = Path(os.environ.get("SQLITE_DB_PATH", "rag_data.sqlite"))

# Load environment variables - Try multiple common locations
script_dir = Path(__file__).parent
dotenv_path_script = script_dir / '.env' # .env in the same directory as the script
dotenv_path_cwd = Path('.env') # .env in the current working directory
dotenv_path_subdir = Path('docker_GPTResearcher/.env') # .env in a subdirectory relative to CWD

if dotenv_path_script.exists():
    dotenv_path = dotenv_path_script
    logging.info(f"Loading .env file from script directory: {dotenv_path}")
elif dotenv_path_cwd.exists():
    dotenv_path = dotenv_path_cwd
    logging.info(f"Loading .env file from current working directory: {dotenv_path}")
elif dotenv_path_subdir.exists():
     dotenv_path = dotenv_path_subdir
     logging.info(f"Loading .env file from subdirectory: {dotenv_path}")
else:
    logging.warning("Could not find .env file at expected locations. Environment variables might not be loaded.")
    dotenv_path = None # Set to None if not found

if dotenv_path:
    load_dotenv(dotenv_path=dotenv_path)
    logging.info(f"Successfully loaded environment variables from {dotenv_path}")
    # Reload SQLITE_DB_PATH after loading .env in case it was set there
    SQLITE_DB_PATH = Path(os.environ.get("SQLITE_DB_PATH", "rag_data.sqlite"))
else:
     # Check if essential vars are already set in the environment (e.g., by Docker)
     if not os.environ.get("TAVILY_API_KEY"):
         raise EnvironmentError("Could not find .env file and essential environment variable (TAVILY_API_KEY) is not set.")
     else:
         logging.info("Essential environment variables seem to be set directly. Proceeding without .env file.")

# Configure the Gemini API (optional for current parser)
if GOOGLE_API_KEY:
    try:
        genai.configure(api_key=GOOGLE_API_KEY)
        # model = genai.GenerativeModel('gemini-1.5-flash') # Example model init
        logging.info("Google Generative AI configured.")
    except Exception as e:
        logging.error(f"Failed to configure Google Generative AI: {e}")

# SQLite Database Utility Functions
def get_db_connection():
    """Creates and returns a connection to the SQLite database."""
    try:
        conn = sqlite3.connect(str(SQLITE_DB_PATH))
        conn.row_factory = sqlite3.Row  # Allows accessing columns by name
        return conn
    except Exception as e:
        logging.error(f"Failed to connect to SQLite database at {SQLITE_DB_PATH}: {e}")
        raise

def setup_output_table(conn: sqlite3.Connection):
    """Ensures the funder_reports table exists."""
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS funder_reports (
            foundation TEXT PRIMARY KEY NOT NULL,
            deadlines TEXT,
            application_form_questions TEXT,
            application_form_url TEXT,
            guidance_documents_url TEXT,
            mission_and_objectives TEXT,
            funding_programmes TEXT,
            estimated_time_to_complete_application TEXT,
            eligibility_requirements TEXT,
            turnaround_time TEXT,
            application_requirements TEXT,
            is_legitimate_funder TEXT,
            report_generated_at TEXT NOT NULL
        );
    """)
    conn.commit()

# Define the Pydantic model for the JSON schema (Copied from parse_gptreport.py)
class FunderReport(BaseModel):
    deadlines: Optional[str] = Field(default=None, description="New, recurrent, and old deadlines")
    application_form_questions: Optional[str] = Field(default=None, description="Key questions in the application form")
    application_form_url: Optional[str] = Field(default=None, description="URL location of the application form")
    guidance_documents_url: Optional[str] = Field(default=None, description="URL location of the guidance documents")
    mission_and_objectives: Optional[str] = Field(default=None, description="Text on mission and objectives")
    funding_programmes: Optional[str] = Field(default=None, description="Specific funding programmes")
    estimated_time_to_complete_application: Optional[str] = Field(default=None, description="Estimated time to complete the application")
    eligibility_requirements: Optional[str] = Field(default=None, description="Eligibility requirements")
    turnaround_time: Optional[str] = Field(default=None, description="Timeframe for application review")
    application_requirements: Optional[str] = Field(default=None, description="Format and submission process")
    is_legitimate_funder: Optional[str] = Field(default=None, description="Assessment of whether the entity is a legitimate UK grant-making trust or foundation")

# Parsing function (Copied and adapted from parse_gptreport.py)
async def parse_markdown_report(markdown_report: str, funder_name: str) -> Optional[FunderReport]:
    """Parses the markdown report using BeautifulSoup to extract structured JSON."""
    logging.info(f"Starting markdown parsing for {funder_name}")
    if not markdown_report:
        logging.warning(f"Markdown report is empty for {funder_name}. Skipping parsing.")
        return None
    try:
        # Convert markdown to HTML
        html_report = markdown.markdown(markdown_report)
        soup = BeautifulSoup(html_report, 'lxml') # Use lxml parser

        logging.debug("Extracting data based on headings")
        current_main_heading = None
        current_sub_heading = None
        current_content = []
        data = {}

        # Map common heading variations to standardized keys
        heading_map = {
            'deadlines': ['deadlines', 'new and recurrent deadlines', 'new, recurrent, and old deadlines', 'new deadlines', 'recurrent deadlines', 'old deadlines', 'application deadlines', 'deadline information', 'when to apply'],
            'application_form_questions': ['application form questions', 'application process', 'key questions', 'form questions', 'application questions', 'questions included', 'what to include', 'application details'],
            'application_form_url': ['url location of the application form', 'application form url', 'url of application form', 'where to apply', 'application form location', 'form location', 'how to access the form', 'application link', 'application form link', 'access application', 'get application form'],
            'guidance_documents_url': ['url location of guidance documents', 'guidance documents url', 'url of guidance documents', 'guidance location', 'guidance documents', 'where to find guidance', 'guidance information', 'guidance notes', 'application guidance', 'guidelines for applicants', 'funding guidelines'],
            'mission_and_objectives': ['mission and objectives', 'text on mission and objectives', 'mission', 'objectives', 'about us', 'purpose', 'aims', 'what we do', 'our mission', 'our objectives', 'about the charity', 'about the foundation'],
            'funding_programmes': ['funding programmes', 'specific funding programmes', 'programmes', 'funding', 'what we fund', 'grants available', 'types of grants', 'grant programmes', 'funding streams', 'funding opportunities', 'available funding', 'our grants'],
            'estimated_time_to_complete_application': ['estimated time to complete the application', 'estimated time', 'application time', 'how long to apply', 'time to complete', 'completion time', 'time required', 'application duration', 'application completion time', 'time to apply'],
            'eligibility_requirements': ['eligibility requirements', 'eligibility', 'who can apply', 'criteria', 'requirements', 'who is eligible', 'qualifying criteria', 'eligibility criteria', 'who we fund', 'eligible organisations', 'who can apply', 'eligibility criteria'],
            'turnaround_time': ['turnaround time', 'processing time', 'decision time', 'when to expect a response', 'response time', 'application timeline', 'decision timeline', 'review period', 'assessment time', 'decision process', 'timeline', 'decision timeline', 'application outcome timeline'],
            'application_requirements': ['application requirements', 'how to apply', 'application process', 'what you need to apply', 'required documents', 'submission requirements', 'what to submit', 'application guidelines', 'submission process', 'required information', 'how to submit', 'what to include in your application'],
            'is_legitimate_funder': ['active uk grantsmaking trust or foundation', 'active uk grantsmaking trust', 'active grantsmaking trust or foundation', 'active grantsmaking trust', 'grantsmaking activity', 'evidence of activity', 'active status', 'uk grantsmaking status', 'grants to multiple organizations', 'grant making status', 'funder status', 'is this entity actually an active uk grantsmaking trust'] # Added variation
        }

        # Helper function to find the standard key for a heading
        def get_standard_key(heading_text):
            heading_lower = heading_text.lower().strip()
            for std_key, variations in heading_map.items():
                # Check for exact match first, then partial containment
                if heading_lower in variations:
                    return std_key
                if any(var in heading_lower for var in variations if len(var) > 5): # Avoid short common words matching
                     return std_key
            return None

        for element in soup.find_all(['h2', 'h3', 'p', 'ul', 'ol', 'li']):
            text = element.get_text(separator='\n', strip=True) # Use get_text for better formatting

            if not text: # Skip empty elements
                continue

            is_heading = element.name in ['h2', 'h3']

            # If we encounter a new heading, process the content collected for the previous heading
            if is_heading:
                heading_to_process = current_sub_heading or current_main_heading
                if heading_to_process and current_content:
                    content_text = '\n'.join(current_content).strip()
                    std_key = get_standard_key(heading_to_process)
                    if std_key:
                        logging.debug(f"Mapping heading '{heading_to_process}' to key '{std_key}'")
                        if std_key in data and data[std_key]:
                             data[std_key] = data[std_key] + "\n\n" + content_text # Append with separator
                        else:
                             data[std_key] = content_text
                    else:
                        logging.debug(f"No standard key found for heading: {heading_to_process}")
                    current_content = [] # Reset content

                # Update current heading
                if element.name == 'h2':
                    current_main_heading = text
                    current_sub_heading = None # Reset sub-heading when a new H2 is found
                elif element.name == 'h3':
                    current_sub_heading = text

            # If it's not a heading, add its text to the current content buffer
            elif current_main_heading or current_sub_heading: # Only collect content if under a heading
                 # Add bullet point for list items for clarity
                 prefix = "• " if element.name == 'li' else ""
                 current_content.append(prefix + text)


        # Process the final section after the loop
        heading_to_process = current_sub_heading or current_main_heading
        if heading_to_process and current_content:
            content_text = '\n'.join(current_content).strip()
            std_key = get_standard_key(heading_to_process)
            if std_key:
                logging.debug(f"Mapping final heading '{heading_to_process}' to key '{std_key}'")
                if std_key in data and data[std_key]:
                    data[std_key] = data[std_key] + "\n\n" + content_text
                else:
                    data[std_key] = content_text
            else:
                 logging.debug(f"No standard key found for final heading: {heading_to_process}")

        # Validate and create the Pydantic model
        # Filter out None values before creating the model instance
        filtered_data = {k: v for k, v in data.items() if v is not None and v.strip() != ""}

        if not filtered_data:
             logging.warning(f"No data extracted from report for {funder_name} after parsing.")
             return None

        logging.info(f"Successfully parsed markdown for {funder_name}. Extracted keys: {list(filtered_data.keys())}")
        logging.debug(f"Extracted data for {funder_name}: {json.dumps(filtered_data, indent=2)}")

        try:
            report_model = FunderReport(**filtered_data)
            return report_model
        except Exception as pydantic_error:
            logging.error(f"Pydantic validation failed for {funder_name}: {pydantic_error}")
            logging.error(f"Data attempted: {filtered_data}")
            return None # Return None if validation fails

    except Exception as e:
        logging.error(f"BeautifulSoup parsing failed for {funder_name}: {e}", exc_info=True)
        return None

# Upsert function for SQLite
def upsert_funder_report(funder_data: FunderReport, funder_name: str):
    """Upserts the funder report data into the SQLite 'funder_reports' table."""
    target_table = "funder_reports"
    logging.info(f"Attempting to upsert report data for {funder_name} into {target_table}...")
    
    try:
        with get_db_connection() as conn:
            setup_output_table(conn)  # Ensure table exists
            cursor = conn.cursor()
            
            # Convert the Pydantic model to a dictionary, excluding None values
            funder_data_dict = funder_data.dict(exclude_none=True)
            
            if not funder_data_dict:
                 logging.warning(f"Parsed data dictionary is empty for {funder_name}. Skipping upsert.")
                 return False
            
            # Add required fields and timestamp
            funder_data_dict["foundation"] = funder_name
            funder_data_dict["report_generated_at"] = datetime.now(timezone.utc).isoformat()
            
            # Prepare for INSERT OR REPLACE
            columns = ', '.join(funder_data_dict.keys())
            placeholders = ', '.join('?' * len(funder_data_dict))
            values = tuple(funder_data_dict.values())
            
            # Use INSERT OR REPLACE INTO for upsert functionality in SQLite
            sql = f"INSERT OR REPLACE INTO {target_table} ({columns}) VALUES ({placeholders})"
            
            cursor.execute(sql, values)
            conn.commit()
            
            logging.info(f"Successfully upserted data for {funder_name} into {target_table}.")
            return True

    except Exception as e:
        logging.error(f"Exception during upsert report for {funder_name} into {target_table}: {e}", exc_info=True)
        return False


def fetch_and_queue_funder_names(redis_client: redis.Redis):
    """Fetches distinct foundation names from rag_chunks and pushes them onto the Redis queue."""
    logging.info("Connecting to SQLite to fetch distinct foundation names...")
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            # Select unique foundation names that have RAG chunks
            cursor.execute("SELECT DISTINCT foundation FROM rag_chunks WHERE foundation IS NOT NULL AND foundation != '';")
            rows = cursor.fetchall()
            
            all_funders = [row['foundation'] for row in rows]
            logging.info(f"Successfully fetched {len(all_funders)} unique foundations from rag_chunks.")
            
            # Push to Redis queue
            pushed_count = 0
            for funder in all_funders:
                redis_client.lpush(REDIS_QUEUE_NAME, funder)
                pushed_count += 1
            logging.info(f"Successfully pushed {pushed_count} funders to Redis queue: {REDIS_QUEUE_NAME}")
            return pushed_count

    except Exception as e:
        logging.error(f"Exception fetching funder names from SQLite: {e}", exc_info=True)
        print(f"Exception fetching funder names: {e}")
        return 0

def fetch_funder_chunks(funder_name: str) -> str:
    """
    Fetch all RAG chunk text for the given foundation from the SQLite database
     and concatenate them into a single context string.
    """
    logging.info(f"Fetching RAG chunks for foundation: {funder_name}")
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            # Fetch all chunk_text for the foundation, ordered by chunk_id to maintain document flow
            cursor.execute(
                "SELECT chunk_text, source_url FROM rag_chunks WHERE foundation = ? ORDER BY document_url, chunk_id;",
                (funder_name,)
            )
            rows = cursor.fetchall()
            
            if not rows:
                logging.warning(f"No RAG chunks found for foundation: {funder_name}.")
                return ""
            
            # Concatenate all chunk text with a separator
            context_text = "\n\n---\n\n".join([row['chunk_text'] for row in rows])
            
            logging.info(f"Found {len(rows)} chunks for {funder_name}. Total context length: {len(context_text)} chars.")
            return context_text

    except Exception as e:
        logging.error(f"Exception fetching chunks for {funder_name} from SQLite: {e}", exc_info=True)
        return ""


async def process_funder(funder_name: str):
    """
    Process a single funder: fetch chunks, generate report, parse report, upsert structured data.
    """
    logging.info(f"Processing funder: {funder_name}")
    report_generated = False
    report_parsed = False
    report_upserted = False

    try:
        # Fetch RAG chunks as a single concatenated context string
        context_text = fetch_funder_chunks(funder_name)
        if not context_text:
            logging.warning(f"No RAG chunks found for funder: {funder_name}. Skipping processing.")
            return  # Exit processing for this funder

        # For GPTResearcher, we need to split the context into documents
        # Split by the separator we used when concatenating
        documents = [chunk.strip() for chunk in context_text.split("\n\n---\n\n") if chunk.strip()]
        num_valid_pages = len(documents)
        
        # For source URLs, we'll use empty strings since we don't have individual URLs per chunk
        # The GPTResearcher can work without source_urls
        source_urls = [""] * num_valid_pages

        # Define subtopics for the researcher
        subtopics = [
            "Deadlines", "Application form questions", "URL location of the application form",
            "URL location of the guidance documents", "Text on mission and objectives",
            "Specific funding programmes", "Estimated time to complete the application",
            "Eligibility requirements", "Turnaround time", "Application requirements",
            "Active UK grant maker"
        ]

        # Define the prompt for the researcher
        prompt = f"""
        For the funder '{funder_name}', please extract and report the following information based *only* on the provided documents:

        1. Deadlines – include new, recurrent, and old deadlines mentioned.
        2. Application form questions - list key questions if mentioned.
        3. URL location of the application form - provide the exact URL if found.
        4. URL location of the guidance documents - provide the exact URL if found.
        5. Text on mission and objectives - quote relevant sentences or summarize.
        6. Specific funding programmes - list names or descriptions of programmes.
        7. Estimated time to complete the application - state if mentioned.
        8. Eligibility requirements - summarize key criteria.
        9. Turnaround time - state the decision timeframe if mentioned.
        10. Application requirements - describe the required format (e.g., form, LOI, email) if mentioned.
        11. Is this entity actually an active UK grantsmaking trust or foundation that has provided multiple grants to multiple organisations in the last year? If it simply supports one entity like a school or church, then the answer is no. Provide evidence and links *from the documents*. State if the documents don't provide enough information to determine this.
        """

        logging.info(f"Processing {num_valid_pages} documents for {funder_name}")
        # logging.debug(f"Source URLs for {funder_name}: {source_urls}") # Can be verbose

        report_source_mode = ""
        report_content = "" # Initialize report content

        # Determine research mode and run researcher
        if num_valid_pages < 20:
            report_source_mode = "hybrid"
            logging.info(f"Using HYBRID research mode for {funder_name} ({num_valid_pages} pages).")
            my_docs_dir = Path("my-docs")
            try:
                my_docs_dir.mkdir(exist_ok=True)
                for file in my_docs_dir.glob("*"): file.unlink() # Clean directory

                for i, (doc, url) in enumerate(zip(documents, source_urls)):
                    doc_path = my_docs_dir / f"doc_{i}.txt"
                    with open(doc_path, "w", encoding="utf-8") as f:
                        f.write(f"Source URL: {url}\n\n{doc}")
                logging.debug(f"Saved {num_valid_pages} documents to {my_docs_dir} for hybrid research.")

                # --- Start Researcher Block ---
                logging.info(f"[{funder_name}] Initializing GPTResearcher (mode: {report_source_mode})...")
                researcher = GPTResearcher(query=prompt, report_type="subtopic_report", report_source=report_source_mode, subtopics=subtopics)

                logging.info(f"[{funder_name}] Calling conduct_research...")
                research_result = await researcher.conduct_research() # conduct_research might not return much useful directly
                logging.info(f"[{funder_name}] conduct_research completed.")

                logging.info(f"[{funder_name}] Calling write_report...")
                report_content = await researcher.write_report()
                logging.info(f"[{funder_name}] write_report completed.")
                # --- End Researcher Block ---

                report_generated = True
                logging.info(f"Hybrid research report generated for {funder_name}.")

            except Exception as researcher_error: # Catch any exception during research
                logging.error(f"[{funder_name}] EXCEPTION during {report_source_mode.upper()} research: {researcher_error}", exc_info=True)
                final_status_message = f"{report_source_mode.capitalize()} Research Exception"
                report_content = None # Ensure no partial report is processed
                report_generated = False
            finally:
                # Clean up temp docs dir regardless of success/failure
                if my_docs_dir.exists():
                    shutil.rmtree(my_docs_dir)
                    logging.debug(f"Cleaned up {my_docs_dir}.")

        else: # >= 20 pages
            report_source_mode = "local_documents"
            logging.info(f"Using LOCAL research mode for {funder_name} ({num_valid_pages} pages).")
            try:
                # --- Start Researcher Block ---
                logging.info(f"[{funder_name}] Initializing GPTResearcher (mode: {report_source_mode})...")
                researcher = GPTResearcher(
                    query=prompt, report_type="subtopic_report", report_source=report_source_mode,
                    documents=documents, source_urls=source_urls, subtopics=subtopics
                )

                logging.info(f"[{funder_name}] Calling conduct_research...")
                research_result = await researcher.conduct_research()
                logging.info(f"[{funder_name}] conduct_research completed.")

                logging.info(f"[{funder_name}] Calling write_report...")
                report_content = await researcher.write_report()
                logging.info(f"[{funder_name}] write_report completed.")
                # --- End Researcher Block ---

                report_generated = True
                logging.info(f"Local research report generated for {funder_name}.")

            except Exception as researcher_error: # Catch any exception during research
                logging.error(f"[{funder_name}] EXCEPTION during {report_source_mode.upper()} research: {researcher_error}", exc_info=True)
                final_status_message = f"{report_source_mode.capitalize()} Research Exception"
                report_content = None # Ensure no partial report is processed
                report_generated = False

        # --- Parsing and Upserting ---
        if report_generated and report_content:
            logging.info(f"Attempting to parse report for {funder_name}...")
            structured_data = await parse_markdown_report(report_content, funder_name)
            if structured_data:
                report_parsed = True
                logging.info(f"Report parsed successfully for {funder_name}. Attempting upsert...")
                upsert_success = upsert_funder_report(structured_data, funder_name)
                if upsert_success:
                    report_upserted = True
                    logging.info(f"Report upserted successfully for {funder_name}.")
                else:
                    logging.error(f"Report upsert failed for {funder_name}.")
            else:
                logging.error(f"Report parsing failed for {funder_name}.")
        elif report_generated and not report_content:
             logging.error(f"Report was marked as generated but content is empty for {funder_name}.")

    except Exception as process_error:
        logging.error(f"Unhandled exception during processing for {funder_name}: {process_error}", exc_info=True)

    logging.info(f"Finished processing funder: {funder_name}")


async def main(redis_client: redis.Redis, init_queue: bool):
    if init_queue:
        logging.info("Initialization mode: Fetching funders and populating Redis queue.")
        print("Initialization mode: Fetching funders and populating Redis queue.")
        count = fetch_and_queue_funder_names(redis_client)
        logging.info(f"Queue initialization finished. Added {count} funders.")
        print(f"Queue initialization finished. Added {count} funders.")
        return  # Exit after initialization

    logging.info("Worker mode: Starting to process funders from Redis queue...")
    print("Worker mode: Starting to process funders from Redis queue...")

    processed_count = 0
    while True:
        try:
            # Pop from the right (end) of the list, block for 1 second if empty
            result = redis_client.brpop(REDIS_QUEUE_NAME, timeout=1)
            if result:
                _, funder_name_bytes = result
                funder_name = funder_name_bytes.decode('utf-8')
                logging.info(f"Worker processing funder: {funder_name}")
                await process_funder(funder_name)
                processed_count += 1
            else:
                # Queue is empty
                logging.info("Redis queue is empty. Worker exiting.")
                print("Redis queue is empty. Worker exiting.")
                break
        except redis.exceptions.ConnectionError as redis_conn_error:
             logging.error(f"Redis connection error: {redis_conn_error}. Retrying in 5 seconds...", exc_info=True)
             await asyncio.sleep(5)
        except Exception as e:
            logging.error(f"Error during worker loop: {e}", exc_info=True)
            # Decide if we should break or continue on other errors
            await asyncio.sleep(1)  # Avoid tight loop on persistent errors

    logging.info(f"Worker finished. Processed {processed_count} funders.")
    print(f"Worker finished. Processed {processed_count} funders.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run Funder Research Worker or Initialize Queue.")
    parser.add_argument('--init-queue', action='store_true', help='Fetch funders from SQLite rag_chunks and initialize the Redis queue.')
    args = parser.parse_args()

    print("Script starting...")
    
    # Verify SQLite database exists
    if not SQLITE_DB_PATH.exists():
        logging.error(f"FATAL: SQLite database not found at {SQLITE_DB_PATH}")
        print(f"FATAL: SQLite database not found at {SQLITE_DB_PATH}")
        exit(1)
    
    try:
        redis_client = redis.Redis(host=REDIS_HOST, port=REDIS_PORT, db=0)
        redis_client.ping()  # Test connection
        logging.info("Successfully connected to Redis.")
    except redis.exceptions.ConnectionError as e:
        logging.error(f"FATAL: Could not connect to Redis at {REDIS_HOST}:{REDIS_PORT} - {e}")
        print(f"FATAL: Could not connect to Redis at {REDIS_HOST}:{REDIS_PORT} - {e}")
        exit(1)  # Exit if Redis connection fails at startup

    try:
         asyncio.run(main(redis_client, args.init_queue))
    except Exception as main_exc:
         logging.error(f"Unhandled exception in main execution: {main_exc}", exc_info=True)
         print(f"Unhandled exception in main execution: {main_exc}")
    finally:
         logging.info("Script finished.")
         print("Script finished.")
