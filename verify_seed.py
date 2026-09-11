import csv
import re
import sys
from pathlib import Path

def get_sql_inserts(sql_content, table_name):
    # Regex to find INSERT INTO table_name (...) VALUES (...);
    pattern = re.compile(
        rf"INSERT INTO\s+{table_name}\s*\((.*?)\)\s*VALUES\s*(.*?);",
        re.IGNORECASE | re.DOTALL
    )
    matches = pattern.findall(sql_content)
    
    if not matches:
        return [], []
        
    cols_str, values_str = matches[0]
    cols = [c.strip() for c in cols_str.split(',')]
    
    # Parse the tuples
    rows = []
    # Simplified parser: match (...)
    # Since there are strings with commas, it's safer to use a better regex or ast.
    
    # Let's split by ),( or similar
    values_str = values_str.strip()
    # Remove leading ( and trailing )
    if values_str.startswith('(') and values_str.endswith(')'):
        # We need a proper parser for SQL values
        pass
        
    import ast
    # We can replace SQL NULL with None, true with True, false with False
    # ARRAY['...'] with ['...']
    v = values_str.replace('\n', ' ')
    v = re.sub(r'--.*?(\n|$)', '', v) # remove comments
    
    v = v.replace('NULL', 'None').replace('true', 'True').replace('false', 'False')
    v = re.sub(r"ARRAY\[(.*?)\]", r"[\1]", v)
    
    # wrap in list
    v = f"[{v}]"
    
    try:
        rows = ast.literal_eval(v)
    except Exception as e:
        print(f"Error parsing SQL values for {table_name}: {e}")
        return cols, []
        
    return cols, rows

sql_file = Path(r"c:\Users\lenovo\Desktop\Things\ABHISHEK\SRMIST\HACKATHON\MEDVISION_26\veda-docs\supabase\migrations\20260910000001_seed_reference_data.sql")
with open(sql_file, 'r', encoding='utf-8') as f:
    sql_content = f.read()

csv_dir = Path(r"c:\Users\lenovo\Desktop\Things\ABHISHEK\SRMIST\HACKATHON\MEDVISION_26\veda-docs\supabase\seed-data")

def check_table(csv_name, table_name, mapping=None):
    if not mapping:
        mapping = {}
        
    csv_file = csv_dir / csv_name
    print(f"--- Checking {csv_name} -> {table_name} ---")
    if not csv_file.exists():
        print("CSV file missing.")
        return
        
    with open(csv_file, 'r', encoding='utf-8') as f:
        reader = list(csv.DictReader(f))
        
    csv_rows = reader
    csv_headers = list(csv_rows[0].keys()) if csv_rows else []
    print(f"CSV Headers ({len(csv_headers)}): {csv_headers}")
    print(f"CSV Data Rows: {len(csv_rows)}")
    
    sql_cols, sql_rows = get_sql_inserts(sql_content, table_name)
    print(f"SQL Columns ({len(sql_cols)}): {sql_cols}")
    print(f"SQL Data Rows: {len(sql_rows)}")
    
    if len(sql_rows) == 0:
        print(f"FAIL - No SQL rows found for {table_name}")
        return

    # Check for row count mismatches
    if len(csv_rows) != len(sql_rows):
        print(f"FAIL - Row count mismatch: CSV {len(csv_rows)} != SQL {len(sql_rows)}")
        
    # Check every CSV row vs SQL
    for i, crow in enumerate(csv_rows):
        if i >= len(sql_rows):
            break
            
        srow = sql_rows[i]
        sql_dict = dict(zip(sql_cols, srow))
        
        for ch in csv_headers:
            sql_col_name = mapping.get(ch, ch)
            
            if sql_col_name not in sql_dict:
                # print(f"Column {ch} mapped to {sql_col_name} not in SQL insert.")
                continue
                
            c_val = crow[ch]
            s_val = sql_dict[sql_col_name]
            
            # Normalization for comparison
            # Blank CSV -> None in SQL
            expected_s_val = c_val
            if c_val == "":
                expected_s_val = None
            
            # Booleans
            if c_val.lower() == "true":
                expected_s_val = True
            elif c_val.lower() == "false":
                expected_s_val = False
                
            # If expected_s_val is a string in CSV but list in SQL (ambiguous_alternatives)
            if isinstance(s_val, list):
                if c_val == "":
                    expected_s_val = None
                else:
                    expected_s_val = [c_val]
                    
            if s_val != expected_s_val:
                print(f"Row {i+1} mismatch on {ch}: CSV='{c_val}' -> SQL={s_val}")


check_table("star_alleles.csv", "star_allele_reference")
check_table("enzyme_interactions.csv", "enzyme_interaction_reference")
check_table("cpic_guidelines.csv", "cpic_guideline")
check_table("ancestry_frequencies.csv", "ancestry_allele_frequency", {"allele": "diplotype"})
check_table("warfarin_dosing_table.csv", "warfarin_dosing_table")
