import argparse
import sys
from datetime import datetime
import pandas as pd
import pyodbc
from pathlib import Path 
import csv 
import numpy as np

connstring="DRIVER=ODBC Driver 17 for SQL Server;SERVER=localhost,1433;DATABASE=IndegoBike;Trusted_Connection=yes;"
def openconn(sql,columnname,df,type):#function that open the conn
    connection = None
    try:
        connection = pyodbc.connect(connstring)
        if connection:
            with connection.cursor() as cursor:
                if type==1:
                    dbpassbiketype(cursor,sql,columnname,df)
                elif type==2:
                    dbbike(cursor,sql,columnname,df)
                else:
                    dbstation(cursor,sql,columnname,df)
    except pyodbc.Error as e:
        print(f"Database operation failed: {e}")
    finally:
        if connection:
            connection.close()

def dbpassbiketype(cursor,sql,columnname,df): #insert pass type and bike type
    for value in df[columnname].dropna().unique():   
        params = (value,) 
        cursor.execute(sql, params)
        return_value = cursor.fetchone()[0]
        df[columnname] = df[columnname].replace(value, return_value)
    
def dbbike(cursor,sql,columnname,df):#insert bike id 
     for index,row in (df[['bike_id', 'bike_type']]
        .dropna(subset=['bike_id'])
        .drop_duplicates(subset=['bike_id'])).iterrows():   
        params = (row['bike_id'],row['bike_type'],)
        cursor.execute(sql, params)

def dbstation(cursor,sql,columnname,df):#insert station 
    starts = df[["start_station", "start_lat", "start_lon"]].dropna()
    starts.columns = ["station_id", "lat", "lon"]
    ends = df[["end_station", "end_lat", "end_lon"]].dropna()
    ends.columns = ["station_id", "lat", "lon"]
    stations_geo_df = (
    pd.concat([starts, ends], ignore_index=True)
    .drop_duplicates(subset=["station_id"])
    .reset_index(drop=True)
    )
    for index,row in stations_geo_df.iterrows():
        params = (row['station_id'],row['lat'],row['lon'],) 
        cursor.execute(sql, params)

def main():       
    directory = Path(r"C:\IndegoBike\TripData") 
    df_list = []
    cols_to_use = ["trip_id","start_time","end_time","start_station","start_lat","start_lon",
               "end_station","end_lat","end_lon","bike_id","passholder_type","bike_type","start_station_id","end_station_id"]
    for entry in directory.iterdir():#loop thru each file 
        if entry.is_file() and entry.suffix == ".csv":
            print(f"Loading: {entry.name}")
            individual_df = pd.read_csv(entry, parse_dates=["start_time", "end_time"], usecols=lambda x: x in cols_to_use,low_memory=False)
            if 'bike_type' not in individual_df.columns:
                individual_df['bike_type'] = 'standard'
            if "start_station_id" in individual_df.columns:
                individual_df = individual_df.rename(columns={"start_station_id": "start_station"})
            if "end_station_id" in individual_df.columns:
                individual_df = individual_df.rename(columns={"end_station_id": "end_station"})
            df_list.append(individual_df)
    if df_list:
        df = pd.concat(df_list, ignore_index=True)
        df=df.drop_duplicates(subset=['trip_id'])  
        openconn("EXEC GetPassholderTypeId ?","passholder_type",df,1)       
        openconn("EXEC GetBikeTypeId ?","bike_type",df,1)      
        df['bike_id'] = pd.to_numeric(df['bike_id'], errors='coerce')
        openconn("EXEC GetBikeId ?,?","bike_id",df,2)
        openconn("EXEC GetStationId ?,?,?","",df,3)
        sys.exit()
        df = df.drop(columns=['start_lat', 'start_lon', 'end_lat','end_lon','bike_type'])    
        sql = f"INSERT INTO dbo.trip (TripId,StartDate,EndDate,StartStationId,EndStationId,BikeId,PassPlanId) VALUES (?,?,?,?,?,?,?)"
        df = df.where(pd.notnull(df), None)
        rows = clean_for_pyodbc(df)
        total = len(rows)
        inserted = 0    
        with pyodbc.connect(connstring) as conn:
            cursor = conn.cursor()
            cursor.fast_executemany = True
            chunksize =5000
            for i in range(0, total, chunksize):
                chunk = rows[i:i + chunksize]
                try:
                    cursor.executemany(sql, chunk)
                    conn.commit()
                    inserted += len(chunk)
                    print(f"Inserted {inserted:,} / {total:,} rows ({inserted/total*100:.1f}%)")
                except Exception as e:
                    conn.rollback()
                    raise e
    else:
        print("No CSV files found in the directory.")

def clean_for_pyodbc(df):
    df_clean = df.astype(object)
    for col in df_clean.columns:
        if pd.api.types.is_datetime64_any_dtype(df[col]):
            df_clean[col] = df[col].dt.to_pydatetime()
    df_clean = df_clean.where(pd.notnull(df_clean), None)
    return list(df_clean.itertuples(index=False, name=None))

if __name__ == "__main__":
    main()