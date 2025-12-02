import asyncio
import json
import os
import sys  # Import sys
from dotenv import load_dotenv
from supabase import create_client, Client
import logging
import os  # Import os
import google.generativeai as genai
from pydantic import BaseModel, Field
from typing import Optional, List
import markdown
from bs4 import BeautifulSoup


# Load environment variables
load_dotenv(dotenv_path="gpt-researcher/.env")
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")
GOOGLE_API_KEY = os.environ.get("GOOGLE_API_KEY")

# Initialize Supabase client
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# Configure the Gemini API
genai.configure(api_key=GOOGLE_API_KEY)
model = genai.GenerativeModel('gemini-1.5-flash')

# Define the Pydantic model for the JSON schema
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

async def parse_markdown_with_gpt(markdown_report: str, funder_name: str) -> FunderReport:
    """Parses the markdown report using BeautifulSoup to extract structured JSON."""
    try:
        # Convert markdown to HTML
        html_report = markdown.markdown(markdown_report) # Convert markdown to HTML here

        # Parse HTML with BeautifulSoup
        soup = BeautifulSoup(html_report, 'html.parser')

        logging.info("Extracting data based on headings")
        # Initialize variables for content collection
        current_main_heading = None
        current_sub_heading = None
        current_content = []
        data = {}

        # Map common heading variations to standardized keys with comprehensive variations
        heading_map = {
            'deadlines': ['deadlines', 'new and recurrent deadlines', 'new, recurrent, and old deadlines', 'new deadlines', 'recurrent deadlines', 'old deadlines', 'application deadlines', 'deadline information', 'when to apply'],
            'application_form_questions': ['application form questions', 'application process', 'key questions', 'form questions', 'application questions', 'questions included', 'what to include', 'application details'],
            'application_form_url': ['url location of the application form', 'application form url', 'url of application form', 'where to apply', 'application form location', 'form location', 'how to access the form', 'application link'],
            'guidance_documents_url': ['url location of guidance documents', 'guidance documents url', 'url of guidance documents', 'guidance location', 'guidance documents', 'where to find guidance', 'guidance information', 'guidance notes'],
            'mission_and_objectives': ['mission and objectives', 'text on mission and objectives', 'mission', 'objectives', 'about us', 'purpose', 'aims', 'what we do', 'our mission', 'our objectives', 'about the charity', 'about the foundation'],
            'funding_programmes': ['funding programmes', 'specific funding programmes', 'programmes', 'funding', 'what we fund', 'grants available', 'types of grants', 'grant programmes', 'funding streams', 'funding opportunities', 'available funding', 'our grants'],
            'estimated_time_to_complete_application': ['estimated time to complete the application', 'estimated time', 'application time', 'how long to apply', 'time to complete', 'completion time', 'time required', 'application duration', 'application completion time', 'time to apply'],
            'eligibility_requirements': ['eligibility requirements', 'eligibility', 'who can apply', 'criteria', 'requirements', 'who is eligible', 'qualifying criteria', 'eligibility criteria', 'who we fund', 'eligible organisations', 'who can apply', 'eligibility criteria'],
            'turnaround_time': ['turnaround time', 'processing time', 'decision time', 'when to expect a response', 'response time', 'application timeline', 'decision timeline', 'review period', 'assessment time', 'decision process', 'timeline', 'decision timeline', 'application outcome timeline'],
            'application_requirements': ['application requirements', 'how to apply', 'application process', 'what you need to apply', 'required documents', 'submission requirements', 'what to submit', 'application guidelines', 'submission process', 'required information', 'how to submit', 'what to include in your application'],
            'application_form_url': ['url location of the application form', 'application form url', 'url of application form', 'where to apply', 'application form location', 'form location', 'how to access the form', 'application link', 'application form link', 'access application', 'get application form'],
            'guidance_documents_url': ['url location of guidance documents', 'guidance documents url', 'url of guidance documents', 'guidance location', 'guidance documents', 'where to find guidance', 'guidance information', 'guidance notes', 'application guidance', 'guidelines for applicants', 'funding guidelines'],
            'is_legitimate_funder': ['active uk grantsmaking trust or foundation', 'active uk grantsmaking trust', 'active grantsmaking trust or foundation', 'active grantsmaking trust', 'grantsmaking activity', 'evidence of activity', 'active status', 'uk grantsmaking status', 'grants to multiple organizations', 'grant making status', 'funder status']
        }
        
        for element in soup.find_all(['h2', 'h3', 'p', 'ul', 'ol', 'li']):
            text = element.text.strip()
            
            if element.name == 'h2':
                # Process previous content if exists
                if current_main_heading and current_content:
                    content_text = '\n'.join(current_content)
                    # Try to map the heading to a standardized key
                    matched = False
                    heading_lower = current_main_heading.lower()
                    logging.info(f"Trying to match main heading: {current_main_heading}")
                    for std_key, variations in heading_map.items():
                        if any(var in heading_lower for var in variations):
                            if std_key in data:
                                logging.info(f"Appending content to existing key: {std_key}")
                                data[std_key] = data[std_key] + "\n\n" + content_text
                            else:
                                logging.info(f"Creating new entry for key: {std_key}")
                                data[std_key] = content_text
                            matched = True
                            break
                    if not matched:
                        logging.info(f"No match found for main heading: {current_main_heading}")
                
                current_main_heading = text
                current_sub_heading = None
                current_content = []
            
            elif element.name == 'h3':
                # Process previous content if exists
                if (current_main_heading or current_sub_heading) and current_content:
                    content_text = '\n'.join(current_content)
                    heading_to_check = current_sub_heading or current_main_heading
                    matched = False
                    heading_lower = heading_to_check.lower()
                    logging.info(f"Trying to match heading: {heading_to_check}")
                    for std_key, variations in heading_map.items():
                        if any(var in heading_lower for var in variations):
                            if std_key in data:
                                logging.info(f"Appending content to existing key: {std_key}")
                                data[std_key] = data[std_key] + "\n\n" + content_text
                            else:
                                logging.info(f"Creating new entry for key: {std_key}")
                                data[std_key] = content_text
                            matched = True
                            break
                    if not matched:
                        logging.info(f"No match found for heading: {heading_to_check}")
                
                current_sub_heading = text
                current_content = []
            
            else:
                if current_main_heading or current_sub_heading:
                    # Handle nested lists and paragraphs
                    if element.name == 'li':
                        # Add bullet point for list items
                        current_content.append("• " + text)
                    else:
                        current_content.append(text)

        # Process the final section
        if (current_main_heading or current_sub_heading) and current_content:
            content_text = '\n'.join(current_content)
            heading_to_check = current_sub_heading or current_main_heading
            matched = False
            heading_lower = heading_to_check.lower()
            logging.info(f"Trying to match final heading: {heading_to_check}")
            for std_key, variations in heading_map.items():
                if any(var in heading_lower for var in variations):
                    if std_key in data:
                        logging.info(f"Appending content to existing key: {std_key}")
                        data[std_key] = data[std_key] + "\n\n" + content_text
                    else:
                        logging.info(f"Creating new entry for key: {std_key}")
                        data[std_key] = content_text
                    matched = True
                    break
            if not matched:
                logging.info(f"No match found for final heading: {heading_to_check}")

        # Create a dictionary to hold the extracted data using the same keys as heading_map
        # Create a dictionary to hold the extracted data using the same keys as heading_map
        extracted_data = {}
        for key in heading_map.keys():
            extracted_data[key] = data.get(key, None)

        logging.info(f"Extracted data: {extracted_data}")
        report = FunderReport(**extracted_data)
        return report

    except Exception as e:
        logging.error(f"BeautifulSoup parsing failed for {funder_name}: {e}")
        return FunderReport()

async def upsert_report(funder_data: FunderReport, funder_name: str):
    """Upserts the funder report data into the Supabase table."""
    try:
        # Convert the Pydantic model to a dictionary
        funder_data_dict = funder_data.dict()
        funder_data_dict["funder_name"] = funder_name
        # Fetch any existing record from the funder_reports table.
        existing_record = supabase.table("funder_reports").select("id").eq("funder_name", funder_name).execute()
        existing_id = existing_record.data[0]["id"] if existing_record.data else None

        if existing_id:
            funder_data_dict["id"] = existing_id  # Include the id for updating

        logging.info(f"Attempting to upsert data for {funder_name}...")
        response = supabase.table("funder_reports").upsert(funder_data_dict).execute()
        logging.info(f"Upsert response: {response}")
        if response and hasattr(response, 'error') and response.error:
            logging.error(f"Error upserting data for {funder_name}: {response.error}")
        else:
            logging.info(f"Successfully upserted data for {funder_name}")
    except Exception as e:
        print(f"Error storing report for {funder_name}: {e}")

async def funder_report_exists(funder_name: str) -> bool:
    """Checks if a funder report already exists in the database."""
    try:
        response = supabase.table("funder_reports").select("funder_name").eq("funder_name", funder_name).execute()
        return len(response.data) > 0
    except Exception as e:
        logging.error(f"Error checking for existing funder report: {e}")
        return False

async def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s:%(message)s")

    output_dir = "outputs"
    funder_names = [d for d in os.listdir(output_dir) if os.path.isdir(os.path.join(output_dir, d))]

    if not funder_names:
        logging.info("No funder directories found in outputs folder.")
        print("No funder directories found in outputs folder.")
        return

    logging.info(f"Found funder directories: {funder_names}")

    for funder_name in funder_names:
        if await funder_report_exists(funder_name):
            logging.info(f"Report for {funder_name} already exists. Skipping: {funder_name}")
            continue

        # Construct input file path
        input_file_path = os.path.join(output_dir, funder_name.strip(), "report.md")  # Use funder_name.strip() to match directory

        try:
            # Read markdown report from file
            with open(input_file_path, "r", encoding="utf-8") as f:
                markdown_report = f.read()
        except FileNotFoundError:
            logging.error(f"Error: Markdown report file not found: {input_file_path}")
            print(f"Error: Markdown report file not found: {input_file_path}")  # Added print for user feedback
            continue

        # Convert markdown to HTML
        logging.info(f"Reading markdown report from {input_file_path}")
        html_report = markdown.markdown(markdown_report)
        logging.info("Converted markdown to HTML")

        # Parse the HTML report
        structured_json = await parse_markdown_with_gpt(markdown_report, funder_name)  # Pass markdown report, parsing function will convert to HTML

        if structured_json:
            logging.info(f"Parsed structured JSON for {funder_name}")
            await upsert_report(structured_json, funder_name)
        else:
            logging.error(f"Failed to parse structured JSON for {funder_name}")

if __name__ == "__main__":
    asyncio.run(main())
