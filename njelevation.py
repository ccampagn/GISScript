import io
import zipfile
import requests
import geopandas as gpd
from pygris import counties, states
import arcpy
import os
from arcpy.sa import *


# Define file paths
in_dem = "C:/DEM/nj.tif"
clipping_shapefile = "C:/DEM/nj_counties.shp"
clipped_dem = "C:/DEM/nj_clipped.tif"
clipped_dem_meters = "C:/DEM/nj_clipped_meters.tif"
output_hillshade = "C:/DEM/hillshade.tif"
filled_dem= "C:/DEM/fill.tif"
flow_dir_raster = "C:/DEM/flow_direction.tif"
out_flow_acc_raster = "C:/DEM/flow_accumulation.tif"
out_stream_raster ="C:/DEM/stream_network.tif"
out_feature_class = "C:/DEM/hydro_network.shp"
out_polygons = "C:/DEM/depressions.shp"
output_flattened_dem = "C:/DEM/hydro_flattened_dem.tif"
url='https://portal.opentopography.org/API/usgsdem'
query_params = {
    "datasetName": "USGS30m",
    "south": "38.928212",
    "north": "41.357633",
    "west": "-75.560315",
    "east":"-73.894883",
    "outputFormat":"GTiff",
    "API_Key":"####"
}

response = requests.get(url, params=query_params)
if response.status_code == 200:
  with open(in_dem, "wb") as f:
    for chunk in response.iter_content(chunk_size=8192):
      f.write(chunk)
  print("DEM successfully downloaded and saved as nj.tif")
else:
  print(f"Error {response.status_code}: {response.text}")

# Download New Jersey County boundaries
nj_counties = counties(state="34", cb=True, year=2023)
# Save to local shapefile format
nj_counties.to_file(clipping_shapefile)
# You must provide a dummy string or real extent for the rectangle parameter.
# ArcPy will prioritize the shapefile geometry if "ClippingGeometry" is specified.
rectangle_extent = "#" 
# Execute the clip
arcpy.management.Clip(
    in_raster=in_dem,
    rectangle=rectangle_extent,
    out_raster=clipped_dem,
    in_template_dataset=clipping_shapefile,
    nodata_value="-9999", # Optional: custom NoData value
    clipping_geometry="ClippingGeometry", # Cuts to the exact polygon boundary
     maintain_clipping_extent="NO_MAINTAIN_EXTENT" # Trims dataset to the mask area
)

print("DEM successfully clipped to shapefile!")
print("Performing raster calculation (Meters to Feet)...")


input_raster = Raster(clipped_dem)
converted_raster = input_raster * 3.28084
converted_raster.save(clipped_dem_meters)

print(f"Converted DEM saved at:\n{clipped_dem_meters}")
# Define hillshade parameters (Optional - defaults will be used if omitted)
azimuth = 315       # Light source direction (0-360 degrees)
altitude = 45       # Light source angle above the horizon (0-90 degrees)
model_shadows = "NO_SHADOWS" # Use "SHADOWS" if you want local shadows included
z_factor = 1        # Adjust if your horizontal units (e.g., meters) differ from vertical units (feet)

# Execute Hillshade
arcpy.ddd.HillShade(
    in_raster=clipped_dem_meters,
    out_raster=output_hillshade,
    azimuth=azimuth,
    altitude=altitude,
    model_shadows=model_shadows,
    z_factor=z_factor
)

print("Hillshade successfully created!")
z_limit = None 

# Run the Fill tool
out_fill = Fill(clipped_dem_meters, z_limit)

# Save the output raster
out_fill.save(filled_dem)
print("DEM sink filling complete.")

# Run Flow Direction
out_flow_direction = FlowDirection(in_surface_raster=filled_dem, flow_direction_type="D8")

# Save the output raster to disk
out_flow_direction.save(flow_dir_raster)
print("Flow direction complete.")

in_weight_raster = None
data_type = "INTEGER"

# Use keyword arguments to avoid positional parameter errors
out_flow_accumulation = FlowAccumulation(
    in_flow_direction_raster=flow_dir_raster,
    in_weight_raster=in_weight_raster,
    data_type=data_type
)

# Save the output raster to disk
out_flow_accumulation.save(out_flow_acc_raster)
print("Flow accumulation raster created successfully.")

threshold = 50000 

# Apply the condition: If accumulation > threshold, assign a value of 1.
# Cells that don't meet the threshold become NoData (transparent).
out_con = Con(Raster(out_flow_acc_raster) > threshold, 1)

# Save the resulting stream raster
out_con.save(out_stream_raster)

print(f"Stream definition complete using a threshold of {threshold} cells.")
simplify_lines = "SIMPLIFY"

# Run Stream to Feature using explicit keyword arguments
StreamToFeature(out_stream_raster, flow_dir_raster, out_feature_class, simplify_lines)
print(f"Vector stream network successfully created at: {out_feature_class}")

# Run the Locate Depressions tool
# z_unit defaults to "METER" if not specified
LocateDepressions(
    in_surface_raster=clipped_dem_meters,
    out_depressions_polygons=out_polygons,
    z_unit="METER"
)
print("Depression polygons created successfully.")


arcpy.env.overwriteOutput = True
arcpy.env.extent = clipped_dem_meters
arcpy.env.cellSize = clipped_dem_meters
arcpy.env.snapRaster = clipped_dem_meters

# Step 1: Extract the maximum elevation (pour point value) inside each polygon area
print("Calculating spill point elevations for each depression...")
spill_point_raster = ZonalStatistics(
    in_zone_data=out_polygons,
    zone_field="FID",  # Uses the unique feature ID of each polygon
    in_value_raster=clipped_dem_meters,
    statistics_type="MAXIMUM"  # The highest point of a closed sink represents its spill edge
)

# Step 2: Burn the flat spill-point values back into the original DEM
print("Enforcing hydro-flattened elevations...")
# If a cell is within a depression (spill_point_raster is not null), use the spill elevation.
# Otherwise, retain the original terrain elevation.
flattened_dem = Con(
    IsNull(spill_point_raster),
    Raster(clipped_dem_meters),
    spill_point_raster
)

# Save the final raster output
flattened_dem.save(output_flattened_dem)
print(f"Hydro-flattened DEM successfully created at: {output_flattened_dem}")

# Define where you want the new project folder to live, and its name
project_folder = "C:/DEM"
project_name = "MyNewAutomatedProject"
print("Creating a brand new ArcGIS Pro project...")
# Generates the folder, .aprx, default .gdb, and default .tbx 
aprx = arcpy.mp.CreateArcGISProject(project_folder, project_name)

# A brand new project starts completely blank. We must add a map tab to it.
print("Creating a new Map tab inside the project...")
new_map = aprx.createMap(name="Elevation Map", map_type="MAP")

print("Importing raster layers...")

dem_layer = new_map.addDataFromPath(output_flattened_dem)
hs_layer = new_map.addDataFromPath(output_hillshade)
de_layer = new_map.addDataFromPath(out_polygons)
s_layer = new_map.addDataFromPath(out_feature_class)
water_blue = {'RGB': [0, 112, 255, 100]}        # Solid bright blue
no_outline = {'RGB': [0, 0, 0, 0]}               # 100% transparent outline
dark_blue_outline = {'RGB': [0, 70, 170, 100]}   # Darker blue border
if dem_layer.supports("SYMBOLOGY"):
    sym = dem_layer.symbology    
    if hasattr(sym, "colorizer"):
        if sym.colorizer.type != "RasterStretchColorizer":
            sym.updateRenderer("RasterStretchColorizer")          
        sym.colorizer.colorRamp = aprx.listColorRamps("Elevation #1")[0]      
        dem_layer.symbology = sym
if de_layer.isFeatureLayer:
    sym = de_layer.symbology
    if hasattr(sym, 'renderer'):
        sym.renderer.symbol.color = water_blue
        sym.renderer.symbol.outlineColor = no_outline
        de_layer.symbology = sym
        print("Depression polygon layer styled water blue.")
if s_layer.isFeatureLayer:
    sym = s_layer.symbology
    if hasattr(sym, 'renderer'):
        # Target the line stroke color and adjust line thickness (size)
        sym.renderer.symbol.color = water_blue
        sym.renderer.symbol.outlineColor = dark_blue_outline
        sym.renderer.symbol.size = 1.5  # Thickness in points
        s_layer.symbology = sym
        print("Stream line network layer styled water blue.")
# Make the hillshade slightly translucent so the DEM can peak through
hs_layer.transparency = 50 
# Save changes to disk
aprx.save()

# Construct final location for your confirmation note
final_aprx_path = os.path.join(project_folder, project_name, f"{project_name}.aprx")
print(f"New project created and saved at:\n{final_aprx_path}")
              
# Clean up memory
del aprx
