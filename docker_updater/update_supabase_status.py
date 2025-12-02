import os
from dotenv import load_dotenv
from supabase import create_client, Client
import logging

load_dotenv()

# Setup logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

def update_unprocessed_column():
    """
    Updates the 'unprocessed' column in the 'site_pages' Supabase table.
    Sets the value to 'LIMITED SCRAPE' for funders with <= 10 rows.
    """
    url: str = os.environ.get("SUPABASE_URL")
    key: str = os.environ.get("SUPABASE_SERVICE_KEY")

    if not url or not key:
        logging.error("Supabase URL or Service Key not found in environment variables.")
        return

    supabase: Client = create_client(url, key)

    try:
        # Use aggregate function to count rows per funder_name
        # Get all funder_names
        try:
            # Get all funder_names
            response = supabase.table('site_pages') \
                .select('funder_name') \
                .neq('funder_name', None) \
                .execute()
            
            funders_data = response.data

            # Count occurrences of each funder_name
            funder_counts = {}
            for row in funders_data:
                funder_name = row.get('funder_name')
                if funder_name:
                    funder_counts[funder_name] = funder_counts.get(funder_name, 0) + 1

            logging.info(f"Found {len(funder_counts)} unique funders")

            # Filter for funders with <= 10 rows
            limited_scrape_funders_data = [
                {"funder_name": funder_name}
                for funder_name, count in funder_counts.items()
                if count <= 10
            ]
        except Exception as e:
            logging.error(f"Error fetching or processing funders: {str(e)}")
            return

        limited_scrape_funders = [
            funder_data["funder_name"]
            for funder_data in limited_scrape_funders_data
        ]

        logging.info(f"Found {len(limited_scrape_funders)} funders with limited scrape: {limited_scrape_funders}")

        # Update rows for funders with limited scrapes to 'LIMITED SCRAPE'
        if limited_scrape_funders:
            try:
                update_response = supabase.table("site_pages") \
                    .update({"unprocessed": "LIMITED SCRAPE"}) \
                    .in_("funder_name", limited_scrape_funders) \
                    .neq("unprocessed", "processed") \
                    .execute()
                
                logging.info(f"Updated rows to 'LIMITED SCRAPE' for funders with limited scrape")
            except Exception as e:
                logging.error(f"Error updating limited scrape funders: {str(e)}")
        else:
            logging.info("No funders with limited scrape found")


        logging.info("Script execution completed.")

    except Exception as e:
        logging.error(f"An unexpected error occurred: {e}")

if __name__ == "__main__":
    update_unprocessed_column()
