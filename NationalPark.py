import pandas as pd
import pyodbc
import time
import sys

connstring = "DRIVER=ODBC Driver 17 for SQL Server;SERVER=localhost,1433;DATABASE=NationalPark;Trusted_Connection=yes;"

def openconn(sql, df):
    """Opens the connection, passes the dataframe to processing, and returns the updated dataframe."""
    connection = None
    try:
        connection = pyodbc.connect(connstring)
        if connection:
            # Using connection.cursor() without 'with' is safer in older pyodbc versions,
            # but if using 'with', ensure we commit changes if your stored proc inserts data.
            with connection.cursor() as cursor:
                df = dbmodetypeboro(cursor, sql, df)
                connection.commit() # Commits the SQL insertions
    except pyodbc.Error as e:
        print(f"Database operation failed: {e}")
    finally:
        if connection:
            connection.close()
    return df

def dbmodetypeboro(cursor, sql, df):
    df = df.copy()
    df = df.astype(object).where(df.notnull(), None)
    
    unique_cols = ['agency', 'regiondescription', 'parentlocation', 'park', 
                   'facilityzip', 'facilitystate', 'facilitylongitude', 'facilitylatitude']
    
    deduped_df = df.drop_duplicates(subset=['agency', 'regiondescription', 'parentlocation', 'park'])[unique_cols]
    
    # Create a dictionary to collect updates: { 'Old Park Name': New_ID }
    id_translation_map = {}
    
    for row in deduped_df.itertuples(index=False): 
        cursor.execute(sql, list(row))
        return_value = cursor.fetchone()[0]
        
        # Track the ID mapping in memory (Extremely Fast)
        id_translation_map[row[3]] = return_value
        
    # Apply ALL updates to the DataFrame at once using vector mapping
    df["park"] = df["park"].map(id_translation_map).fillna(df["park"])
        
    return df

def dbmodetypeboro(cursor, sql, df): 
    unique_cols = ['agency', 'regiondescription', 'parentlocation', 'park', 'facilityzip', 'facilitystate', 'facilitylongitude', 'facilitylatitude'] 
    deduped_df = df.drop_duplicates(subset=['agency', 'regiondescription', 'parentlocation', 'park'])[unique_cols] 
    deduped_df = deduped_df.astype(object).where(deduped_df.notnull(), None)
    id_translation_map = {} 
    for row in deduped_df.itertuples(index=False): 
        cursor.execute(sql, list(row)) 
        return_value = cursor.fetchone()[0] # FIXED: Extract raw integer index scalar
        id_translation_map[row.park] = return_value 
    park_ids = df['park'].map(id_translation_map).astype('Int32')
    df.insert(0, 'park_id', park_ids)   
    df.drop(columns=['agency', 'regiondescription', 'parentlocation', 'park','facilityzip', 'facilitystate', 'facilitylongitude', 'facilitylatitude'], inplace=True)
    return df 

def main(): 
    start_time = time.perf_counter()
    usecols = [
    'agency', 'regiondescription', 'parentlocation', 'park', 'facilityzip', 'facilitystate',
    'facilitylongitude', 'facilitylatitude', 'customerzip', 'startdate', 'enddate', 
    'orderdate', 'nights', 'numberofpeople', 'inventorytype','usetype'
    ]

    file_path = r'C:\NationalPark\Reservations.csv'
    df = pd.read_csv(
        file_path, 
        engine='pyarrow',
        usecols=usecols,
        parse_dates=['startdate', 'enddate','orderdate'],
        dtype_backend='pyarrow'
    )

    df['nights'] = df['nights'].str.extract(r'(?P<nights>\d+)').astype('Int32')
    df['customerzip'] = df['customerzip'].astype(str).str.extract(r'(?P<zip>\d+)')
    df['customerzip'] = df['customerzip'].str.rjust(5, '0').str.slice(-5)
    mask = df['regiondescription'].notna() & (df['inventorytype'] != 'DONATION')
    df = df[mask].copy()
    df[['startdate', 'enddate', 'orderdate']] = df[['startdate', 'enddate', 'orderdate']].apply(
        pd.to_datetime, format='mixed', cache=True, errors='coerce'
    )
    for col in ['startdate', 'enddate', 'orderdate']:
        df[col] = df[col].dt.tz_localize(None)
    
    df = openconn("EXEC InsertPark ?,?,?,?,?,?,?,?", df)  
    df['usetype'] = df['usetype'].replace({'Overnight': '1', 'Activity': '2','Day':'3','Multi':'4'})
    df['inventorytype'] = df['inventorytype'].replace({'CAMPING': '1', 'TIMED_ENTRY': '2','TICKET':'3','LOTTERY_PERMIT':'4','PERMIT': '5', 'ACTIVITYPASS': '6','TREE_PERMIT':'7','INTERAGENCYPASS':'8',
                            'LOTTERY_TICKET': '9', 'VEHICLE_PERMIT': '10','QUEUE_LOTTERY':'11','VENUE_RESERVATIONS':'12','RENTAL':'13','VENUE_APPLICATION':'14'})
    df = df.astype(object).where(df.notnull(), None)
    total = len(df) 
    inserted = 0 
    sql = f"INSERT INTO [dbo].[Reservation]([ParkId],[CustomerZip],[StartDate],[EndDate],[OrderDate],[Nights],[NumberOfPeople],[Inventorytype],[UseType]) VALUES (?,?,?,?,?,?,?,?,?)" 
    
    with pyodbc.connect(connstring) as conn: 
        cursor = conn.cursor() 
        cursor.fast_executemany = True 
        chunksize = 100000
        
        for i in range(0, total, chunksize): 
            chunk = df[i:i + chunksize] 
            try:
                # FIXED: Forces native types row by row for fast_executemany serialization
                native_chunk = [tuple(row.values()) for row in chunk.to_dict(orient='records')]
                #print(native_chunk)
                cursor.executemany(sql, native_chunk) 
                conn.commit() 
                inserted += len(chunk) 
                print(f"Inserted {inserted:,} / {total:,} rows ({inserted/total*100:.1f}%)") 
            except Exception as e: 
                conn.rollback() 
                raise e 
    end_time = time.perf_counter()
    elapsed_time = end_time - start_time
    print(f"Executed in: {elapsed_time:.4f} seconds")    

if __name__ == "__main__":
    main()