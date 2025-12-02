import os
import pandas as pd
from supabase import create_client, Client
from dotenv import load_dotenv

load_dotenv()

# Load environment variables
supabase_url = os.getenv('SUPABASE_URL')
supabase_key = os.getenv('SUPABASE_KEY')
table_name = os.getenv('SUPABASE_TABLE', 'funder_reports')

# Initialize Supabase client
supabase: Client = create_client(supabase_url, supabase_key)

def export_table_to_csv():
    # Fetch all data from the table
    response = supabase.table(table_name).select("*").execute()
    
    # Convert to DataFrame and save as CSV
    df = pd.DataFrame(response.data)
    timestamp = pd.Timestamp.now().strftime('%Y%m%d_%H%M%S')
    filename = f'supabase_export_{timestamp}.csv'
    output_path = f'exports/{filename}'
    df.to_csv(output_path, index=False)
    return filename

if __name__ == "__main__":
    output_file = export_table_to_csv()
    print(f"Successfully exported {table_name} to {output_file}")
