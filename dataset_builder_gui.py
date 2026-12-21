import os
import sys
import argparse
import threading
import gzip
import tarfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from tkinter.scrolledtext import ScrolledText
import pandas as pd
import numpy as np

# Global metadata configuration
WEATHER_COLS_MAP = {
    'dry bulb': 'Dry_Bulb_Temperature_°C',
    'relative humidity': 'Relative_Humidity_%',
    'wind speed': 'Wind_Speed_m_s',
    'wind direction': 'Wind_Direction_Deg',
    'global horizontal': 'Global_Horizontal_Radiation_W_m2',
    'direct normal': 'Direct_Normal_Radiation_W_m2',
    'diffuse horizontal': 'Diffuse_Horizontal_Radiation_W_m2'
}

CORE_COMSTOCK_MAP = {
    'in.state_name': 'in_state_name',
    'in.state': 'in_state_name',
    'in.county_name': 'in_county_name',
    'in.comstock_building_type': 'in_building_type',
    'in.comstock_building_type_group': 'in_sector',
    'in.sqft..ft2': 'in_floor_area_ft2',
    'in.vintage': 'in_vintage',
    'in.heating_fuel': 'in_heating_fuel',
    'in.hvac_system_type': 'in_cooling_type',
    'in.service_water_heating_fuel': 'in_water_heater_type',
    'upgrade': 'upgrade',
    'weight': 'weight',
    'in.upgrade_name': 'in_upgrade_name',
    'applicability': 'applicability',
}

CORE_RESSTOCK_MAP = {
    'in.state': 'in_state_name',
    'in.county_name': 'in_county_name',
    'in.county': 'county_id',
    'in.geometry_building_type_recs': 'in_building_type',
    'in.sqft..ft2': 'in_floor_area_ft2',
    'in.vintage': 'in_vintage',
    'in.heating_fuel': 'in_heating_fuel',
    'in.hvac_cooling_type': 'in_cooling_type',
    'in.water_heater_fuel': 'in_water_heater_type',
    'completed_status': 'completed_status',
    'upgrade': 'upgrade',
    'weight': 'weight',
    'in.upgrade_name': 'in_upgrade_name',
    'applicability': 'applicability',
}

# Empty columns to inject for compatibility (removed since they are N/A)
COMPATIBILITY_COLS = []

def load_comstock_metadata_sample(file_path, nrows=1000):
    """Loads a sample of ComStock metadata from a .csv.gz tar archive or standard csv.gz."""
    try:
        if tarfile.is_tarfile(file_path):
            with tarfile.open(file_path, "r:gz") as tar:
                csv_member = None
                for member in tar.getmembers():
                    if member.name.endswith(".csv"):
                        csv_member = member
                        break
                if csv_member is None:
                    raise ValueError(f"No CSV member found in tar file {file_path}")
                f = tar.extractfile(csv_member)
                df = pd.read_csv(f, nrows=nrows, low_memory=False)
                return df
        else:
            with gzip.open(file_path, 'rt', encoding='utf-8', errors='ignore') as f:
                df = pd.read_csv(f, nrows=nrows, low_memory=False)
                return df
    except Exception as e:
        raise RuntimeError(f"Error reading ComStock metadata from {file_path}: {e}")

def load_comstock_metadata(file_path, cols_to_load=None):
    """Loads ComStock metadata with optional column filtering."""
    try:
        # Determine cols parameter
        usecols = list(cols_to_load) if cols_to_load else None
        
        if tarfile.is_tarfile(file_path):
            with tarfile.open(file_path, "r:gz") as tar:
                csv_member = None
                for member in tar.getmembers():
                    if member.name.endswith(".csv"):
                        csv_member = member
                        break
                if csv_member is None:
                    raise ValueError(f"No CSV member found in tar file {file_path}")
                f = tar.extractfile(csv_member)
                
                # Check actual file columns to prevent ValueError if a requested column is missing
                if usecols:
                    head_df = pd.read_csv(tar.extractfile(csv_member), nrows=5)
                    usecols = [c for c in usecols if c in head_df.columns]
                
                f = tar.extractfile(csv_member)
                df = pd.read_csv(f, usecols=usecols, low_memory=False)
                return df
        else:
            # Check actual columns
            if usecols:
                with gzip.open(file_path, 'rt', encoding='utf-8', errors='ignore') as f:
                    head_df = pd.read_csv(f, nrows=5)
                    usecols = [c for c in usecols if c in head_df.columns]
            
            with gzip.open(file_path, 'rt', encoding='utf-8', errors='ignore') as f:
                df = pd.read_csv(f, usecols=usecols, low_memory=False)
                return df
    except Exception as e:
        raise RuntimeError(f"Error reading ComStock metadata from {file_path}: {e}")

def clean_weather_columns(df):
    """Cleans raw weather columns into standard database names."""
    mapping = {}
    for col in df.columns:
        col_lower = col.lower()
        for pattern, standard_name in WEATHER_COLS_MAP.items():
            if pattern in col_lower:
                mapping[col] = standard_name
                break
    return df.rename(columns=mapping)

def extract_county_id_from_path(path):
    """Extracts county=Gxxxxxxx or folder names containing county IDs."""
    parts = path.replace("\\", "/").split("/")
    for part in parts:
        if part.startswith("county="):
            return part.split("=")[1]
        if part.startswith("G") and len(part) == 8 and part[1:].isdigit():
            return part
    return None

class DatasetPipeline:
    @staticmethod
    def scan_workspace(base_folder):
        """Scans the workspace to dynamically identify available states and ALL valid features."""
        states = []
        timeseries_dir = os.path.join(base_folder, "timeseries")
        if os.path.exists(timeseries_dir):
            for item in os.listdir(timeseries_dir):
                if os.path.isdir(os.path.join(timeseries_dir, item)):
                    states.append(item)
        states.sort()
        if not states:
            states = ['AZ', 'ME']

        # 1. Weather Columns
        weather_cols = list(WEATHER_COLS_MAP.values())
        
        # 2. Temporal Columns
        temporal_cols = ['hour', 'day_of_week', 'month', 'is_weekend', 'day_of_month']

        # 3. Core Metadata columns (pre-mapped clean names)
        core_cols = [
            'in_state_name', 'in_county_name', 'in_building_type', 'in_sector',
            'in_floor_area_ft2', 'in_vintage', 'in_heating_fuel', 'in_cooling_type', 'in_water_heater_type',
            'completed_status', 'upgrade', 'in_upgrade_name', 'weight', 'applicability'
        ]

        # 4. Geographic columns from Geo file
        geo_cols = []
        geo_file_path = os.path.join(base_folder, "geo", "spatial_tract_lookup_table_publish_v8 1.csv")
        if os.path.exists(geo_file_path):
            try:
                df_geo_head = pd.read_csv(geo_file_path, nrows=100)
                # Eliminate features with > 50% NaNs in the sample
                nan_rates = df_geo_head.isna().mean()
                geo_cols = [c for c in nan_rates[nan_rates <= 0.5].index if c != 'nhgis_county_gisjoin']
            except Exception:
                pass
        if not geo_cols:
            geo_cols = [
                'state_name', 'state_abbreviation', 'census_division_name', 'census_region_name',
                'climate_zone_building_america', 'climate_zone_ashrae_2006'
            ]

        # Reserved names to exclude from raw custom columns
        base_reserved = {'bldg_id', 'county_id', 'timestamp', 'elec_kwh'}

        # 5. ComStock raw columns (excluding core ones and base reserved)
        comstock_cols = []
        comstock_meta_dir = os.path.join(base_folder, "comstock", "metadata", "basic", "csv")
        if os.path.exists(comstock_meta_dir):
            found = False
            for root, dirs, files in os.walk(comstock_meta_dir):
                for f in files:
                    if f.endswith(".csv.gz") and "upgrade0" in f:
                        gz_path = os.path.join(root, f)
                        try:
                            df_com = load_comstock_metadata_sample(gz_path, nrows=1000)
                            nan_rates = df_com.isna().mean()
                            valid_com = nan_rates[nan_rates <= 0.5].index.tolist()
                            
                            core_raw = set(CORE_COMSTOCK_MAP.keys()) | set(CORE_COMSTOCK_MAP.values()) | base_reserved
                            comstock_cols = [c for c in valid_com if c not in core_raw]
                            found = True
                            break
                        except Exception:
                            pass
                if found:
                    break

        # 6. ResStock raw columns (excluding core ones and base reserved)
        resstock_cols = []
        resstock_meta_dir = os.path.join(base_folder, "resstock", "metadata", "by_state", "full", "parquet")
        if os.path.exists(resstock_meta_dir):
            found = False
            for root, dirs, files in os.walk(resstock_meta_dir):
                for f in files:
                    if f.endswith(".parquet") and "upgrade0" in f:
                        res_file = os.path.join(root, f)
                        try:
                            df_res = pd.read_parquet(res_file).head(1000)
                            nan_rates = df_res.isna().mean()
                            valid_res = nan_rates[nan_rates <= 0.5].index.tolist()
                            
                            core_raw = set(CORE_RESSTOCK_MAP.keys()) | set(CORE_RESSTOCK_MAP.values()) | base_reserved
                            resstock_cols = [c for c in valid_res if c not in core_raw]
                            found = True
                            break
                        except Exception:
                            pass
                if found:
                    break

        # Deduplicate and sort columns
        weather_cols = list(dict.fromkeys(weather_cols))
        temporal_cols = list(dict.fromkeys(temporal_cols))
        geo_cols = sorted(list(dict.fromkeys(geo_cols)))
        core_cols = list(dict.fromkeys(core_cols))
        comstock_cols = sorted(list(dict.fromkeys(comstock_cols)))
        resstock_cols = sorted(list(dict.fromkeys(resstock_cols)))

        return {
            'states': states,
            'features': {
                'Weather': weather_cols,
                'Temporal': temporal_cols,
                'Geographic / Climate': geo_cols,
                'Building Metadata (Core)': core_cols,
                'ComStock Metadata (Raw)': comstock_cols,
                'ResStock Metadata (Raw)': resstock_cols
            }
        }

    @staticmethod
    def resolve_feature_mapping(selected_features):
        """
        Resolves each (category, feat_name) to a unique, disambiguated output column name.
        Guarantees NO duplicate column names between temporal, weather, geo, core, and raw metadata.
        Returns:
            col_mapping: dict mapping (category, feat_name) -> unique_col_name
            cols_to_keep: ordered list of unique column names
        """
        obligatory = ['bldg_id', 'timestamp', 'elec_kwh']
        col_mapping = {}
        assigned_cols = set(obligatory)
        cols_to_keep = list(obligatory)

        # 1. Temporal features
        for feat in selected_features.get('Temporal', []):
            col_mapping[('Temporal', feat)] = feat
            if feat not in assigned_cols:
                cols_to_keep.append(feat)
                assigned_cols.add(feat)

        # 2. Weather features
        for feat in selected_features.get('Weather', []):
            col_mapping[('Weather', feat)] = feat
            if feat not in assigned_cols:
                cols_to_keep.append(feat)
                assigned_cols.add(feat)

        # 3. Geographic / Climate features
        for feat in selected_features.get('Geographic / Climate', []):
            out_name = f"geo_{feat}" if feat in assigned_cols else feat
            col_mapping[('Geographic / Climate', feat)] = out_name
            if out_name not in assigned_cols:
                cols_to_keep.append(out_name)
                assigned_cols.add(out_name)

        # 4. Building Metadata (Core)
        for feat in selected_features.get('Building Metadata (Core)', []):
            out_name = f"core_{feat}" if feat in assigned_cols else feat
            col_mapping[('Building Metadata (Core)', feat)] = out_name
            if out_name not in assigned_cols:
                cols_to_keep.append(out_name)
                assigned_cols.add(out_name)

        # 5. ComStock Metadata (Raw)
        for feat in selected_features.get('ComStock Metadata (Raw)', []):
            out_name = f"com_{feat}" if feat in assigned_cols else feat
            col_mapping[('ComStock Metadata (Raw)', feat)] = out_name
            if out_name not in assigned_cols:
                cols_to_keep.append(out_name)
                assigned_cols.add(out_name)

        # 6. ResStock Metadata (Raw)
        for feat in selected_features.get('ResStock Metadata (Raw)', []):
            # If ComStock raw also selected this exact feature without collision, they share the unified column
            if ('ComStock Metadata (Raw)', feat) in col_mapping and col_mapping[('ComStock Metadata (Raw)', feat)] == feat:
                out_name = feat
            elif feat in assigned_cols:
                out_name = f"res_{feat}"
            else:
                out_name = feat
            col_mapping[('ResStock Metadata (Raw)', feat)] = out_name
            if out_name not in assigned_cols:
                cols_to_keep.append(out_name)
                assigned_cols.add(out_name)

        return col_mapping, cols_to_keep

    @staticmethod
    def build_dataset(base_folder, states, include_com, include_res, selected_features, 
                      output_path, output_format, log_callback, progress_callback, limit_buildings=None, sample_fraction=1.0):
        """Runs the dataset building pipeline with automatic column name disambiguation."""
        log_callback("Starting Dataset Build...")
        log_callback(f"Base Folder: {base_folder}")
        log_callback(f"States Selected: {states}")
        log_callback(f"Sectors Selected: Commercial={include_com}, Residential={include_res}")
        log_callback(f"Output Path: {output_path}")

        # Check subdirectories
        comstock_meta_dir = os.path.join(base_folder, "comstock", "metadata", "basic", "csv")
        resstock_meta_dir = os.path.join(base_folder, "resstock", "metadata", "by_state", "full", "parquet")
        weather_dir = os.path.join(base_folder, "weather")
        geo_file_path = os.path.join(base_folder, "geo", "spatial_tract_lookup_table_publish_v8 1.csv")

        # Obligatory base columns
        obligatory = ['bldg_id', 'timestamp', 'elec_kwh']

        # Disambiguate all selected features and resolve target column names
        col_mapping, cols_to_keep = DatasetPipeline.resolve_feature_mapping(selected_features)

        # Append compatibility NaN columns
        for comp_col in COMPATIBILITY_COLS:
            if comp_col not in cols_to_keep:
                cols_to_keep.append(comp_col)

        # 1. Load Geo data if any Geo features selected
        geo_df = None
        geo_cols_selected = selected_features.get('Geographic / Climate', [])
        if geo_cols_selected and os.path.exists(geo_file_path):
            log_callback("Loading Geographic lookup table...")
            try:
                geo_df = pd.read_csv(geo_file_path, low_memory=False)
                # Keep only necessary columns to save memory
                geo_cols_to_load = ['nhgis_county_gisjoin'] + [c for c in geo_cols_selected if c in geo_df.columns]
                geo_df = geo_df[geo_cols_to_load].drop_duplicates(subset=['nhgis_county_gisjoin'])
                log_callback("Geo lookup table loaded successfully.")
            except Exception as e:
                log_callback(f"Warning: Failed to load Geo lookup table: {e}")

        # 2. Gather list of building timeseries files to process
        tasks = []
        for state in states:
            if include_com:
                com_dir = os.path.join(base_folder, "timeseries", state, "Commercial")
                if os.path.exists(com_dir):
                    files = [f for f in os.listdir(com_dir) if f.endswith(".parquet")]
                    if limit_buildings:
                        files = files[:limit_buildings]
                    for f in files:
                        bldg_id = int(f.split("-")[0])
                        tasks.append({
                            'state': state,
                            'sector': 'Commercial',
                            'bldg_id': bldg_id,
                            'filepath': os.path.join(com_dir, f)
                        })
            if include_res:
                res_dir = os.path.join(base_folder, "timeseries", state, "Residential")
                if os.path.exists(res_dir):
                    files = [f for f in os.listdir(res_dir) if f.endswith(".parquet")]
                    if limit_buildings:
                        files = files[:limit_buildings]
                    for f in files:
                        bldg_id = int(f.split("-")[0])
                        tasks.append({
                            'state': state,
                            'sector': 'Residential',
                            'bldg_id': bldg_id,
                            'filepath': os.path.join(res_dir, f)
                        })

        total_buildings = len(tasks)
        log_callback(f"Found {total_buildings} timeseries files to process.")
        if total_buildings == 0:
            raise ValueError("No timeseries parquet files found for the selected states and sectors.")

        # Determine which columns to load from ComStock / ResStock metadata
        comstock_load_cols = {'bldg_id'}
        resstock_load_cols = {'bldg_id'}
        
        # Load raw core features
        for clean_name, raw_name in [(v, k) for k, v in CORE_COMSTOCK_MAP.items()]:
            if ('Building Metadata (Core)', clean_name) in col_mapping:
                comstock_load_cols.add(raw_name)
        for clean_name, raw_name in [(v, k) for k, v in CORE_RESSTOCK_MAP.items()]:
            if ('Building Metadata (Core)', clean_name) in col_mapping:
                resstock_load_cols.add(raw_name)

        # Load raw custom features
        for feat in selected_features.get('ComStock Metadata (Raw)', []):
            comstock_load_cols.add(feat)
        for feat in selected_features.get('ResStock Metadata (Raw)', []):
            resstock_load_cols.add(feat)

        # 3. Load & Cache Metadata
        metadata_cache = {}
        for state in states:
            # Load Commercial (ComStock)
            if include_com:
                state_com_dir = os.path.join(comstock_meta_dir, f"state={state}")
                if os.path.exists(state_com_dir):
                    com_dfs = []
                    for county_folder in os.listdir(state_com_dir):
                        county_path = os.path.join(state_com_dir, county_folder)
                        if os.path.isdir(county_path):
                            county_id = county_folder.split("=")[1] if "=" in county_folder else county_folder
                            for f in os.listdir(county_path):
                                if f.endswith(".csv.gz") and "upgrade0" in f:
                                    gz_path = os.path.join(county_path, f)
                                    log_callback(f"Loading ComStock metadata for {state} county {county_id}...")
                                    try:
                                        # Explicitly request only needed columns to speed up load
                                        df_c = load_comstock_metadata(gz_path, cols_to_load=comstock_load_cols)
                                        df_c['county_id'] = county_id
                                        com_dfs.append(df_c)
                                    except Exception as e:
                                        log_callback(f"Error loading ComStock file {f}: {e}")
                    if com_dfs:
                        full_com_df = pd.concat(com_dfs, ignore_index=True)
                        full_com_df = full_com_df.drop_duplicates(subset=['bldg_id']).set_index('bldg_id')
                        metadata_cache[(state, 'Commercial')] = full_com_df

            # Load Residential (ResStock)
            if include_res:
                state_res_dir = os.path.join(resstock_meta_dir, f"state={state}")
                res_file = os.path.join(state_res_dir, f"{state}_upgrade0.parquet")
                if os.path.exists(res_file):
                    log_callback(f"Loading ResStock metadata for {state}...")
                    try:
                        # Load only needed columns from Parquet
                        cols_to_read = [c for c in resstock_load_cols]
                        # Ensure 'in.county' is loaded for weather joins
                        if 'in.county' not in cols_to_read:
                            cols_to_read.append('in.county')
                        
                        # Verify columns exist
                        head_parquet = pd.read_parquet(res_file).head(1)
                        cols_to_read = [c for c in cols_to_read if c in head_parquet.columns]

                        df_r = pd.read_parquet(res_file, columns=cols_to_read)
                        df_r = df_r.rename(columns={'in.county': 'county_id'})
                        df_r = df_r.drop_duplicates(subset=['bldg_id']).set_index('bldg_id')
                        metadata_cache[(state, 'Residential')] = df_r
                    except Exception as e:
                        log_callback(f"Error loading ResStock file: {e}")

        # 4. Cache weather data
        weather_cache = {}
        weather_cols_selected = selected_features.get('Weather', [])

        # 5. Process each building
        processed_dfs = []
        for i, task in enumerate(tasks):
            state = task['state']
            sector = task['sector']
            bldg_id = task['bldg_id']
            filepath = task['filepath']

            if (i+1) % 10 == 0 or i == 0 or i == total_buildings - 1:
                log_callback(f"Processing building {i+1}/{total_buildings} (ID: {bldg_id})...")
            progress_callback((i + 1) / total_buildings)

            try:
                # Read timeseries
                ts_df = pd.read_parquet(filepath)
                # Aggregate 15-min to hourly
                ts_df['timestamp'] = pd.to_datetime(ts_df['timestamp']).dt.floor('h')
                
                cons_col = 'out.electricity.total.energy_consumption'
                if cons_col not in ts_df.columns:
                    el_cols = [c for c in ts_df.columns if 'electricity.total' in c]
                    cons_col = el_cols[0] if el_cols else ts_df.columns[2]
                
                # Group by and aggregate sum
                hourly_df = ts_df.groupby(['bldg_id', 'timestamp'], as_index=False)[cons_col].sum()
                hourly_df = hourly_df.rename(columns={cons_col: 'elec_kwh'})

                # Add ONLY selected Temporal columns using col_mapping
                if ('Temporal', 'hour') in col_mapping:
                    hourly_df[col_mapping[('Temporal', 'hour')]] = hourly_df['timestamp'].dt.hour
                if ('Temporal', 'day_of_week') in col_mapping:
                    hourly_df[col_mapping[('Temporal', 'day_of_week')]] = hourly_df['timestamp'].dt.dayofweek
                if ('Temporal', 'month') in col_mapping:
                    hourly_df[col_mapping[('Temporal', 'month')]] = hourly_df['timestamp'].dt.month
                if ('Temporal', 'is_weekend') in col_mapping:
                    hourly_df[col_mapping[('Temporal', 'is_weekend')]] = hourly_df['timestamp'].dt.dayofweek.isin([5, 6]).astype(int)
                if ('Temporal', 'day_of_month') in col_mapping:
                    hourly_df[col_mapping[('Temporal', 'day_of_month')]] = hourly_df['timestamp'].dt.day

                # Retrieve metadata row
                meta_df = metadata_cache.get((state, sector))
                meta_row = None
                county_id = None
                if meta_df is not None and bldg_id in meta_df.index:
                    meta_row = meta_df.loc[bldg_id]
                    county_id = meta_row.get('county_id')

                # Join weather data using .map to avoid duplicate column suffixes (_x, _y)
                if county_id and weather_cols_selected:
                    if county_id not in weather_cache:
                        w_file = os.path.join(weather_dir, f"{county_id}_2018.csv")
                        if os.path.exists(w_file):
                            try:
                                w_df = pd.read_csv(w_file)
                                w_df['date_time'] = pd.to_datetime(w_df['date_time'])
                                w_df = clean_weather_columns(w_df)
                                w_cols = ['date_time'] + [c for c in weather_cols_selected if c in w_df.columns]
                                weather_cache[county_id] = w_df[w_cols].set_index('date_time')
                            except Exception as e:
                                log_callback(f"Warning: Failed to load weather for county {county_id}: {e}")
                                weather_cache[county_id] = None
                        else:
                            weather_cache[county_id] = None

                    w_df = weather_cache.get(county_id)
                    if w_df is not None:
                        for w_feat in weather_cols_selected:
                            out_col = col_mapping.get(('Weather', w_feat), w_feat)
                            if w_feat in w_df.columns:
                                hourly_df[out_col] = hourly_df['timestamp'].map(w_df[w_feat])
                            else:
                                hourly_df[out_col] = np.nan
                    else:
                        for w_feat in weather_cols_selected:
                            out_col = col_mapping.get(('Weather', w_feat), w_feat)
                            hourly_df[out_col] = np.nan
                else:
                    for w_feat in weather_cols_selected:
                        out_col = col_mapping.get(('Weather', w_feat), w_feat)
                        hourly_df[out_col] = np.nan

                # Assign Metadata features using resolved column mapping
                row_data = {}
                if meta_row is not None:
                    # 1. Fill core metadata features
                    core_map = CORE_COMSTOCK_MAP if sector == 'Commercial' else CORE_RESSTOCK_MAP
                    for core_clean_name, raw_name in [(v, k) for k, v in core_map.items()]:
                        if ('Building Metadata (Core)', core_clean_name) in col_mapping:
                            out_col = col_mapping[('Building Metadata (Core)', core_clean_name)]
                            if raw_name in meta_row:
                                row_data[out_col] = meta_row[raw_name]
                            elif core_clean_name == 'in_sector':
                                row_data[out_col] = sector
                            else:
                                row_data[out_col] = np.nan

                    # 2. Fill raw ComStock columns
                    if sector == 'Commercial':
                        for feat in selected_features.get('ComStock Metadata (Raw)', []):
                            out_col = col_mapping[('ComStock Metadata (Raw)', feat)]
                            row_data[out_col] = meta_row[feat] if feat in meta_row else np.nan
                    else:
                        for feat in selected_features.get('ComStock Metadata (Raw)', []):
                            out_col = col_mapping[('ComStock Metadata (Raw)', feat)]
                            if out_col not in row_data:
                                row_data[out_col] = np.nan

                    # 3. Fill raw ResStock columns
                    if sector == 'Residential':
                        for feat in selected_features.get('ResStock Metadata (Raw)', []):
                            out_col = col_mapping[('ResStock Metadata (Raw)', feat)]
                            row_data[out_col] = meta_row[feat] if feat in meta_row else np.nan
                    else:
                        for feat in selected_features.get('ResStock Metadata (Raw)', []):
                            out_col = col_mapping[('ResStock Metadata (Raw)', feat)]
                            if out_col not in row_data:
                                row_data[out_col] = np.nan

                    # 4. Fill Geographic columns
                    for feat in selected_features.get('Geographic / Climate', []):
                        out_col = col_mapping[('Geographic / Climate', feat)]
                        if geo_df is not None and county_id:
                            county_geo = geo_df[geo_df['nhgis_county_gisjoin'] == county_id]
                            if not county_geo.empty and feat in county_geo.columns:
                                row_data[out_col] = county_geo.iloc[0][feat]
                            else:
                                row_data[out_col] = np.nan
                        else:
                            row_data[out_col] = np.nan
                else:
                    # Fallback empty metadata for all metadata columns in cols_to_keep
                    for out_col in cols_to_keep:
                        if out_col not in obligatory and out_col not in hourly_df.columns:
                            row_data[out_col] = sector if out_col in ['in_sector', 'core_in_sector'] else np.nan

                # Write dictionary back to DataFrame safely without creating duplicate columns
                if row_data:
                    non_existing_keys = {k: [v]*len(hourly_df) for k, v in row_data.items() if k not in hourly_df.columns}
                    if non_existing_keys:
                        new_cols_df = pd.DataFrame(non_existing_keys, index=hourly_df.index)
                        hourly_df = pd.concat([hourly_df, new_cols_df], axis=1)
                    for k, v in row_data.items():
                        if k in hourly_df.columns and k not in obligatory:
                            hourly_df[k] = v

                # Append compatibility NaN columns
                for comp_col in COMPATIBILITY_COLS:
                    if comp_col not in hourly_df.columns:
                        hourly_df[comp_col] = np.nan

                # Optional sampling to save memory
                if sample_fraction < 1.0 and len(hourly_df) > 0:
                    sample_n = max(1, int(len(hourly_df) * sample_fraction))
                    hourly_df = hourly_df.sample(n=sample_n, random_state=42)

                processed_dfs.append(hourly_df)
            except Exception as e:
                log_callback(f"Error processing building {bldg_id} (file: {filepath}): {e}")

        if not processed_dfs:
            raise RuntimeError("No building timeseries datasets were successfully processed.")

        # 6. Concatenate
        log_callback("Concatenating all building datasets...")
        final_df = pd.concat(processed_dfs, ignore_index=True)

        # 7. Select final columns in order
        final_cols = []
        for col in cols_to_keep:
            if col in final_df.columns:
                final_cols.append(col)
            else:
                final_df[col] = np.nan
                final_cols.append(col)

        # Deduplicate final column list and DataFrame columns
        final_cols = list(dict.fromkeys(final_cols))
        final_df = final_df[final_cols]

        if final_df.columns.duplicated().any():
            final_df = final_df.loc[:, ~final_df.columns.duplicated()]

        # 8. Save
        if output_path:
            os.makedirs(os.path.dirname(output_path), exist_ok=True)
            log_callback(f"Saving merged dataset of shape {final_df.shape} to {output_path}...")
            if output_format.lower() == 'parquet':
                final_df.to_parquet(output_path, index=False)
            else:
                final_df.to_csv(output_path, index=False)

            log_callback(f"Successfully generated dataset at: {output_path}!")
        return final_df

class AttackInjector:
    TYPE_1B = 'Type 1B: Multiplicative inflation'

    @staticmethod
    def _previous_day_mean(orig, t_s, fallback):
        """Causal mean of the original hourly values of the 24 hours preceding t_s.
        The fallback (whole series mean) is used only when no history exists yet."""
        if t_s > 0:
            m = orig[max(0, t_s - 24):t_s].mean()
            if m > 0:
                return m
        return fallback

    @staticmethod
    def _attacked_window(attack_type, orig, t_s, t_e, hours, params):
        """Returns the attacked values for orig[t_s:t_e], or None if the window stays unchanged.
        All attacks are computed from the ORIGINAL consumption of the consumer."""
        normal = orig[t_s:t_e]
        series_mean = orig.mean()
        prev_mean = AttackInjector._previous_day_mean(orig, t_s, series_mean)

        if attack_type == 'Type 1A: Multiplicative reduction':
            return normal * params.get('ratio', 0.85)
        if attack_type == AttackInjector.TYPE_1B:
            return normal * params.get('ratio', 1.2)
        if attack_type == 'Type 2: Threshold capping':
            theta = np.percentile(orig, params.get('percentile', 80))
            return np.minimum(normal, theta)
        if attack_type == 'Type 3: Constant subtraction':
            s = params.get('kwh', 1.5)
            if series_mean < 5.0:                      # low load consumers
                s = min(s, 0.20 * prev_mean)
            return np.maximum(0.0, normal - s)
        if attack_type == 'Type 4: Time-varying reduction':
            gamma = params.get('base', 0.175) + params.get('amp', 0.075) * np.sin(2 * np.pi * hours[t_s:t_e] / 24.0)
            return normal * (1.0 - gamma)
        if attack_type == 'Type 5: Scaled-average replacement':
            a_min = params.get('alpha_min', 0.74)
            a_max = params.get('alpha_max', 1.0)
            mid, amp = (a_max + a_min) / 2.0, (a_max - a_min) / 2.0
            alpha_t = np.clip(mid + amp * np.sin(2 * np.pi * hours[t_s:t_e] / 24.0 - np.pi / 4.0), a_min, a_max)
            return alpha_t * prev_mean
        if attack_type == 'Type 6: Zero-injection window':
            return np.zeros_like(normal)
        if attack_type == 'Type 7: Mean-consumption injection':
            return np.full_like(normal, prev_mean)
        if attack_type == 'Type 8: Time-reversal / replay':
            # second half of the window replaced by the reversed sequence of its first half
            n = len(normal)
            m = n // 2
            if m == 0:
                return None
            out = normal.copy()
            out[n - m:] = normal[:m][::-1]
            return out
        return None

    @staticmethod
    def apply_attacks(input_file, attacked_pct, min_period, max_period, frequency, selected_attacks,
                      attack_params, log_callback, progress_callback, type1b_mode='mode1'):
        """Applies fraud injection algorithms to the dataset.

        type1b_mode controls how Type 1B (inflation) events are allocated:
          'mode1': restricted cohort (same consumers as the other attacks)
          'mode2': population wide, fixed budget (same number of Type 1B events as mode1)
          'mode3': population wide, mode1 per consumer frequency applied to every consumer
        The other attack formulations are identical in the three modes.
        """
        log_callback("Starting Attack Injection Pipeline...")
        log_callback(f"Input File: {input_file}")
        log_callback(f"Attacked Consumers: {attacked_pct}%")
        log_callback(f"Attack Duration Range: [{min_period}, {max_period}] hours")
        log_callback(f"Attack Frequency: {frequency}")
        log_callback(f"Selected Attacks: {[t for t, a in selected_attacks.items() if a]}")
        log_callback(f"Type 1B injection mode: {type1b_mode}")

        # 1. Read input dataset
        log_callback("Reading dataset...")
        if input_file.endswith(".parquet"):
            df = pd.read_parquet(input_file)
        else:
            df = pd.read_csv(input_file, low_memory=False)
        df['timestamp'] = pd.to_datetime(df['timestamp'])

        # Guarantee unique column names
        if df.columns.duplicated().any():
            df = df.loc[:, ~df.columns.duplicated()]

        log_callback(f"Dataset shape: {df.shape}")

        min_period = max(1, int(min_period))
        max_period = max(min_period, int(max_period))

        bldg_ids = df['bldg_id'].unique()
        num_buildings = len(bldg_ids)
        num_attacked = int(round((attacked_pct / 100.0) * num_buildings))
        if attacked_pct > 0:
            num_attacked = max(1, num_attacked)
        log_callback(f"Selecting {num_attacked} out of {num_buildings} consumers for attack injection.")

        np.random.seed(42)  # For reproducibility
        attacked_set = set(np.random.choice(bldg_ids, size=num_attacked, replace=False))

        # Block size = period in which each attacked consumer receives one attack episode
        if frequency == 'Daily':
            block_size = 24
        elif frequency == 'Weekly':
            block_size = 168
        else:  # Monthly
            block_size = 730

        active_attacks = [t for t, active in selected_attacks.items() if active]
        k = len(active_attacks)
        defer_1b = (AttackInjector.TYPE_1B in active_attacks) and type1b_mode in ('mode2', 'mode3')
        n_1b_budget = 0  # number of Type 1B events drawn for the cohort (mode1 budget)

        chunks = []
        for idx, bldg_id in enumerate(bldg_ids):
            if (idx + 1) % 10 == 0 or idx == 0 or idx == num_buildings - 1:
                log_callback(f"Injecting attacks into building {idx+1}/{num_buildings} (ID: {bldg_id})...")
            progress_callback(0.8 * (idx + 1) / num_buildings)

            bldg_df = df[df['bldg_id'] == bldg_id].sort_values('timestamp').reset_index(drop=True)
            n_rows = len(bldg_df)
            orig = bldg_df['elec_kwh'].to_numpy(dtype=float).copy()
            chunk = {
                'df': bldg_df,
                'n': n_rows,
                'orig': orig,
                'elec': orig.copy(),
                'hours': bldg_df['timestamp'].dt.hour.to_numpy(),
                'label': np.full(n_rows, 'normal', dtype=object),
                'ftype': np.full(n_rows, 'none', dtype=object),
            }
            chunks.append(chunk)

            if n_rows > 0 and bldg_id in attacked_set and k > 0:
                num_blocks = int(np.ceil(n_rows / block_size))
                for b in range(num_blocks):
                    attack_type = np.random.choice(active_attacks)
                    block_start = b * block_size
                    block_end = min((b + 1) * block_size, n_rows)
                    t_s = np.random.randint(block_start, block_end)
                    duration = np.random.randint(min_period, max_period + 1)
                    t_e = min(t_s + duration, n_rows)

                    if attack_type == AttackInjector.TYPE_1B:
                        n_1b_budget += 1
                        if defer_1b:
                            continue  # reallocated below according to the selected mode

                    attacked = AttackInjector._attacked_window(
                        attack_type, orig, t_s, t_e, chunk['hours'], attack_params.get(attack_type, {}))
                    if attacked is None:
                        continue
                    chunk['elec'][t_s:t_e] = attacked
                    chunk['label'][t_s:t_e] = 'fraud'
                    chunk['ftype'][t_s:t_e] = attack_type

        # Population wide allocation of Type 1B events (modes 2 and 3)
        if defer_1b:
            rs = np.random.RandomState(43)
            all_blocks = [(ci, b) for ci, c in enumerate(chunks)
                          for b in range(int(np.ceil(c['n'] / block_size)))]
            if type1b_mode == 'mode2':
                n_events = min(n_1b_budget, len(all_blocks))
                picked = rs.choice(len(all_blocks), size=n_events, replace=False)
                chosen = [all_blocks[i] for i in picked]
            else:  # mode3
                draws = rs.random_sample(len(all_blocks))
                chosen = [blk for blk, d in zip(all_blocks, draws) if d < 1.0 / k]
            log_callback(f"Type 1B events: {len(chosen)} (mode 1 budget: {n_1b_budget}).")

            params_1b = attack_params.get(AttackInjector.TYPE_1B, {})
            for ci, b in chosen:
                c = chunks[ci]
                block_start = b * block_size
                block_end = min((b + 1) * block_size, c['n'])
                t_s = rs.randint(block_start, block_end)
                t_e = min(t_s + rs.randint(min_period, max_period + 1), c['n'])
                rows = np.arange(t_s, t_e)
                rows = rows[c['label'][rows] == 'normal']  # never overwrite other attacks
                if len(rows) == 0:
                    continue
                c['elec'][rows] = c['orig'][rows] * params_1b.get('ratio', 1.2)
                c['label'][rows] = 'fraud'
                c['ftype'][rows] = AttackInjector.TYPE_1B
        else:
            log_callback(f"Type 1B events: {n_1b_budget}.")

        log_callback("Combining attacked datasets...")
        processed_chunks = []
        for c in chunks:
            out = c['df']
            out['elec_kwh'] = c['elec']
            out['label'] = c['label']
            out['fraud_type'] = c['ftype']
            processed_chunks.append(out)
        progress_callback(0.9)
        attacked_df = pd.concat(processed_chunks, ignore_index=True)

        out_dir = os.path.dirname(input_file)
        out_file = os.path.join(out_dir, "final_dataset_with_attacks.csv")
        log_callback(f"Saving attacked dataset of shape {attacked_df.shape} to {out_file}...")
        attacked_df.to_csv(out_file, index=False)
        progress_callback(1.0)
        log_callback(f"Success! Attacked dataset generated at: {out_file}")
        return out_file

# -------------------------------------------------------------
# TKINTER GRAPHICAL USER INTERFACE
# -------------------------------------------------------------
class OEDIDatasetGUI:
    def __init__(self, root):
        self.root = root
        self.root.title("OEDI Advanced Dataset Builder & Fraud Injection System")
        self.root.geometry("1100x800")
        self.root.configure(bg="#2b2b2b")

        self.setup_styles()

        self.workspace_scan = None
        self.base_folder = tk.StringVar(value=r".\original data")
        self.output_folder = tk.StringVar(value=r".\original data\final")
        self.search_var = tk.StringVar()

        self.create_widgets()
        self.refresh_workspace_scan()

        # Link search bar trace
        self.search_var.trace_add("write", self.filter_features)

    def setup_styles(self):
        style = ttk.Style()
        style.theme_use('clam')
        
        bg = "#2b2b2b"
        fg = "#ffffff"
        accent = "#007acc"
        accent_hover = "#005999"
        frame_bg = "#3c3f41"
        text_bg = "#232525"
        
        style.configure('.', background=bg, foreground=fg, font=('Segoe UI', 10))
        style.configure('TFrame', background=bg)
        style.configure('Labelframe', background=bg, foreground=fg, bordercolor=frame_bg, borderwidth=1)
        style.configure('Labelframe.Label', background=bg, foreground=fg, font=('Segoe UI', 10, 'bold'))
        style.configure('TLabel', background=bg, foreground=fg)
        
        style.configure('TButton', background=accent, foreground=fg, borderwidth=0, font=('Segoe UI', 10, 'bold'), padding=6)
        style.map('TButton', background=[('active', accent_hover)])
        
        style.configure('TEntry', fieldbackground=text_bg, foreground=fg, insertcolor=fg, padding=4)
        style.configure('TNotebook', background=bg, tabmargins=[2, 5, 2, 0])
        style.configure('TNotebook.Tab', background=frame_bg, foreground=fg, padding=[12, 6], font=('Segoe UI', 10, 'bold'))
        style.map('TNotebook.Tab', background=[('selected', accent)])
        
        style.configure('Horizontal.TProgressbar', background=accent, troughcolor=text_bg, borderwidth=0)
        style.configure('TCheckbutton', background=bg, foreground=fg)
        style.map('TCheckbutton', background=[('active', bg)])
        style.configure('TRadiobutton', background=bg, foreground=fg)
        style.map('TRadiobutton', background=[('active', bg)])

    def create_widgets(self):
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill='both', expand=True, padx=10, pady=10)

        self.tab_builder = ttk.Frame(self.notebook)
        self.tab_attack = ttk.Frame(self.notebook)
        self.tab_report = ttk.Frame(self.notebook)

        self.notebook.add(self.tab_builder, text="1. Dataset Builder")
        self.notebook.add(self.tab_attack, text="2. Attack Injection")
        self.notebook.add(self.tab_report, text="3. Stats Report")

        self.build_tab_builder()
        self.build_tab_attack()
        self.build_tab_report()

    def build_tab_builder(self):
        left_frame = ttk.Frame(self.tab_builder)
        left_frame.pack(side='left', fill='both', expand=True, padx=10, pady=10)
        
        right_frame = ttk.Frame(self.tab_builder)
        right_frame.pack(side='right', fill='both', expand=True, padx=10, pady=10)

        # Left Column: Paths and Scope Settings
        path_frame = ttk.LabelFrame(left_frame, text="Data Sources & Folders")
        path_frame.pack(fill='x', padx=5, pady=5)

        ttk.Label(path_frame, text="Base Data Folder:").grid(row=0, column=0, sticky='w', padx=5, pady=2)
        ttk.Entry(path_frame, textvariable=self.base_folder, width=35).grid(row=0, column=1, padx=5, pady=2)
        ttk.Button(path_frame, text="Browse...", command=lambda: self.browse_dir(self.base_folder)).grid(row=0, column=2, padx=5, pady=2)

        ttk.Label(path_frame, text="Output Folder:").grid(row=1, column=0, sticky='w', padx=5, pady=2)
        ttk.Entry(path_frame, textvariable=self.output_folder, width=35).grid(row=1, column=1, padx=5, pady=2)
        ttk.Button(path_frame, text="Browse...", command=lambda: self.browse_dir(self.output_folder)).grid(row=1, column=2, padx=5, pady=2)

        scope_frame = ttk.LabelFrame(left_frame, text="Building Scope Selection")
        scope_frame.pack(fill='x', padx=5, pady=5)

        self.include_com_var = tk.BooleanVar(value=True)
        self.include_res_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(scope_frame, text="Commercial Buildings (ComStock)", variable=self.include_com_var).grid(row=0, column=0, columnspan=2, sticky='w', padx=5, pady=2)
        ttk.Checkbutton(scope_frame, text="Residential Buildings (ResStock)", variable=self.include_res_var).grid(row=1, column=0, columnspan=2, sticky='w', padx=5, pady=2)

        ttk.Label(scope_frame, text="Select States:").grid(row=2, column=0, sticky='w', padx=5, pady=5)
        self.states_frame = ttk.Frame(scope_frame)
        self.states_frame.grid(row=3, column=0, columnspan=3, sticky='w', padx=15, pady=2)
        self.state_vars = {}

        format_frame = ttk.LabelFrame(left_frame, text="Output Format")
        format_frame.pack(fill='x', padx=5, pady=5)
        self.out_format_var = tk.StringVar(value="parquet")
        ttk.Radiobutton(format_frame, text="Parquet (Recommended)", variable=self.out_format_var, value="parquet").pack(side='left', padx=15, pady=5)
        ttk.Radiobutton(format_frame, text="CSV", variable=self.out_format_var, value="csv").pack(side='left', padx=15, pady=5)

        ttk.Button(left_frame, text="Scan & Reload Available Features", command=self.refresh_workspace_scan).pack(fill='x', padx=5, pady=5)

        self.btn_generate = ttk.Button(left_frame, text="Prepare Unified Dataset", command=self.start_generation_thread)
        self.btn_generate.pack(fill='x', padx=5, pady=10)

        progress_frame = ttk.LabelFrame(left_frame, text="Execution Status")
        progress_frame.pack(fill='both', expand=True, padx=5, pady=5)
        
        self.progress_lbl_builder = ttk.Label(progress_frame, text="Status: Ready")
        self.progress_lbl_builder.pack(anchor='w', padx=5, pady=2)
        
        self.progress_bar_builder = ttk.Progressbar(progress_frame, orient="horizontal", mode="determinate")
        self.progress_bar_builder.pack(fill='x', padx=5, pady=5)

        self.console_builder = ScrolledText(progress_frame, bg="#232525", fg="#a9b7c6", font=('Consolas', 9), height=10)
        self.console_builder.pack(fill='both', expand=True, padx=5, pady=5)

        # Right Column: Feature Selection (with Search & Dynamic groups)
        feat_frame = ttk.LabelFrame(right_frame, text="Features Selection")
        feat_frame.pack(fill='both', expand=True, padx=5, pady=5)

        # Search Bar
        search_frame = ttk.Frame(feat_frame)
        search_frame.pack(fill='x', padx=5, pady=5)
        ttk.Label(search_frame, text="Search/Filter:").pack(side='left', padx=2)
        ttk.Entry(search_frame, textvariable=self.search_var, width=35).pack(side='left', fill='x', expand=True, padx=5)

        # Scrollable Canvas
        self.features_canvas = tk.Canvas(feat_frame, bg="#2b2b2b", highlightthickness=0)
        self.features_scrollbar = ttk.Scrollbar(feat_frame, orient="vertical", command=self.features_canvas.yview)
        self.scrollable_features_frame = ttk.Frame(self.features_canvas)

        self.scrollable_features_frame.bind(
            "<Configure>",
            lambda e: self.features_canvas.configure(scrollregion=self.features_canvas.bbox("all"))
        )
        self.features_canvas.create_window((0, 0), window=self.scrollable_features_frame, anchor="nw")
        self.features_canvas.configure(yscrollcommand=self.features_scrollbar.set)

        self.features_canvas.pack(side="left", fill="both", expand=True)
        self.features_scrollbar.pack(side="right", fill="y")

        self.feature_checkboxes = {}
        self.category_frames = {}

    def draw_features_checkboxes(self, scan_data):
        """Draws all checkboxes dynamically based on scanning results."""
        # Clear existing ones
        for widget in self.scrollable_features_frame.winfo_children():
            widget.destroy()
        self.feature_checkboxes.clear()
        self.category_frames.clear()

        for category, features in scan_data['features'].items():
            if not features:
                continue

            cat_frame = ttk.LabelFrame(self.scrollable_features_frame, text=f"{category} ({len(features)} features)")
            cat_frame.pack(fill='x', padx=5, pady=5)
            self.category_frames[category] = cat_frame

            self.feature_checkboxes[category] = []
            
            # Select all button
            sel_all_var = tk.BooleanVar(value=True)
            self.create_select_all_header(cat_frame, sel_all_var, category)

            # Draw checkboxes (default checked to capture all valid columns)
            seen_in_cat = set()
            for feat in features:
                # Make sure obligatory columns, compatibility columns, and duplicates are skipped dynamically
                if feat in ['bldg_id', 'timestamp', 'elec_kwh'] + COMPATIBILITY_COLS or feat in seen_in_cat:
                    continue
                seen_in_cat.add(feat)
                var = tk.BooleanVar(value=True)
                chk = ttk.Checkbutton(cat_frame, text=feat, variable=var)
                chk.pack(anchor='w', padx=15, pady=1)
                self.feature_checkboxes[category].append((feat, var, chk))

    def create_select_all_header(self, parent, var, category):
        def toggle_all():
            for feat, f_var, chk in self.feature_checkboxes[category]:
                # Toggle only visible ones
                if chk.winfo_manager() != "":
                    f_var.set(var.get())
        
        cb = ttk.Checkbutton(parent, text="Select/Deselect All Visible", variable=var, command=toggle_all, style='TCheckbutton')
        cb.pack(anchor='w', padx=5, pady=2)

    def filter_features(self, *args):
        """Filters the checkboxes dynamically based on text typed in search entry."""
        query = self.search_var.get().lower().strip()
        for category, list_of_tuples in self.feature_checkboxes.items():
            visible_count = 0
            for feat, var, chk in list_of_tuples:
                if not query or query in feat.lower():
                    chk.pack(anchor='w', padx=15, pady=1)
                    visible_count += 1
                else:
                    chk.pack_forget()
            
            # Hide empty category boxes
            cat_frame = self.category_frames.get(category)
            if cat_frame:
                if query and visible_count == 0:
                    cat_frame.pack_forget()
                else:
                    cat_frame.pack(fill='x', padx=5, pady=5)

    def refresh_workspace_scan(self):
        self.log_builder("Scanning workspace columns and files...")
        try:
            self.workspace_scan = DatasetPipeline.scan_workspace(self.base_folder.get())
            
            # States checkboxes
            for widget in self.states_frame.winfo_children():
                widget.destroy()
            self.state_vars.clear()
            for state in self.workspace_scan['states']:
                var = tk.BooleanVar(value=True)
                self.state_vars[state] = var
                ttk.Checkbutton(self.states_frame, text=state, variable=var).pack(side='left', padx=10, pady=2)
                
            # Draw features checkboxes
            self.draw_features_checkboxes(self.workspace_scan)
            self.log_builder(f"Scan complete. Detected states: {self.workspace_scan['states']}.")
            self.log_builder("Available metadata and weather features dynamically loaded.")
        except Exception as e:
            self.log_builder(f"Error scanning workspace: {e}")

    # -------------------------------------------------------------
    # TAB 2: ATTACK WIDGETS
    # -------------------------------------------------------------
    def build_tab_attack(self):
        left_frame = ttk.Frame(self.tab_attack)
        left_frame.pack(side='left', fill='both', expand=True, padx=10, pady=10)
        
        right_frame = ttk.Frame(self.tab_attack)
        right_frame.pack(side='right', fill='both', expand=True, padx=10, pady=10)

        input_frame = ttk.LabelFrame(left_frame, text="Source Dataset")
        input_frame.pack(fill='x', padx=5, pady=5)

        self.attack_input_file = tk.StringVar(value=r".\original data\final\final_dataset.parquet")
        ttk.Label(input_frame, text="Input File (Parquet/CSV):").grid(row=0, column=0, sticky='w', padx=5, pady=2)
        ttk.Entry(input_frame, textvariable=self.attack_input_file, width=35).grid(row=0, column=1, padx=5, pady=2)
        ttk.Button(input_frame, text="Browse...", command=lambda: self.browse_file(self.attack_input_file)).grid(row=0, column=2, padx=5, pady=2)

        param_frame = ttk.LabelFrame(left_frame, text="Attack Dimensions")
        param_frame.pack(fill='x', padx=5, pady=5)

        # Attacked pct
        ttk.Label(param_frame, text="% of consumers to attack:").grid(row=0, column=0, sticky='w', padx=5, pady=5)
        self.attack_pct_var = tk.DoubleVar(value=10.0)
        self.attack_pct_scale = ttk.Scale(param_frame, from_=0, to=100, variable=self.attack_pct_var, orient='horizontal')
        self.attack_pct_scale.grid(row=0, column=1, padx=5, pady=5, sticky='we')
        self.attack_pct_lbl = ttk.Label(param_frame, text="10.0 %")
        self.attack_pct_lbl.grid(row=0, column=2, padx=5, pady=5)
        
        def update_pct_lbl(*args):
            self.attack_pct_lbl.config(text=f"{self.attack_pct_var.get():.1f} %")
        self.attack_pct_var.trace_add("write", update_pct_lbl)

        # Min/Max Period
        ttk.Label(param_frame, text="Min continuous duration (hours):").grid(row=1, column=0, sticky='w', padx=5, pady=5)
        self.min_period_var = tk.IntVar(value=1)
        ttk.Entry(param_frame, textvariable=self.min_period_var, width=10).grid(row=1, column=1, sticky='w', padx=5, pady=5)

        ttk.Label(param_frame, text="Max continuous duration (hours):").grid(row=2, column=0, sticky='w', padx=5, pady=5)
        self.max_period_var = tk.IntVar(value=12)
        ttk.Entry(param_frame, textvariable=self.max_period_var, width=10).grid(row=2, column=1, sticky='w', padx=5, pady=5)

        # Frequency
        ttk.Label(param_frame, text="Attack frequency cycle:").grid(row=3, column=0, sticky='w', padx=5, pady=5)
        self.freq_var = tk.StringVar(value="Daily")
        freq_menu = ttk.Combobox(param_frame, textvariable=self.freq_var, values=["Daily", "Weekly", "Monthly"], state="readonly", width=12)
        freq_menu.grid(row=3, column=1, sticky='w', padx=5, pady=5)

        # Type 1B injection mode (cohort versus population wide allocation)
        ttk.Label(param_frame, text="Type 1B injection mode:").grid(row=4, column=0, sticky='w', padx=5, pady=5)
        self.mode_var = tk.StringVar(value="Mode 1: restricted cohort")
        mode_menu = ttk.Combobox(param_frame, textvariable=self.mode_var, state="readonly", width=38,
                                 values=["Mode 1: restricted cohort",
                                         "Mode 2: population wide, fixed budget",
                                         "Mode 3: population wide, same frequency"])
        mode_menu.grid(row=4, column=1, columnspan=2, sticky='w', padx=5, pady=5)

        self.btn_apply_attacks = ttk.Button(left_frame, text="Apply Fraud Attacks", command=self.start_attack_thread)
        self.btn_apply_attacks.pack(fill='x', padx=5, pady=10)

        progress_frame = ttk.LabelFrame(left_frame, text="Execution Status")
        progress_frame.pack(fill='both', expand=True, padx=5, pady=5)

        self.progress_lbl_attack = ttk.Label(progress_frame, text="Status: Ready")
        self.progress_lbl_attack.pack(anchor='w', padx=5, pady=2)
        
        self.progress_bar_attack = ttk.Progressbar(progress_frame, orient="horizontal", mode="determinate")
        self.progress_bar_attack.pack(fill='x', padx=5, pady=5)

        self.console_attack = ScrolledText(progress_frame, bg="#232525", fg="#a9b7c6", font=('Consolas', 9), height=10)
        self.console_attack.pack(fill='both', expand=True, padx=5, pady=5)

        # Right Column: Attack Types Configuration
        types_frame = ttk.LabelFrame(right_frame, text="Fraud Model Injections")
        types_frame.pack(fill='both', expand=True, padx=5, pady=5)

        canvas_att = tk.Canvas(types_frame, bg="#2b2b2b", highlightthickness=0)
        scrollbar_att = ttk.Scrollbar(types_frame, orient="vertical", command=canvas_att.yview)
        scrollable_frame_att = ttk.Frame(canvas_att)

        scrollable_frame_att.bind(
            "<Configure>",
            lambda e: canvas_att.configure(scrollregion=canvas_att.bbox("all"))
        )
        canvas_att.create_window((0, 0), window=scrollable_frame_att, anchor="nw")
        canvas_att.configure(yscrollcommand=scrollbar_att.set)

        canvas_att.pack(side="left", fill="both", expand=True)
        scrollbar_att.pack(side="right", fill="y")

        self.attack_selection = {}

        # 1. Type 1A: Multiplicative reduction
        t1a_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t1a_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 1A: Multiplicative reduction'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t1a_frame, text="Type 1A: Multiplicative reduction", variable=self.attack_selection['Type 1A: Multiplicative reduction']).grid(row=0, column=0, sticky='w')
        ttk.Label(t1a_frame, text="Ratio (alpha < 1):").grid(row=1, column=0, sticky='e', padx=15)
        self.t1a_ratio_var = tk.DoubleVar(value=0.85)
        ttk.Entry(t1a_frame, textvariable=self.t1a_ratio_var, width=8).grid(row=1, column=1, sticky='w')

        # 2. Type 1B: Multiplicative inflation
        t1b_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t1b_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 1B: Multiplicative inflation'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t1b_frame, text="Type 1B: Multiplicative inflation", variable=self.attack_selection['Type 1B: Multiplicative inflation']).grid(row=0, column=0, sticky='w')
        ttk.Label(t1b_frame, text="Ratio (alpha > 1):").grid(row=1, column=0, sticky='e', padx=15)
        self.t1b_ratio_var = tk.DoubleVar(value=1.2)
        ttk.Entry(t1b_frame, textvariable=self.t1b_ratio_var, width=8).grid(row=1, column=1, sticky='w')

        # 2. Type 2
        t2_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t2_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 2: Threshold capping'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t2_frame, text="Type 2: Threshold capping", variable=self.attack_selection['Type 2: Threshold capping']).grid(row=0, column=0, sticky='w')
        ttk.Label(t2_frame, text="Percentile:").grid(row=1, column=0, sticky='e', padx=15)
        self.t2_pct_var = tk.IntVar(value=80)
        ttk.Entry(t2_frame, textvariable=self.t2_pct_var, width=8).grid(row=1, column=1, sticky='w')

        # 3. Type 3
        t3_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t3_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 3: Constant subtraction'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t3_frame, text="Type 3: Constant subtraction", variable=self.attack_selection['Type 3: Constant subtraction']).grid(row=0, column=0, sticky='w')
        ttk.Label(t3_frame, text="Subtract (kWh):").grid(row=1, column=0, sticky='e', padx=15)
        self.t3_kwh_var = tk.DoubleVar(value=1.5)
        ttk.Entry(t3_frame, textvariable=self.t3_kwh_var, width=8).grid(row=1, column=1, sticky='w')

        # 4. Type 4
        t4_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t4_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 4: Time-varying reduction'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t4_frame, text="Type 4: Time-varying reduction", variable=self.attack_selection['Type 4: Time-varying reduction']).grid(row=0, column=0, columnspan=4, sticky='w')
        ttk.Label(t4_frame, text="Base factor:").grid(row=1, column=0, sticky='e', padx=10)
        self.t4_base_var = tk.DoubleVar(value=0.175)
        ttk.Entry(t4_frame, textvariable=self.t4_base_var, width=6).grid(row=1, column=1, sticky='w')
        ttk.Label(t4_frame, text="Amp factor:").grid(row=1, column=2, sticky='e', padx=10)
        self.t4_amp_var = tk.DoubleVar(value=0.075)
        ttk.Entry(t4_frame, textvariable=self.t4_amp_var, width=6).grid(row=1, column=3, sticky='w')
        ttk.Label(t4_frame, text="(Diurnal reduction between 10% and 25%)", font=('Segoe UI', 8, 'italic')).grid(row=2, column=0, columnspan=4, sticky='w', padx=15)

        # 5. Type 5
        t5_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t5_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 5: Scaled-average replacement'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t5_frame, text="Type 5: Scaled-average replacement", variable=self.attack_selection['Type 5: Scaled-average replacement']).grid(row=0, column=0, columnspan=4, sticky='w')
        ttk.Label(t5_frame, text="Alpha Min:").grid(row=1, column=0, sticky='e', padx=10)
        self.t5_alpha_min_var = tk.DoubleVar(value=0.74)
        ttk.Entry(t5_frame, textvariable=self.t5_alpha_min_var, width=6).grid(row=1, column=1, sticky='w')
        ttk.Label(t5_frame, text="Alpha Max:").grid(row=1, column=2, sticky='e', padx=10)
        self.t5_alpha_max_var = tk.DoubleVar(value=1.0)
        ttk.Entry(t5_frame, textvariable=self.t5_alpha_max_var, width=6).grid(row=1, column=3, sticky='w')
        ttk.Label(t5_frame, text="(Hourly sinusoidal factor bounded in [0.74, 1.0], applied to the previous day mean)", font=('Segoe UI', 8, 'italic')).grid(row=2, column=0, columnspan=4, sticky='w', padx=15)

        # 6. Type 6
        t6_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t6_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 6: Zero-injection window'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t6_frame, text="Type 6: Zero-injection window", variable=self.attack_selection['Type 6: Zero-injection window']).grid(row=0, column=0, sticky='w')

        # 7. Type 7
        t7_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t7_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 7: Mean-consumption injection'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t7_frame, text="Type 7: Mean-consumption injection", variable=self.attack_selection['Type 7: Mean-consumption injection']).grid(row=0, column=0, sticky='w')

        # 8. Type 8
        t8_frame = ttk.Frame(scrollable_frame_att, padding=5)
        t8_frame.pack(fill='x', anchor='w')
        self.attack_selection['Type 8: Time-reversal / replay'] = tk.BooleanVar(value=True)
        ttk.Checkbutton(t8_frame, text="Type 8: Time-reversal / replay", variable=self.attack_selection['Type 8: Time-reversal / replay']).grid(row=0, column=0, sticky='w')



    # -------------------------------------------------------------
    # TAB 3: STATS REPORT WIDGETS
    # -------------------------------------------------------------
    def build_tab_report(self):
        top_frame = ttk.Frame(self.tab_report)
        top_frame.pack(fill='x', padx=10, pady=10)

        self.report_input_file = tk.StringVar(value=r".\original data\final\final_dataset_with_attacks.csv")
        ttk.Label(top_frame, text="Dataset (with attacks):").grid(row=0, column=0, sticky='w', padx=5, pady=2)
        ttk.Entry(top_frame, textvariable=self.report_input_file, width=50).grid(row=0, column=1, padx=5, pady=2)
        ttk.Button(top_frame, text="Browse...", command=lambda: self.browse_file(self.report_input_file)).grid(row=0, column=2, padx=5, pady=2)
        
        self.btn_gen_report = ttk.Button(top_frame, text="Generate Statistics", command=self.generate_report_data)
        self.btn_gen_report.grid(row=0, column=3, padx=10, pady=2)

        display_frame = ttk.Frame(self.tab_report)
        display_frame.pack(fill='both', expand=True, padx=10, pady=5)

        self.left_stats_panel = ScrolledText(display_frame, width=40, bg="#232525", fg="#ffffff", font=('Segoe UI', 10), padx=8, pady=8)
        self.left_stats_panel.pack(side='left', fill='both', expand=False, padx=5, pady=5)
        self.left_stats_panel.insert('1.0', "No statistics generated yet.\nClick 'Generate Statistics' to begin.")

        right_panel = ttk.Frame(display_frame)
        right_panel.pack(side='right', fill='both', expand=True, padx=5, pady=5)

        self.stats_notebook = ttk.Notebook(right_panel)
        self.stats_notebook.pack(fill='both', expand=True)

        self.tab_bldg_state = ttk.Frame(self.stats_notebook)
        self.tab_fraud_break = ttk.Frame(self.stats_notebook)
        self.tab_bldg_types = ttk.Frame(self.stats_notebook)

        self.stats_notebook.add(self.tab_bldg_state, text="Buildings / State")
        self.stats_notebook.add(self.tab_fraud_break, text="Fraud Breakdown")
        self.stats_notebook.add(self.tab_bldg_types, text="Building Types / State")

        self.tv_bldg_state = self.create_treeview(self.tab_bldg_state, ["State", "Building Count"])
        self.tv_fraud_break = self.create_treeview(self.tab_fraud_break, ["Fraud Type", "Row Count", "Percentage (%)"])
        self.tv_bldg_types = self.create_treeview(self.tab_bldg_types, ["State", "Building Type", "Building Count"])

        self.btn_export_report = ttk.Button(self.tab_report, text="Export Stats Report to CSV", state='disabled', command=self.export_report_csv)
        self.btn_export_report.pack(fill='x', padx=10, pady=10)

        self.report_stats = {}

    def create_treeview(self, parent, columns):
        tv = ttk.Treeview(parent, columns=columns, show='headings')
        for col in columns:
            tv.heading(col, text=col)
            tv.column(col, anchor='center', width=150)
            
        scrollbar = ttk.Scrollbar(parent, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=scrollbar.set)
        
        tv.pack(side='left', fill='both', expand=True)
        scrollbar.pack(side='right', fill='y')
        return tv

    # -------------------------------------------------------------
    # GUI UTILITY FUNCTIONS
    # -------------------------------------------------------------
    def browse_dir(self, string_var):
        dir_selected = filedialog.askdirectory(initialdir=".")
        if dir_selected:
            string_var.set(os.path.normpath(dir_selected))

    def browse_file(self, string_var):
        file_selected = filedialog.askopenfilename(initialdir=".", filetypes=[("Data Files", "*.parquet;*.csv"), ("All Files", "*.*")])
        if file_selected:
            string_var.set(os.path.normpath(file_selected))

    def log_builder(self, text):
        self.console_builder.insert('end', f"{text}\n")
        self.console_builder.see('end')

    def log_attack(self, text):
        self.console_attack.insert('end', f"{text}\n")
        self.console_attack.see('end')

    # -------------------------------------------------------------
    # THREADED WORKERS
    # -------------------------------------------------------------
    def start_generation_thread(self):
        base_folder = self.base_folder.get()
        include_com = self.include_com_var.get()
        include_res = self.include_res_var.get()
        
        states = [state for state, var in self.state_vars.items() if var.get()]
        if not states:
            messagebox.showerror("Error", "Please select at least one state.")
            return

        # Extract selected features from checkboxes
        selected_feats = {}
        for category, list_of_tuples in self.feature_checkboxes.items():
            selected_feats[category] = []
            for feat, var, chk in list_of_tuples:
                if var.get():
                    selected_feats[category].append(feat)

        out_format = self.out_format_var.get()
        out_name = f"final_dataset.{out_format}"
        output_file = os.path.join(self.output_folder.get(), out_name)

        self.btn_generate.config(state='disabled')
        self.console_builder.delete('1.0', 'end')
        
        def run():
            try:
                def update_progress(val):
                    self.root.after(0, lambda: self.progress_bar_builder.configure(value=val * 100))
                
                def update_status(text):
                    self.root.after(0, lambda: self.progress_lbl_builder.configure(text=f"Status: {text}"))

                def log_writer(text):
                    self.root.after(0, lambda: self.log_builder(text))

                update_status("Running...")
                DatasetPipeline.build_dataset(
                    base_folder=base_folder,
                    states=states,
                    include_com=include_com,
                    include_res=include_res,
                    selected_features=selected_feats,
                    output_path=output_file,
                    output_format=out_format,
                    log_callback=log_writer,
                    progress_callback=update_progress
                )
                update_status("Completed successfully.")
                self.root.after(0, lambda: self.attack_input_file.set(output_file))
                self.root.after(0, lambda: messagebox.showinfo("Success", "Dataset prepared successfully!"))
            except Exception as e:
                update_status("Error encountered.")
                self.root.after(0, lambda: messagebox.showerror("Pipeline Error", str(e)))
            finally:
                self.root.after(0, lambda: self.btn_generate.config(state='normal'))

        threading.Thread(target=run, daemon=True).start()

    def start_attack_thread(self):
        input_file = self.attack_input_file.get()
        if not os.path.exists(input_file):
            messagebox.showerror("Error", f"Input file not found at: {input_file}")
            return

        attacked_pct = self.attack_pct_var.get()
        min_p = self.min_period_var.get()
        max_p = self.max_period_var.get()
        freq = self.freq_var.get()

        if min_p > max_p:
            messagebox.showerror("Error", "Min period cannot be greater than Max period.")
            return

        selected_attacks = {}
        for attack_name, var in self.attack_selection.items():
            selected_attacks[attack_name] = var.get()

        if not any(selected_attacks.values()):
            messagebox.showerror("Error", "Please check at least one fraud model attack type.")
            return

        mode_map = {'Mode 1': 'mode1', 'Mode 2': 'mode2', 'Mode 3': 'mode3'}
        type1b_mode = mode_map.get(self.mode_var.get()[:6], 'mode1')

        attack_params = {
            'Type 1A: Multiplicative reduction': {'ratio': self.t1a_ratio_var.get()},
            'Type 1B: Multiplicative inflation': {'ratio': self.t1b_ratio_var.get()},
            'Type 2: Threshold capping': {'percentile': self.t2_pct_var.get()},
            'Type 3: Constant subtraction': {'kwh': self.t3_kwh_var.get()},
            'Type 4: Time-varying reduction': {'base': self.t4_base_var.get(), 'amp': self.t4_amp_var.get()},
            'Type 5: Scaled-average replacement': {'alpha_min': self.t5_alpha_min_var.get(), 'alpha_max': self.t5_alpha_max_var.get()},
            'Type 6: Zero-injection window': {},
            'Type 7: Mean-consumption injection': {},
            'Type 8: Time-reversal / replay': {}
        }

        self.btn_apply_attacks.config(state='disabled')
        self.console_attack.delete('1.0', 'end')

        def run():
            try:
                def update_progress(val):
                    self.root.after(0, lambda: self.progress_bar_attack.configure(value=val * 100))
                
                def update_status(text):
                    self.root.after(0, lambda: self.progress_lbl_attack.configure(text=f"Status: {text}"))

                def log_writer(text):
                    self.root.after(0, lambda: self.log_attack(text))

                update_status("Injecting attacks...")
                out_path = AttackInjector.apply_attacks(
                    input_file=input_file,
                    attacked_pct=attacked_pct,
                    min_period=min_p,
                    max_period=max_p,
                    frequency=freq,
                    selected_attacks=selected_attacks,
                    attack_params=attack_params,
                    log_callback=log_writer,
                    progress_callback=update_progress,
                    type1b_mode=type1b_mode
                )
                update_status("Injection successful.")
                
                self.root.after(0, lambda: self.report_input_file.set(out_path))
                self.root.after(0, lambda: messagebox.showinfo("Success", f"Synthetic attacks injected. Saved as {out_path}"))
            except Exception as e:
                update_status("Error encountered.")
                self.root.after(0, lambda: messagebox.showerror("Injection Error", str(e)))
            finally:
                self.root.after(0, lambda: self.btn_apply_attacks.config(state='normal'))

        threading.Thread(target=run, daemon=True).start()

    # -------------------------------------------------------------
    # STATS REPORT GENERATOR
    # -------------------------------------------------------------
    def generate_report_data(self):
        input_file = self.report_input_file.get()
        if not os.path.exists(input_file):
            messagebox.showerror("Error", f"Attacked file not found at: {input_file}")
            return

        self.btn_gen_report.config(state='disabled')
        self.left_stats_panel.delete('1.0', 'end')
        self.left_stats_panel.insert('end', "Calculating statistics... please wait.")

        def run():
            try:
                df = pd.read_parquet(input_file) if input_file.endswith('.parquet') else pd.read_csv(input_file, low_memory=False)
                if df.columns.duplicated().any():
                    df = df.loc[:, ~df.columns.duplicated()]

                total_rows = len(df)
                s_bldg = df['bldg_id'].iloc[:, 0] if isinstance(df['bldg_id'], pd.DataFrame) else df['bldg_id']
                total_bldgs = s_bldg.nunique()

                normal_rows = len(df[df['label'] == 'normal']) if 'label' in df.columns else 0
                fraud_rows = len(df[df['label'] == 'fraud']) if 'label' in df.columns else 0
                fraud_pct = (fraud_rows / total_rows * 100) if total_rows > 0 else 0

                state_counts = []
                state_col = None
                for scol in ['in_state_name', 'state_name', 'com_state_name', 'res_state_name', 'geo_state_name', 'state']:
                    if scol in df.columns:
                        state_col = scol
                        break

                if state_col:
                    s_state = df[state_col].iloc[:, 0] if isinstance(df[state_col], pd.DataFrame) else df[state_col]
                    temp_df = pd.DataFrame({'state': s_state, 'bldg_id': s_bldg})
                    state_counts = temp_df.groupby('state')['bldg_id'].nunique().reset_index().values.tolist()
                
                fraud_types = []
                if 'fraud_type' in df.columns:
                    s_ft = df['fraud_type'].iloc[:, 0] if isinstance(df['fraud_type'], pd.DataFrame) else df['fraud_type']
                    ft_counts = s_ft.value_counts()
                    for ft, cnt in ft_counts.items():
                        pct = (cnt / total_rows * 100) if total_rows > 0 else 0
                        fraud_types.append([ft, cnt, f"{pct:.2f}%"])

                building_types = []
                btype_col = None
                for bcol in ['in_building_type', 'com_in_building_type', 'res_in_building_type', 'building_type']:
                    if bcol in df.columns:
                        btype_col = bcol
                        break

                if state_col and btype_col:
                    s_state = df[state_col].iloc[:, 0] if isinstance(df[state_col], pd.DataFrame) else df[state_col]
                    s_bt = df[btype_col].iloc[:, 0] if isinstance(df[btype_col], pd.DataFrame) else df[btype_col]
                    temp_df = pd.DataFrame({'state': s_state, 'btype': s_bt, 'bldg_id': s_bldg})
                    bt_counts = temp_df.groupby(['state', 'btype'])['bldg_id'].nunique().reset_index().values.tolist()
                    building_types = bt_counts

                self.report_stats = {
                    'total_rows': total_rows,
                    'total_buildings': total_bldgs,
                    'normal_rows': normal_rows,
                    'fraud_rows': fraud_rows,
                    'fraud_pct': fraud_pct,
                    'state_counts': state_counts,
                    'fraud_types': fraud_types,
                    'building_types': building_types
                }

                def update_ui():
                    self.left_stats_panel.delete('1.0', 'end')
                    self.left_stats_panel.insert('end', "=== GENERAL STATISTICS ===\n\n")
                    self.left_stats_panel.insert('end', f"Total Rows: {total_rows:,}\n")
                    self.left_stats_panel.insert('end', f"Total Buildings: {total_bldgs:,}\n\n")
                    self.left_stats_panel.insert('end', f"Normal Rows: {normal_rows:,}\n")
                    self.left_stats_panel.insert('end', f"Fraud Rows: {fraud_rows:,}\n")
                    self.left_stats_panel.insert('end', f"Fraud Row Share: {fraud_pct:.2f}%\n\n")
                    self.left_stats_panel.insert('end', "=========================\n")

                    self.tv_bldg_state.delete(*self.tv_bldg_state.get_children())
                    for row in state_counts:
                        self.tv_bldg_state.insert('', 'end', values=row)

                    self.tv_fraud_break.delete(*self.tv_fraud_break.get_children())
                    for row in fraud_types:
                        self.tv_fraud_break.insert('', 'end', values=row)

                    self.tv_bldg_types.delete(*self.tv_bldg_types.get_children())
                    for row in building_types:
                        self.tv_bldg_types.insert('', 'end', values=row)

                    self.btn_export_report.config(state='normal')

                self.root.after(0, update_ui)
            except Exception as e:
                def show_err():
                    self.left_stats_panel.delete('1.0', 'end')
                    self.left_stats_panel.insert('end', f"Error calculating stats:\n{e}")
                    messagebox.showerror("Stats Error", str(e))
                self.root.after(0, show_err)
            finally:
                self.root.after(0, lambda: self.btn_gen_report.config(state='normal'))

        threading.Thread(target=run, daemon=True).start()

    def export_report_csv(self):
        if not self.report_stats:
            messagebox.showerror("Error", "No report data to export.")
            return

        save_path = filedialog.asksaveasfilename(initialdir=".", defaultextension=".csv", filetypes=[("CSV Files", "*.csv")])
        if not save_path:
            return

        try:
            lines = []
            lines.append("OEDI FRAUD DATASET STATISTICS REPORT")
            lines.append(f"Total Rows,{self.report_stats['total_rows']}")
            lines.append(f"Total Buildings,{self.report_stats['total_buildings']}")
            lines.append(f"Normal Rows,{self.report_stats['normal_rows']}")
            lines.append(f"Fraud Rows,{self.report_stats['fraud_rows']}")
            lines.append(f"Fraud Row Share %,{self.report_stats['fraud_pct']:.2f}")
            lines.append("")
            
            lines.append("BUILDINGS PER STATE")
            lines.append("State,Building Count")
            for row in self.report_stats['state_counts']:
                lines.append(f"{row[0]},{row[1]}")
            lines.append("")

            lines.append("FRAUD TYPE BREAKDOWN")
            lines.append("Fraud Type,Row Count,Percentage")
            for row in self.report_stats['fraud_types']:
                ft_escaped = f'"{row[0]}"' if ',' in str(row[0]) else row[0]
                lines.append(f"{ft_escaped},{row[1]},{row[2]}")
            lines.append("")

            lines.append("BUILDING TYPES PER STATE")
            lines.append("State,Building Type,Building Count")
            for row in self.report_stats['building_types']:
                bt_escaped = f'"{row[1]}"' if ',' in str(row[1]) else row[1]
                lines.append(f"{row[0]},{bt_escaped},{row[2]}")

            with open(save_path, 'w', encoding='utf-8') as f:
                f.write("\n".join(lines))
            messagebox.showinfo("Export Success", f"Statistics report successfully written to {save_path}")
        except Exception as e:
            messagebox.showerror("Export Error", f"Failed to export report: {e}")

# -------------------------------------------------------------
# COMMAND LINE VERIFICATION / TEST RUNNER
# -------------------------------------------------------------
def run_cli_tests():
    """Runs end-to-end dataset prep and attack injection test on a small subset of the files."""
    print("=============================================================")
    print("OEDI FRAUD SYSTEM — CLI TEST SUITE")
    print("=============================================================")
    
    base_folder = r".\original data"
    if not os.path.exists(base_folder) and os.path.exists(r"..\original data"):
        base_folder = r"..\original data"
    output_dir = os.path.join(base_folder, "final")
    test_out = os.path.join(output_dir, "test_dataset.parquet")
    
    if os.path.exists(test_out):
        os.remove(test_out)
    test_attack_out = os.path.join(output_dir, "final_dataset_with_attacks.csv")
    
    print("\n[STEP 1] Scanning workspace directories...")
    scan_results = DatasetPipeline.scan_workspace(base_folder)
    print("States scanned:", scan_results['states'])
    print("Weather Features:", len(scan_results['features']['Weather']))
    print("Temporal Features:", len(scan_results['features']['Temporal']))
    print("Geographic Features:", len(scan_results['features']['Geographic / Climate']))
    print("Core Metadata Features:", len(scan_results['features']['Building Metadata (Core)']))
    print("ComStock Raw Features:", len(scan_results['features']['ComStock Metadata (Raw)']))
    print("ResStock Raw Features:", len(scan_results['features']['ResStock Metadata (Raw)']))
    
    # Check that required weather files are present
    print("Checking weather files...")
    for state in ['AZ', 'ME']:
        county_id = 'G0400130' if state == 'AZ' else 'G2300190'
        w_file = os.path.join(base_folder, "weather", f"{county_id}_2018.csv")
        if os.path.exists(w_file):
            print(f"  Weather for {state} ({county_id}) OK.")
        else:
            print(f"  ERROR: Weather for {state} ({county_id}) missing at {w_file}")
            sys.exit(1)

    print("\n[STEP 2] Running dataset merging on a subset of buildings (1 building per combination)...")
    
    # Pick features including potential overlaps to verify automatic disambiguation
    selected_features = {
        'Weather': ['Dry_Bulb_Temperature_°C', 'Relative_Humidity_%'],
        'Temporal': ['hour', 'month'],
        'Geographic / Climate': ['state_name', 'climate_zone_building_america'],
        'Building Metadata (Core)': [
            'in_state_name', 'in_county_name', 'in_building_type', 'in_sector', 
            'in_floor_area_ft2', 'completed_status', 'upgrade', 'in_upgrade_name', 'weight', 'applicability'
        ],
        'ComStock Metadata (Raw)': ['applicability.add_console_gshp', 'in.year_built'] if scan_results['features']['ComStock Metadata (Raw)'] else [],
        'ResStock Metadata (Raw)': ['in.orientation', 'in.income'] if scan_results['features']['ResStock Metadata (Raw)'] else []
    }
    
    def log_handler(txt):
        print(f"  [Merge Log] {txt}")

    def progress_handler(val):
        pass

    try:
        df_merged = DatasetPipeline.build_dataset(
            base_folder=base_folder,
            states=['AZ', 'ME'],
            include_com=True,
            include_res=True,
            selected_features=selected_features,
            output_path=test_out,
            output_format='parquet',
            log_callback=log_handler,
            progress_callback=progress_handler,
            limit_buildings=1 # Process 1 building per category only for speed!
        )
        print(f"Successfully generated merged test dataset of shape: {df_merged.shape}")
        
        # Verify columns
        print("Checking merged columns...")
        col_mapping, expected_cols = DatasetPipeline.resolve_feature_mapping(selected_features)
        for comp_col in COMPATIBILITY_COLS:
            if comp_col not in expected_cols:
                expected_cols.append(comp_col)

        for col in expected_cols:
            if col not in df_merged.columns:
                print(f"  ERROR: Expected column {col} missing in merged dataset.")
                sys.exit(1)
        if df_merged.columns.duplicated().any():
            print("  ERROR: Duplicate column names detected in merged dataset!")
            sys.exit(1)
        print("  All expected columns present and 100% unique.")
        
    except Exception as e:
        print(f"ERROR during dataset generation: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    print("\n[STEP 3] Running attack injection on the merged test dataset...")
    selected_attacks = {
        'Type 1A: Multiplicative reduction': True,
        'Type 1B: Multiplicative inflation': True,
        'Type 2: Threshold capping': False,
        'Type 3: Constant subtraction': True,
        'Type 4: Time-varying reduction': True,
        'Type 5: Scaled-average replacement': True,
        'Type 6: Zero-injection window': False,
        'Type 7: Mean-consumption injection': False,
        'Type 8: Time-reversal / replay': False
    }
    
    attack_params = {
        'Type 1A: Multiplicative reduction': {'ratio': 0.85},
        'Type 1B: Multiplicative inflation': {'ratio': 1.2},
        'Type 3: Constant subtraction': {'kwh': 1.5},
        'Type 4: Time-varying reduction': {'base': 0.175, 'amp': 0.075},
        'Type 5: Scaled-average replacement': {'alpha_min': 0.74, 'alpha_max': 1.0}
    }

    def log_attack_handler(txt):
        print(f"  [Attack Log] {txt}")

    try:
        attacked_file = AttackInjector.apply_attacks(
            input_file=test_out,
            attacked_pct=50.0,
            min_period=24,
            max_period=48,
            frequency='Weekly',
            selected_attacks=selected_attacks,
            attack_params=attack_params,
            log_callback=log_attack_handler,
            progress_callback=progress_handler
        )
        print(f"Successfully generated attacked test dataset at: {attacked_file}")
        
        # Read attacked dataset to verify
        df_att = pd.read_csv(attacked_file)
        print(f"Attacked dataset shape: {df_att.shape}")
        
        # Verify columns
        print("Checking attacked columns...")
        for col in expected_cols + ['label', 'fraud_type']:
            if col not in df_att.columns:
                print(f"  ERROR: Expected column {col} missing in attacked dataset.")
                sys.exit(1)
        print("  All expected columns present.")
        
        print("\nChecking label values:")
        print(df_att['label'].value_counts())
        print("\nChecking fraud_type values:")
        print(df_att['fraud_type'].value_counts())
        
        if 'fraud' not in df_att['label'].values:
            print("  ERROR: No fraud entries were injected in the dataset.")
            sys.exit(1)
        print("  Injected fraud verified successfully.")

    except Exception as e:
        print(f"ERROR during attack injection: {e}")
        sys.exit(1)

    print("\n[STEP 4] Generating Statistics Report...")
    try:
        total_rows = len(df_att)
        total_bldgs = df_att['bldg_id'].nunique()
        normal_rows = len(df_att[df_att['label'] == 'normal'])
        fraud_rows = len(df_att[df_att['label'] == 'fraud'])
        fraud_pct = (fraud_rows / total_rows * 100) if total_rows > 0 else 0

        print(f"  Total Rows: {total_rows}")
        print(f"  Total Buildings: {total_bldgs}")
        print(f"  Normal Rows: {normal_rows}")
        print(f"  Fraud Rows: {fraud_rows} ({fraud_pct:.2f}%)")
        
        print("\n=============================================================")
        print("ALL TESTS PASSED SUCCESSFULLY! SYSTEM STABLE.")
        print("=============================================================")
        sys.exit(0)
    except Exception as e:
        print(f"ERROR during stats report generation: {e}")
        sys.exit(1)

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="OEDI Dataset Builder & Attack Injection System")
    parser.add_argument("--test", action="store_true", help="Run command-line tests on subset data to verify pipeline")
    args = parser.parse_args()

    if args.test:
        run_cli_tests()
    else:
        root = tk.Tk()
        app = OEDIDatasetGUI(root)
        root.mainloop()
