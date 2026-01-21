import os
import pandas as pd
import numpy as np
import re
from datetime import datetime
import json
import io
import base64
from flask import Flask, render_template, request, jsonify, send_file, session
import uuid

app = Flask(__name__)
app.secret_key = 'simbench-asset-tool-secret-key-' + str(uuid.uuid4())

# Column mapping
COLUMN_MAPPING = {
    'ASSETDESC': 'Asset Description',
    'AssetDesc': 'Asset Description',
    'ASSET DESCRIPTION': 'Asset Description',
    'BENCH LOCATION': 'Bench Location',
    'BenchLocation': 'Bench Location',
    'Bench Location': 'Bench Location',
    'AssetID': 'Asset ID',
    'ASSETID': 'Asset ID',
    'ASSET ID': 'Asset ID',
    'Asset Owner': 'Asset Owner',
    'ASSETOWNER': 'Asset Owner',
    'Project': 'Bench Name',
    'PROJECT': 'Bench Name',
    'Bench Name': 'Bench Name',
    'DATE': 'Date',
    'Last Update Date': 'Date',
    'UPDATED_DATE': 'Date'
}

def standardize_column_names(df):
    """Standardize column names using mapping"""
    if df is None or df.empty:
        return df
    
    df_columns = df.columns.tolist()
    standardized_columns = []
    
    for col in df_columns:
        col_str = str(col).strip()
        if col_str.lower() in ['sl no', 'slno', 'sl']:
            standardized_columns.append('Sl No')
            continue
            
        found = False
        for alt_name, standard_name in COLUMN_MAPPING.items():
            if alt_name.lower() == col_str.lower():
                standardized_columns.append(standard_name)
                found = True
                break
        if not found:
            standardized_columns.append(col_str)
    
    df.columns = standardized_columns
    return df

def clean_asset_id(asset_id):
    """Clean asset ID by removing special characters"""
    if pd.isna(asset_id):
        return ''
    
    asset_str = str(asset_id)
    cleaned = re.sub(r'[^A-Za-z0-9]', '', asset_str)
    return cleaned.upper()

def extract_base_asset_details(df):
    """Extract asset details from base file for comparison"""
    if df is None or df.empty or 'Asset ID' not in df.columns:
        return {}
    
    asset_details = {}
    for idx, row in df.iterrows():
        if pd.notna(row.get('Asset ID')):
            cleaned_id = clean_asset_id(row['Asset ID'])
            if cleaned_id:
                details = {}
                for col in df.columns:
                    if col != 'Sl No' and col in row:
                        details[col] = row[col] if pd.notna(row[col]) else ''
                
                asset_details[cleaned_id] = details
    return asset_details

def initialize_data_store():
    """Initialize session data store"""
    if 'data_store' not in session:
        session['data_store'] = {
            'base_df': None,
            'comparison_df': None,
            'sorted_df': None,
            'transferred_df': None,
            'base_asset_details': {},
            'next_sl_no': 1
        }
    return session['data_store']

def update_data_store(key, value):
    """Update data store in session"""
    data_store = initialize_data_store()
    data_store[key] = value
    session['data_store'] = data_store
    session.modified = True

@app.route('/')
def index():
    """Main page"""
    return render_template('index.html')

@app.route('/health')
def health():
    """Health check endpoint"""
    return jsonify({'status': 'ok', 'message': 'Asset Tracking Tool is running'})

@app.route('/upload_base', methods=['POST'])
def upload_base():
    """Upload base file"""
    try:
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No file uploaded'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'}), 400
        
        # Check file extension
        allowed_extensions = {'.csv', '.xlsx', '.xls'}
        file_ext = os.path.splitext(file.filename)[1].lower()
        
        if file_ext not in allowed_extensions:
            return jsonify({'success': False, 'error': 'Invalid file type. Use CSV or Excel files.'}), 400
        
        # Read file based on extension
        if file_ext == '.csv':
            df = pd.read_csv(file)
        else:
            df = pd.read_excel(file)
        
        # Standardize column names
        df = standardize_column_names(df)
        
        # Initialize SL No if not exists
        if 'Sl No' not in df.columns:
            df.insert(0, 'Sl No', range(1, len(df) + 1))
            next_sl_no = len(df) + 1
        else:
            # Ensure Sl No is numeric
            df['Sl No'] = pd.to_numeric(df['Sl No'], errors='coerce')
            max_sl = df['Sl No'].max()
            next_sl_no = int(max_sl) + 1 if pd.notna(max_sl) else len(df) + 1
        
        # Store in session
        data_store = initialize_data_store()
        data_store['base_df'] = df.to_dict('records')
        data_store['base_asset_details'] = extract_base_asset_details(df)
        data_store['next_sl_no'] = next_sl_no
        session['data_store'] = data_store
        
        # Prepare response
        columns = df.columns.tolist()
        preview = df.head(20).fillna('').to_dict('records')
        
        return jsonify({
            'success': True,
            'message': f'Base file loaded successfully! ({len(df)} rows)',
            'columns': columns,
            'preview': preview,
            'row_count': len(df),
            'next_sl_no': next_sl_no
        })
        
    except Exception as e:
        app.logger.error(f"Error uploading base file: {str(e)}")
        return jsonify({'success': False, 'error': f'Error processing file: {str(e)}'}), 500

@app.route('/upload_compare', methods=['POST'])
def upload_compare():
    """Upload file for comparison"""
    try:
        data_store = initialize_data_store()
        
        if data_store['base_df'] is None:
            return jsonify({'success': False, 'error': 'Please load base file first'}), 400
        
        if 'file' not in request.files:
            return jsonify({'success': False, 'error': 'No file uploaded'}), 400
        
        file = request.files['file']
        if file.filename == '':
            return jsonify({'success': False, 'error': 'No file selected'}), 400
        
        # Check file extension
        allowed_extensions = {'.csv', '.xlsx', '.xls'}
        file_ext = os.path.splitext(file.filename)[1].lower()
        
        if file_ext not in allowed_extensions:
            return jsonify({'success': False, 'error': 'Invalid file type. Use CSV or Excel files.'}), 400
        
        # Read uploaded file
        if file_ext == '.csv':
            upload_df = pd.read_csv(file)
        else:
            upload_df = pd.read_excel(file)
        
        # Standardize column names
        upload_df = standardize_column_names(upload_df)
        
        # Convert base_df from dict back to DataFrame
        base_df = pd.DataFrame(data_store['base_df'])
        base_asset_details = data_store['base_asset_details']
        
        # Ensure required columns exist
        base_columns = [col for col in base_df.columns.tolist() if col != 'Sl No']
        comparison_df = pd.DataFrame()
        
        # Copy columns from upload_df
        for col in base_columns:
            if col in upload_df.columns:
                comparison_df[col] = upload_df[col]
            else:
                comparison_df[col] = np.nan
        
        # Initialize status columns
        comparison_df['Comparison Status'] = 'New'
        comparison_df['Status Tag'] = 'new'
        
        # Compare with base file
        if 'Asset ID' in comparison_df.columns:
            for idx, row in comparison_df.iterrows():
                asset_id = row.get('Asset ID')
                if pd.notna(asset_id):
                    cleaned_id = clean_asset_id(asset_id)
                    
                    if cleaned_id and cleaned_id in base_asset_details:
                        base_details = base_asset_details[cleaned_id]
                        
                        # Get owner values
                        upload_owner = row.get('Asset Owner', '') if 'Asset Owner' in row and pd.notna(row.get('Asset Owner')) else ''
                        base_owner = base_details.get('Asset Owner', '')
                        
                        # Populate missing Asset Owner from base file
                        if 'Asset Owner' in comparison_df.columns and (pd.isna(upload_owner) or upload_owner == ''):
                            comparison_df.at[idx, 'Asset Owner'] = base_owner
                            upload_owner = base_owner
                        
                        # Determine status
                        if upload_owner and base_owner and str(upload_owner).strip() != str(base_owner).strip():
                            comparison_df.at[idx, 'Comparison Status'] = f'Exists in Base (Different Owner: {base_owner} → {upload_owner})'
                            comparison_df.at[idx, 'Status Tag'] = 'different_owner'
                        else:
                            comparison_df.at[idx, 'Comparison Status'] = 'Exists in Base'
                            comparison_df.at[idx, 'Status Tag'] = 'exists'
        
        # Store comparison results
        data_store['comparison_df'] = comparison_df.fillna('').to_dict('records')
        session['data_store'] = data_store
        
        # Calculate statistics
        status_tags = comparison_df['Status Tag'].value_counts()
        new_rows = status_tags.get('new', 0)
        existing_rows = status_tags.get('exists', 0)
        different_owner_rows = status_tags.get('different_owner', 0)
        
        # Prepare response
        columns = comparison_df.columns.tolist()
        preview = comparison_df.head(20).fillna('').to_dict('records')
        
        return jsonify({
            'success': True,
            'message': f'Comparison completed! ({len(comparison_df)} rows)',
            'columns': columns,
            'preview': preview,
            'stats': {
                'new': int(new_rows),
                'exists': int(existing_rows),
                'different_owner': int(different_owner_rows),
                'total': len(comparison_df)
            }
        })
        
    except Exception as e:
        app.logger.error(f"Error in comparison: {str(e)}")
        return jsonify({'success': False, 'error': f'Error comparing files: {str(e)}'}), 500

@app.route('/search', methods=['POST'])
def search():
    """Search in base file"""
    try:
        data_store = initialize_data_store()
        
        if data_store['base_df'] is None:
            return jsonify({'success': False, 'error': 'No base file loaded'}), 400
        
        data = request.json
        search_by = data.get('search_by', 'Asset ID')
        search_value = data.get('search_value', '').strip()
        bench_filter = data.get('bench_filter', '')
        
        # Convert base_df from dict back to DataFrame
        search_df = pd.DataFrame(data_store['base_df'])
        
        # Apply Bench Name filter
        if bench_filter and bench_filter != 'All' and 'Bench Name' in search_df.columns:
            search_df = search_df[search_df['Bench Name'] == bench_filter]
        
        # Apply search filter
        if search_value:
            if search_by == "Asset ID":
                search_df['Cleaned_ID'] = search_df['Asset ID'].apply(lambda x: clean_asset_id(x) if pd.notna(x) else '')
                search_df = search_df[search_df['Cleaned_ID'].str.contains(clean_asset_id(search_value), case=False, na=False)]
                search_df = search_df.drop('Cleaned_ID', axis=1)
            elif search_by in search_df.columns:
                search_df = search_df[search_df[search_by].astype(str).str.contains(search_value, case=False, na=False)]
        
        # Store sorted results
        data_store['sorted_df'] = search_df.fillna('').to_dict('records')
        session['data_store'] = data_store
        
        # Prepare response
        preview = search_df.head(50).fillna('').to_dict('records')
        columns = search_df.columns.tolist()
        
        return jsonify({
            'success': True,
            'message': f'Found {len(search_df)} matching records',
            'columns': columns,
            'preview': preview,
            'row_count': len(search_df)
        })
        
    except Exception as e:
        app.logger.error(f"Error in search: {str(e)}")
        return jsonify({'success': False, 'error': f'Search error: {str(e)}'}), 500

@app.route('/detect_transfers', methods=['POST'])
def detect_transfers():
    """Detect transferred assets between two files"""
    try:
        if 'old_file' not in request.files or 'new_file' not in request.files:
            return jsonify({'success': False, 'error': 'Both files are required'}), 400
        
        old_file = request.files['old_file']
        new_file = request.files['new_file']
        
        if old_file.filename == '' or new_file.filename == '':
            return jsonify({'success': False, 'error': 'Please select both files'}), 400
        
        # Check file extensions
        old_ext = os.path.splitext(old_file.filename)[1].lower()
        new_ext = os.path.splitext(new_file.filename)[1].lower()
        allowed_extensions = {'.csv', '.xlsx', '.xls'}
        
        if old_ext not in allowed_extensions or new_ext not in allowed_extensions:
            return jsonify({'success': False, 'error': 'Invalid file type. Use CSV or Excel files.'}), 400
        
        # Read old file
        if old_ext == '.csv':
            old_df = pd.read_csv(old_file)
        else:
            old_df = pd.read_excel(old_file)
        
        # Read new file
        if new_ext == '.csv':
            new_df = pd.read_csv(new_file)
        else:
            new_df = pd.read_excel(new_file)
        
        # Standardize column names
        old_df = standardize_column_names(old_df)
        new_df = standardize_column_names(new_df)
        
        # Clean asset IDs
        old_clean_ids = {}
        for idx, row in old_df.iterrows():
            if 'Asset ID' in row and pd.notna(row['Asset ID']):
                cleaned_id = clean_asset_id(row['Asset ID'])
                if cleaned_id:
                    old_clean_ids[cleaned_id] = idx
        
        new_clean_ids = set()
        for idx, row in new_df.iterrows():
            if 'Asset ID' in row and pd.notna(row['Asset ID']):
                cleaned_id = clean_asset_id(row['Asset ID'])
                if cleaned_id:
                    new_clean_ids.add(cleaned_id)
        
        # Find transferred assets (in old but not in new)
        transferred_indices = []
        for cleaned_id, old_idx in old_clean_ids.items():
            if cleaned_id not in new_clean_ids:
                transferred_indices.append(old_idx)
        
        # Create transferred assets dataframe
        if transferred_indices:
            transferred_df = old_df.iloc[transferred_indices].copy()
            transferred_df['Status'] = 'Transferred (Missing in new file)'
            
            # Store in session
            data_store = initialize_data_store()
            data_store['transferred_df'] = transferred_df.fillna('').to_dict('records')
            session['data_store'] = data_store
            
            # Prepare response
            preview = transferred_df.head(50).fillna('').to_dict('records')
            columns = transferred_df.columns.tolist()
            
            return jsonify({
                'success': True,
                'message': f'Found {len(transferred_indices)} transferred assets',
                'columns': columns,
                'preview': preview,
                'row_count': len(transferred_df)
            })
        else:
            return jsonify({
                'success': True,
                'message': 'No transferred assets detected',
                'columns': [],
                'preview': [],
                'row_count': 0
            })
        
    except Exception as e:
        app.logger.error(f"Error in transfer detection: {str(e)}")
        return jsonify({'success': False, 'error': f'Transfer detection error: {str(e)}'}), 500

@app.route('/download/<file_type>')
def download_file(file_type):
    """Download files in various formats"""
    try:
        data_store = initialize_data_store()
        
        if file_type == 'base' and data_store['base_df']:
            df = pd.DataFrame(data_store['base_df'])
            filename = 'base_file.xlsx'
        elif file_type == 'comparison' and data_store['comparison_df']:
            df = pd.DataFrame(data_store['comparison_df'])
            filename = 'comparison_results.xlsx'
        elif file_type == 'search' and data_store['sorted_df']:
            df = pd.DataFrame(data_store['sorted_df'])
            filename = 'search_results.xlsx'
        elif file_type == 'transfers' and data_store['transferred_df']:
            df = pd.DataFrame(data_store['transferred_df'])
            filename = 'transferred_assets.xlsx'
        else:
            return jsonify({'success': False, 'error': 'No data available for download'}), 404
        
        # Create Excel file in memory
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine='openpyxl') as writer:
            df.to_excel(writer, index=False, sheet_name='Data')
        
        output.seek(0)
        
        return send_file(
            output,
            mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
            as_attachment=True,
            download_name=filename
        )
        
    except Exception as e:
        app.logger.error(f"Error downloading file: {str(e)}")
        return jsonify({'success': False, 'error': f'Download error: {str(e)}'}), 500

@app.route('/get_bench_names')
def get_bench_names():
    """Get unique bench names from base file"""
    try:
        data_store = initialize_data_store()
        
        if data_store['base_df'] is None:
            return jsonify({'success': False, 'bench_names': []})
        
        base_df = pd.DataFrame(data_store['base_df'])
        
        if 'Bench Name' not in base_df.columns:
            return jsonify({'success': False, 'bench_names': []})
        
        bench_names = sorted(base_df['Bench Name'].dropna().unique().tolist())
        return jsonify({'success': True, 'bench_names': bench_names})
        
    except Exception as e:
        app.logger.error(f"Error getting bench names: {str(e)}")
        return jsonify({'success': False, 'bench_names': []})

@app.route('/get_data/<data_type>')
def get_data(data_type):
    """Get data for display"""
    try:
        data_store = initialize_data_store()
        
        if data_type == 'base' and data_store['base_df']:
            df = pd.DataFrame(data_store['base_df'])
        elif data_type == 'comparison' and data_store['comparison_df']:
            df = pd.DataFrame(data_store['comparison_df'])
        elif data_type == 'search' and data_store['sorted_df']:
            df = pd.DataFrame(data_store['sorted_df'])
        elif data_type == 'transfers' and data_store['transferred_df']:
            df = pd.DataFrame(data_store['transferred_df'])
        else:
            return jsonify({'success': False, 'error': 'No data available'})
        
        columns = df.columns.tolist()
        data = df.fillna('').to_dict('records')
        
        return jsonify({
            'success': True,
            'columns': columns,
            'data': data,
            'row_count': len(df)
        })
        
    except Exception as e:
        app.logger.error(f"Error getting data: {str(e)}")
        return jsonify({'success': False, 'error': str(e)})

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)