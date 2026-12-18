"""
Created on 08.06.2024

@author: Mathias Berg Rosendal, PhD Student at DTU Management (Energy Economics & Modelling)
@contributor: Polyneikis Kanellas, Development Engineer DTU Wind 
@contributor: Shubham Nayak, PhD Student at DTU Wind
"""
#%% ------------------------------- ###
###        0. Script Settings       ###
### ------------------------------- ###

import os
import sys
import shutil
import gams
import pandas as pd
import numpy as np
from pathlib import Path
from typing import Union, Tuple, List
from matplotlib.figure import Figure
from matplotlib.axes import Axes
from .utils import symbol_to_df
from .plotting.production_profile import plot_profile, plot_profiles
from .plotting.maps_balmorel import plot_map
from .plotting.sankey import sankey_flows, plot_sankey
from .weatheryear.corres_to_energy_system_model import export_timeseries_to_xlsx
from .weatheryear.to_balmorel import export_timeseries_to_balmorel_format
from .weatheryear.additional_inc import create_additional_inc
from .weatheryear.demand2btc import generate_demand_balmorel_inc_files
from .weatheryear.hydro_to_btc import create_hydro_inc
from .weatheryear.cop_to_btc import create_cop_inc
from .iamc import to_iamc
#%% ------------------------------- ###
###           1. Outputs            ###
### ------------------------------- ###

class MainResults:
    def __init__(self, files: Union[str, list, tuple], 
                 paths: Union[str, list, tuple] = '.', 
                 scenario_names: str | list | tuple | None = None,
                 system_directory: str | None = None,
                 result_type: str = 'balmorel'):
        """
        Initialises the MainResults class and loads gdx result file(s)

        Args:
            files (str, list, tuple): Name(s) of the gdx result file(s)
            paths (str, list, tuple): Path(s) to the gdx result file(s), assumed in same path if only one path given, defaults to working directory
            scenario_names (str, list, tuple): Name of scenarios corresponding to each gdx file, defaults to ['SC1', 'SC2', ..., 'SCN'] if None given
            system_directory (str, optional): GAMS system directory. Is not used if not specified.
            result_type (str, optional): Specifies the type of result to extract. Use 'optiflow' for OptiFlow results. If not specified, it defaults to extracting Balmorel GDX results.
        """

        ## Loading scenarios
        if type(files) is str:
            # Change filenames to list if just one string
            files = [files]
            
        ## File paths
        if type(paths) is str:
            # Create identical paths if only one given
            paths = [paths]*len(files)
            
        elif ((type(paths) is list) or (type(paths) is tuple)) and (len(paths) == 1):
            paths = paths*len(files)
            
        elif len(files) != len(paths):
            # Raise error if not given same amount of paths and files     
            raise Exception("%d files, but %d paths given!\nProvide only one path or the same amount of paths as files"%(len(files), len(paths)))
        
        ## Scenario Names
        if scenario_names is None:
            # Try to make scenario names from filenames, if None given
            scenario_names = pd.Series(files).str.replace('MainResults_', '').str.replace('MainResults','').str.replace('.gdx', '')

            assert scenario_names is not None, "Couldn't find any results"
            
            # Rename MainResults with no suffix
            if np.any(scenario_names == ''):
                idx = list(scenario_names[scenario_names == ''].index)
                for ind in idx:
                    scenario_names[ind] = paths[ind].split('/model')[0].split(r'Balmorel')[1].replace('\\','')
                                
            # Check if some names are identical
            if len(scenario_names.unique()) != len(scenario_names):
                print('\n--------------WARNING!--------------\nIdentical scenario names detected, which will result in double counting when analysing')
                print('Scenarios: ', ', '.join(list(scenario_names)), '\n--------------WARNING!--------------\n')                

            scenario_names = list(scenario_names)

        elif type(scenario_names) is str:
            scenario_names = [scenario_names]
            
        if len(files) != len(scenario_names):    
            # Raise error if not given same amount of scenario_names and files
            raise Exception("%d files, but %d scenario names given!\nProvide none or the same amount of scenario names as files"%(len(files), len(scenario_names)))
        
        ## Store MainResult databases
        self.files = files
        self.paths = paths
        self.sc = scenario_names
        self.type = result_type
        self.db = {}
            
        if system_directory is not None:
            ws = gams.GamsWorkspace(system_directory=system_directory)
            self._gams_system_directory = system_directory
        else:
            ws = gams.GamsWorkspace()
            
        for i in range(len(files)):    
            print('Loading', str(Path(paths[i]) / files[i]))
            try:
                self.db[scenario_names[i]] = ws.add_database_from_gdx(str((Path(paths[i]) / files[i]).absolute()))
            except gams.GamsException:
                raise FileNotFoundError(f'\nCouldnt add file {files[i]}!\nBeware of æ,ø,å,ö,ü,ä or other non-english letters in the folders of your absolute path: {os.path.abspath(paths[i])}.\nThe GAMS API requires an absolute path with no non-english letters.')
     
    # Getting a certain result
    def get_result(self, symbol: str, cols: list | None = None) -> pd.DataFrame:
        """Get a certain result from the loaded gdx file(s) into a pandas DataFrame

        Args:
            symbol (str): The desired result, e.g. PRO_YCRAGF
            cols (str, optional): Specify custom columns. Defaults to pre-defined formats.

        Returns:
            pd.DataFrame: The output DataFrame
        """
        # Placeholder
        df = pd.DataFrame()
        failed = {}

        for SC in self.sc:
            # Get results from each scenario
            try :
                temp = symbol_to_df(self.db[SC], symbol, cols, result_type=self.type)
                temp['Scenario'] = SC
                # Put scenario in first column
                temp = temp.loc[:, ['Scenario'] + list(temp.columns[:-1])]
                # Save
                df = pd.concat((df, temp), ignore_index=True)

            except (ValueError, gams.GamsException) as e:
                # One broken or incomplete result file shouldn't stop the rest from loading
                print(f"{SC} raised an error while reading '{symbol}': {e}")
                failed[SC] = e

        # Skipping every scenario would hide a systematic problem behind an empty DataFrame
        if failed and len(failed) == len(self.sc):
            first_sc, first_error = next(iter(failed.items()))
            raise Exception(
                f"Reading '{symbol}' failed for all {len(self.sc)} scenarios, e.g. {first_sc}: {first_error}"
            )

        return df

    ## Plotting tools
    # Interactive bar chart plotting
    def interactive_bar_chart(self, plot_style: str = 'light'):
        """
        GUI for bar chart plotting
        """

        from .interactive.interactive_functions import interactive_bar_chart

        return  interactive_bar_chart(self, plot_style)        
    
    # Plotting a production profile
    def plot_profile(self,
                     commodity: str,  
                     year: int, 
                     scenario: str | int = 0,
                     columns: str = 'Technology',
                     region: str = 'ALL',
                     style: str = 'light',
                     seasons: str | list[str] | None = None,
                     terms: str | list[str] | None = None,
                     price_aggregation: str = 'load-weighted') -> Tuple[Figure, Axes]:
        """Plots the production profile of a commodity, in a year, for a certain scenario

        By default the whole year is plotted. Use `seasons` and/or `terms` to plot
        only part of it, e.g. `seasons='S02'` plots the second week in a model
        with weekly seasons.

        Args:
            commodity (str): The commodity (Electricity, Heat or Hydrogen)
            year (int): The model year to plot
            scenario (str, optional): Defaults to the first scenario in MainResults.
            columns (str, optional): Technology or Fuel as . Defaults to 'Technology'.
            region (str, optional): Which country, region or area to plot. Defaults to 'ALL'.
            style (str, optional): Plot style, light or dark. Defaults to 'light'.
            seasons (str | list[str] | None, optional): Season(s) to plot, e.g. 'S02' or ['S02', 'S03']. Defaults to None, which plots all seasons.
            terms (str | list[str] | None, optional): Term(s) to plot within the chosen seasons, e.g. ['T001', 'T002']. Defaults to None, which plots all terms.
            price_aggregation (str, optional): How to aggregate the price when the plotted region contains several regions (areas for heat). 'load-weighted' weights the price of each region by its demand in each timeslice, 'average' takes the simple mean. Defaults to 'load-weighted'.

        Returns:
            Figure, Axes: The figure and axes objects for further manipulations
        """
        return plot_profile(self, commodity, year, scenario, columns=columns, region=region,
                            style=style, seasons=seasons, terms=terms,
                            price_aggregation=price_aggregation)

    def plot_profiles(self,
                    commodity: str,
                    year: int,
                    scenario: str | int = 0,
                    chunk_size: int = 168,
                    columns: str = 'Technology',
                    region: str = 'ALL',
                    style: str = 'light',
                    seasons: str | list[str] | None = None,
                    terms: str | list[str] | None = None,
                    price_aggregation: str = 'load-weighted') -> Tuple[List, List]:
        """Plots the production profile of a commodity, in a year, for a certain scenario,
        split into one figure per `chunk_size` timeslices

        Use `seasons` and/or `terms` to only plot part of the year, e.g.
        `seasons=['S02', 'S03']` with `chunk_size=168` gives one figure for each
        of those two weeks in a model with weekly seasons of 168 terms.

        Args:
            commodity (str): The commodity (Electricity, Heat or Hydrogen)
            year (int): The model year to plot
            scenario (str, optional): Defaults to the first scenario in MainResults.
            chunk_size (int, optional): How many timeslices per profile, defaults to 168
            columns (str, optional): Technology or Fuel as . Defaults to 'Technology'.
            region (str, optional): Which country, region or area to plot. Defaults to 'ALL'.
            style (str, optional): Plot style, light or dark. Defaults to 'light'.
            seasons (str | list[str] | None, optional): Season(s) to plot, e.g. 'S02' or ['S02', 'S03']. Defaults to None, which plots all seasons.
            terms (str | list[str] | None, optional): Term(s) to plot within the chosen seasons, e.g. ['T001', 'T002']. Defaults to None, which plots all terms.
            price_aggregation (str, optional): How to aggregate the price when the plotted region contains several regions (areas for heat). 'load-weighted' weights the price of each region by its demand in each timeslice, 'average' takes the simple mean. Defaults to 'load-weighted'.

        Returns:
            list[Figure], list[Axes]: The figure and axes objects for further manipulations
        """
        return plot_profiles(self, commodity, year, scenario, chunk_size=chunk_size, columns=columns,
                             region=region, style=style, seasons=seasons, terms=terms,
                             price_aggregation=price_aggregation)
    
    def plot_map(self, 
                 scenario: str, 
                 year: int,
                 commodity: str | None = None,
                 lines: str | None = None, 
                 generation: str | None = None,
                 background : str | None = None,
                 save_fig: bool = False,
                 path_to_geofile: str | None = None,
                 geo_file_region_column: str = 'id',
                 **kwargs) -> Tuple[Figure, Axes]:
        """Plots the transmission capacities or flow in a scenario, of a certain commodity and the generation capacities or production of the regions.

        Args:
            path_to_result (str): Path to the .gdx file
            scenario (str): The scenario name       
            year (int): The year of the results
            commodity (str, optional): Commodity to be shown in the map. Choose from ['Electricity', 'Hydrogen'].
            lines (str, optional): Information plots with the lines. Choose from ['Capacity', 'FlowYear', 'FlowTime', 'UtilizationYear', 'UtilizationTime].
            generation (str, optional): Generation information plots on the countries. Choose from ['Capacity', 'Production', 'ProductionTime].
            background (str, optional): Background information to be shown on the map. Choose from ['H2 Storage', 'Elec Storage']. Defaults to 'None'.
            save_fig (bool, optional): Save the figure or not. Defaults to False.
            path_to_geofile (str, optional): Path to a personalized geofile. Defaults to None.
            geo_file_region_column (str, optional): Column name of the region names in the geofile. Defaults to 'id'.
            Structural additional options:
                **generation_commodity (str, optional): Commodity to be shown in the generation map, if not specified, same as line commodity. Defaults to commodity.
                **S (str, optional): Season for FlowTime or UtilizationTime. Will pick one random if not specified.
                **T (str, optional): Hour for FlowTime or UtilizationTime. Will pick one random if not specified.
                **exo_end (str, optional): Show only exogenous or endogenous capacities. Choose from ['Both', 'Endogenous', 'Exogenous']. Defaults to 'Both'.
                **generation_exclude_Import_Cap_H2 (bool, optional): Do not plot the capacities and production related to H2 Import (will be shown as line). Defaults to True.
                **generation_exclude_H2Storage (bool, optional): Do not plot capacity or production of the H2 storage. Defaults to True.
                **generation_exclude_ElectricStorage (bool, optional): Do not plot capacity or production of Electric storage. Defaults to True.
                **generation_exclude_Geothermal (bool, optional): Do not plot the production of Geothermal. Defaults to True.
                **coordinates_geofile_offset (float, optional): Geofile coordinates offset from the min and max of the geofile. Defaults to 0.5.
                **filename (str, optional): The name of the file to save, if save_fig = True. Defaults to .png if no extension is included.
            Visual additional options:
                **title_show (bool, optional): Show title or not. Defaults to True.
                **legend_show (bool, optional): Show legend_show or not. Defaults to True.
                **show_country_out (bool, optional): Show countries outside the model or not. Defaults to True.
                **choosen_map_coordinates (str, optional): Choose the map to be shown. Choose from ['EU', 'DK', 'Nordic']. Defaults to 'EU'.
                **map_coordinates (list, optional): Coordinates of the map if custom coordinates needed. Defaults to ''.
                Lines options :
                    **line_width_cat (str, optional): Way of determining lines width. Choose from ['log', 'linear', 'cluster']. Defaults to 'log'.
                    **line_show_min (int, optional): Minimum transmission capacity (GW) or flow (TWh) shown on map. Defaults to 0.
                    **line_width_min (float, optional): Minimum width of lines, used if cat is linear or log. Defaults to 0.5. Value in point.
                    **line_width_max (float, optional): Maximum width of lines, used if cat is linear or log. Defaults to 12. Value in point.
                    **line_cluster_values (list, optional): The capacity grouping necessary if cat is 'cluster'. Defaults values depends on commodity. Used for the legend if defined.
                    **line_cluster_widths (list, optional): The widths for the corresponding capacity group if cat is cluster (has to be same size as line_cluster_values). Used for the legend if defined. Values in point.
                    **line_legend_cluster_values (list, optional): The legend capacity grouping if a specific legend is needed. Is handled automatically if not defined. Not used if cat is 'cluster'.
                    **line_opacity (float, optional): Opacity of lines. Defaults to 1.
                    **line_label_show (bool, optional): Showing or not the value of the lines. Defaults to False.
                    **line_label_min (int, optional): Minimum transmission capacity (GW) or flow (TWh) shown on map in text. Defaults to 0.
                    **line_label_decimals (int, optional): Number of decimals shown for line capacities. Defaults to 1.
                    **line_label_fontsize (int, optional): Font size of transmission line labels. Defaults to 10.
                    **line_flow_show (bool, optional): Showing or not the arrows on the lines. Defaults to True.
                Generation options :
                    **generation_show_min (float, optional): Minimum generation capacity (GW) or production (TWh) shown on map. Defaults to 0.001.
                    **generation_display_type (str, optional): Type of display on regions. Choose from ['Pie']. Defaults to 'Pie'.
                    **generation_var (str, optional): Variable to be shown in the pie chart. Choose from ['TECH_TYPE', 'FFF']. Defaults to 'TECH_TYPE'.
                    **pie_radius_cat (str, optional): Way of determining pie size. Choose from ['log', 'linear', 'cluster']. Defaults to 'log'.
                    **pie_show_min (int, optional): Minimum transmission capacity (GW) or flow (TWh) shown on map. Defaults to 0. Value in data unit.
                    **pie_radius_min (float, optional): Minimum width of lines, used if cat is linear or log. Defaults to 0.2. Value in data unit.
                    **pie_radius_max (float, optional): Maximum width of lines, used if cat is linear or log. Defaults to 1.4. Value in data unit.
                    **pie_cluster_values (list, optional) = The capacity groupings necessary if cat is 'cluster'. Defaults values depends on commodity. Used for the legend if defined.
                    **pie_cluster_radius (list, optional) = The radius for the corresponding capacity group if cat is cluster (has to be same size as pie_cluster_values). Used for the legend if defined. Values in data unit.
                    **pie_legend_cluster_radius (list, optional) = The legend capacity grouping if a specific legend is needed. Is handled automatically if not defined. Not used if cat is 'cluster'. 
                Background options :
                    **background_name (str, optional): Personalized name of the background (mostly useful for Custom).
                    **background_unit (str, optional): Personalized unit of the background (mostly useful for Custom).
                    **background_scale (list, optional) : Scale used for the background coloring. Defaults to (0, Max value found in results).
                    **background_scale_tick (int, optional) : A tick every x units in the background legend. Defaults to 2.
                    **background_label_show (bool, optional): Showing or not the background label on the countries. Defaults to False.
                    **background_label_fontsize (int, optional): Font size of the background labels. Defaults to 10.
            Colors additional options:
                **background_color (str, optional): Background color of the map. Defaults to 'white'.
                **regions_ext_color (str, optional): Color of regions outside the model. Defaults to '#d3d3d3'.
                **regions_model_color (str, optional): Color of regions inside the model. Defaults to 'linen'.
                **line_color (str, optional): Color of lines network. Defaults to 'green' for electricity and '#13EAC9' for hydrogen.
                **line_label_color (str, optional): Color of line labels. Defaults to 'black'.
                **generation_tech_color (dict, optional): Dictionnary of colors for each technology. Defaults to colors for electricity and hydrogen.
                **generation_fuel_color (dict, optional): Dictionnary of colors for each fuel. Defaults to colors for electricity and hydrogen.
                **background_colormap (str, optional): Personalized background colormap on the countries.
                **background_label_color (str, optional): Color of the background labels. Defaults to 'black'.
            Geography additional options:
                **coordinates_RRR_path = Path to the csv file containing the coordinates of the regions centers.
                **bypass_path = Path to the csv file containing the coordinates of 'hooks' in indirect lines, to avoid going trespassing third regions.
                **hydrogen_third_nations_path = Path to the csv file containing the coordinates of h2 import lines from third nations.
                **countries_color_path = Path to the csv file containing the personnalized colors of the countries
                **countries_background_path = Path to the csv file containing the personnalized background of the countries

        Returns:
            Tuple[Figure, Axes]: The figure and axes objects of the plot
        """
        # Find path of scenario
        idx = np.array(self.sc) == scenario
        path = np.array(self.paths)[idx][0]
        files = np.array(self.files)[idx][0]
        path = os.path.join(path, files)
        
        if hasattr(self, "_gams_system_directory"):
            return plot_map(path, scenario, year, commodity, lines, generation, background, save_fig, path_to_geofile, geo_file_region_column, 
                            system_directory=self._gams_system_directory, **kwargs)
        else:
            return plot_map(path, scenario, year, commodity, lines, generation, background, save_fig, path_to_geofile, geo_file_region_column, **kwargs)
        
    ## Reporting
    def to_iamc(self, model: str, **kwargs) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """Convert the results to IAMC data, see pybalmorel.iamc.to_iamc for the options.

        Args:
            model (str): The IAMC Model label, e.g. 'Balmorel-DTU'.

        Returns:
            Tuple[pd.DataFrame, pd.DataFrame]: The IAMC data and the Conversion Notes.
        """
        return to_iamc(self, model, **kwargs)

    def sankey_flows(self, year: int, **kwargs) -> pd.DataFrame:
        """Make the flow table of a Sankey diagram, see pybalmorel.plotting.sankey_flows for the options.

        Args:
            year (int): The year.

        Returns:
            pd.DataFrame: Columns From, To, Kind and Value; with iamc=, From, To, Kind,
                MainResults, IAMC and Difference.
        """
        return sankey_flows(self, year, **kwargs)

    def plot_sankey(self,
                    year: int,
                    scenario: str | int = 0,
                    countries: str | list[str] | None = None,
                    regions: str | list[str] | None = None,
                    areas: str | list[str] | None = None,
                    unit: str = 'TWh',
                    filter: str | None = None,
                    iamc: pd.DataFrame | Tuple[pd.DataFrame, pd.DataFrame] | None = None,
                    iamc_scenario: str | int | None = None,
                    rules: dict | None = None,
                    optiflow: dict | None = None,
                    definitions: str | Path | None = None,
                    input_data: str | Path | dict | None = None,
                    **kwargs) -> Tuple[Figure, Axes | np.ndarray]:
        """Draw a Sankey diagram of one scenario and year, or of it beside its IAMC data.

        See pybalmorel.plotting.sankey_flows for what the arguments choose, and
        pybalmorel.plotting.plot_sankey for the keyword arguments of the drawing.

        Args:
            year (int): The year.
            scenario (str | int, optional): The scenario, or its position. Defaults to 0.
            countries (str | list[str] | None, optional): Countries to cover. Defaults to None, all.
            regions (str | list[str] | None, optional): Regions to cover instead. Defaults to None.
            areas (str | list[str] | None, optional): Areas to cover instead. Defaults to None.
            unit (str, optional): Energy unit, e.g. 'TWh', 'PJ' or 'EJ/yr'. Defaults to 'TWh'.
            filter (str | None, optional): A pandas query on From, To, Kind and Value that the
                flows drawn must meet, e.g. "Kind != 'loss'". Defaults to None.
            iamc (pd.DataFrame | Tuple[pd.DataFrame, pd.DataFrame] | None, optional): IAMC data of
                these results, as to_iamc returns it, to draw beside them. Defaults to None.
            iamc_scenario (str | int | None, optional): The IAMC Scenario to draw. Defaults to
                None, the scenario's name.
            rules (dict | None, optional): Rule rows, as in to_iamc. Defaults to None.
            optiflow (dict | None, optional): OptiFlow result files, as in to_iamc. Defaults to None.
            definitions (str | Path | None, optional): Your own Definitions Snapshot. Defaults to None.
            input_data (str | Path | dict | None, optional): Input Data, as in to_iamc, to draw
                exogenous demand by its Demand Users' sectors. Defaults to None.

        Returns:
            Tuple[Figure, Axes | np.ndarray]: The figure, and its axes, or both panels' axes with iamc=.
        """
        flows = sankey_flows(self, year, scenario, countries, regions, areas, unit, filter, iamc, iamc_scenario,
                             rules, optiflow, definitions, input_data)
        if 'title' not in kwargs:
            name = self.sc[scenario] if isinstance(scenario, (int, np.integer)) else scenario
            places = countries if countries is not None else (regions if regions is not None else areas)
            places = ', '.join([places] if isinstance(places, str) else list(places)) if places is not None else None
            kwargs['title'] = ', '.join(str(part) for part in (name, places, year) if part is not None)
        return plot_sankey(flows, unit=unit, **kwargs)

    # For wrapping functions, makes it possible to add imported functions in __init__ easily
    def _existing_func_wrapper(self, function, *args, **kwargs):
        return function(self, *args, **kwargs)     


#%% ------------------------------- ###
###            2. Inputs            ###
### ------------------------------- ###

class IncFile:
    """A useful class for creating .inc-files for GAMS models
    Args:
    prefix (str): The first part of the .inc file.
    body (str): The main part of the .inc file.
    suffix (str): The last part of the .inc file.
    name (str): The name of the .inc file.
    path (str): The path to save the file, defaults to 'Balmorel/base/data'.
    """
    def __init__(self, prefix: str = '', body: str | pd.DataFrame = '', 
                 suffix: str = '', name: str = 'name', 
                 path: str = 'Balmorel/base/data/'):
        self.prefix = prefix
        self.body = body
        self.suffix = suffix
        self.name = name
        self.path = path

    def body_concat(self, df: pd.DataFrame):
        """Concatenate a body temporarily being a dataframe to another dataframe
        """
        if type(self.body) is not pd.DataFrame:
            raise TypeError("Body must be a pandas DataFrame for this to work!")

        self.body = pd.concat((self.body, df)) # perhaps make a IncFile.body.concat function.. 

    def body_prepare(self, index: list, columns: list | None = None,
                    values: str = 'Value',
                    aggfunc: str ='sum',
                    fill_value: Union[str, int] = ''):
    
        # Pivot
        if type(self.body) is not pd.DataFrame:
            raise TypeError(".inc file body needs to be a DataFrame for this to work!")

        self.body = self.body.pivot_table(index=index, columns=columns, 
                            values=values, aggfunc=aggfunc,
                            fill_value=fill_value)
        
        # Check if there are multiple levels in index and 
        # concatenate with " . "
        if hasattr(self.body.index, 'levels'):
            new_ind = pd.Series(self.body.index.get_level_values(0))
            for level in range(1, len(self.body.index.levels)):
                new_ind += ' . ' + self.body.index.get_level_values(level) 

            self.body.index = new_ind
        
        # Check if there are multiple levels in columns and 
        # concatenate with " . "
        if hasattr(self.body.columns, 'levels'):
            new_ind = pd.Series(self.body.columns.get_level_values(0))
            for level in range(1, len(self.body.columns.levels)):
                new_ind += ' . ' + self.body.columns.get_level_values(level) 

            self.body.columns = new_ind
            
        # Delete names
        self.body.columns.name = ''
        self.body.index.name = ''


    def save(self):
        if self.name[-4:] != '.inc':
            self.name += '.inc'  
       
        with open(Path(self.path) / self.name, 'w') as f:
            f.write(self.prefix)
            if type(self.body) is str:
                f.write(self.body)
            elif type(self.body) is pd.DataFrame:
                f.write(self.body.to_string())
            else:
                print('Wrong format of %s.body!'%self.name)
                print('No body written')
            f.write(self.suffix)
 
class Balmorel:
    """A class that recognises the Balmorel folder structure, can be used to run scenarios or results

    Args:
        model_folder (str): The top level folder of Balmorel, where base and the scenario folders are located
    """

    def __init__(self, model_folder: str | Path, gams_system_directory: str | None  = None):
        
        # Get GAMS system directory (the default none will make GAMS find it by itself)
        self._gams_system_directory = gams_system_directory
        
        # Get full path
        self.path = Path(model_folder)
        directories = [file.name for file in self.path.iterdir() if file.is_dir()]
        
        if 'base' not in directories:
            raise Exception(f"Incorrect Balmorel folder, couldn't find base in {self.path}")
        
        # Get scenario folders
        scenarios = [SC for SC in self.path.iterdir() if SC.is_dir() and SC.name[0] != '.']

        # Check validity of scenario folders and make list of scenarios
        self.scenarios = []
        self.input_data = {}
        for SC in scenarios:
            if (SC / 'model/Balmorel.gms').exists() and ((SC / 'model/cplex.op4').exists() or (SC / 'model/cplex.op2').exists()):
                self.scenarios.append(SC.name)
            elif SC.name == 'simex':
                # Balmorel versions before balmorelcommunity/Balmorel#57 keep simex in the top folder, skip it without a warning
                continue
            else:
                print(f'Folder {SC} not added to scenario as the necessary {SC}/model/Balmorel.gms and/or {SC}/model/cplex.op4 or {SC}/model/cplex.op2 did not exist')

    def locate_results(self, suffix_naming_only: bool = False):
        """
        Locates results, which is faster than collecting them if you just want an overview

        suffix_naming_only (bool): Defaults to False, will only name scenarios after its suffix'es if True
        """
                
        self.files = []
        self.paths = []
        self.scenario_names = []
        self.scfolder_to_scname = {}
        self.scname_to_scfolder = {}
        for SC in self.scenarios:
            path = self.path / f'{SC}/model'
            mainresults_files = pd.Series([file.name for file in path.iterdir()])
            mainresults_files = mainresults_files[(mainresults_files.str.find('MainResults') != -1) & (mainresults_files.str.find('.gdx') != -1)]
            self.files += list(mainresults_files)
            self.paths += [path]*len(mainresults_files)
            if len(mainresults_files) == 1 and not suffix_naming_only:
                self.scenario_names += [SC]
                self.scfolder_to_scname[SC] = [SC]
                self.scname_to_scfolder[SC] = SC
            else:
                mainresults_files = (
                    mainresults_files
                    .str.replace('MainResults_', '')
                    .str.replace('.gdx', '')
                )
                self.scenario_names += list(mainresults_files)
                self.scfolder_to_scname[SC] = list(mainresults_files)
                
                for scenario_name in mainresults_files:
                    self.scname_to_scfolder[scenario_name] = SC 

    def collect_results(self, suffix_naming_only: bool = False):
        """
        Collects results
        """

        self.locate_results(suffix_naming_only=suffix_naming_only)

        self.results = MainResults(files=self.files, paths=self.paths, scenario_names=self.scenario_names, system_directory=self._gams_system_directory)
            
    def run(self, scenario: str, cmd_line_options: dict = {}):
        
        # Working directory
        wk_dir = os.path.join(self.path, '%s/model'%scenario)
        
        # Add options
        ws = gams.GamsWorkspace(working_directory=wk_dir, system_directory=self._gams_system_directory)
        opt = ws.add_options()
        for key in cmd_line_options.keys():
            opt.defines[key] = cmd_line_options[key]
        
        # Run Balmorel
        try:
            job = ws.add_job_from_file('Balmorel.gms', job_name=scenario)
            job.run(opt)
        except gams.GamsExceptionExecution as e:
            exec_error = e
            print('Execution error! Check output, division by zero in OUTPUT_SUMMARY can happen and may not be a problem')
        
        # Check feasibility
        with open(os.path.join(wk_dir, '%s.lst'%scenario), 'r', encoding='latin-1') as f:
            output = pd.Series(f.readlines())

        output = output[(output.str.find('LP status') != -1) | (output.str.find('MIP status') != -1)] # Find all status
        all_feasible = output[output.str.find('infeasible') != -1].empty # Check if none are infeasible
        if not(all_feasible):
            raise Exception('Model run infeasible!')
        
        # Raise error from before
        if 'exec_error' in locals():
            raise exec_error
        
        
    def load_incfiles(self, 
                      scenario: str = 'base', 
                      cmd_line_options: dict = {},
                      use_provided_read_files: bool = True,
                      read_file: str = 'Balmorel_ReadData',
                      overwrite: bool = False):
        """Will load .inc files from the specific scenario

        Args:
            scenario (str, optional): The scenario that you . Defaults to 'base'.
            use_provided_read_files (bool, optional): Use provided Balmorel_ReadData.gms and Balmorelbb4_ReadData.inc. Defaults to True.
            read_file (str, optional): The name of the read file to be executed. Defaults to Balmorel_ReadData
            overwrite (bool, optional): Will overwrite an existing %scenario%_input_data.gdx file from a previous .load_incfiles execution 
            
        Raises:
            KeyError: _description_
        """
        
        if scenario not in self.scenarios:
            raise KeyError('%s scenario wasnt found.\nRun this Balmorel(...) class again if you just created the %s scenario.'%(scenario, scenario))
        
        
        # Path to the GAMS system directory
        model_folder = self.path / scenario / 'model'

        # Path to input .gdx file of scenario
        input_gdx = model_folder / ('%s_input_data.gdx'%scenario)
        
        if input_gdx.exists() and not(overwrite):
            ws = gams.GamsWorkspace(system_directory=self._gams_system_directory)
            db = ws.add_database_from_gdx(str((model_folder / ('%s_input_data.gdx'%scenario)).absolute()))
            self.input_data[scenario] = db
            print(
                '-'*20,
                '\nLoaded existing input data - pass "overwrite = True" if you changed data since last incfile loading\n',
                'Loaded .gdx file:\n', 
                input_gdx,
                '\n',
                '-'*20,
            )
            
        else:
            # Are you using the provided 'ReadData'-Balmorel files or a custom one?
            use_provided_read_files = True
            if use_provided_read_files:
                pkgdir = sys.modules['pybalmorel'].__path__[0]
                print('-'*150, '\npkgdir\n', pkgdir, '\n', '-'*150)
                # Copy Balmorel_ReadData and Balmorelbb4_ReadData 
                # into the model folder if there isn't one already
                for file in ['Balmorel_ReadData.gms', 'Balmorelbb4_ReadData.inc']:
                    if not (model_folder / file).exists():
                        shutil.copyfile(Path(pkgdir) / file, model_folder / file)
                        print(Path(model_folder) / file)

            # Initialize GAMS Workspace
            ws = gams.GamsWorkspace(working_directory=model_folder, 
                                    system_directory=self._gams_system_directory)

            # Set options
            opt = ws.add_options()
            opt.gdx = '%s_input_data.gdx'%scenario # Setting the output gdx name (note, could be overwritten by the cmd line options, which is intended)        

            # Add user cmd-line options
            for key in cmd_line_options.keys():
                opt.defines[key] = cmd_line_options[key]
            
            # Load the GAMS model
            model_db = ws.add_job_from_file(str((model_folder / read_file).absolute()), job_name=scenario)

            # Run the GAMS file
            model_db.run(opt)

            # Store the database (will take some minutes)
            self.input_data[scenario] = model_db.get_out_db()

    def get_input(self, symbol: str, cols: list | None = None) -> pd.DataFrame:
        """Get a certain input from the loaded input file(s) into a pandas DataFrame

        Args:
            symbol (str): The desired input, e.g. DE_VAR_T
            cols (str, optional): Specify custom columns. Defaults to pre-defined formats or domain names.

        Returns:
            pd.DataFrame: The output DataFrame
        """
        # Placeholder
        df = pd.DataFrame()
        
        for SC in self.input_data.keys():
            # Get results from each scenario
            try :
                temp = symbol_to_df(self.input_data[SC], symbol, cols)
                temp['Scenario'] = SC 
                # Put scenario in first column
                temp = temp.loc[:, ['Scenario'] + list(temp.columns[:-1])]
                # Save
                df = pd.concat((df, temp), ignore_index=True)
            
            except ValueError as e:
                print(f"{SC} raised an error while reading '{symbol}': {e}")

        return df

    def temporal_aggregation(self,
                             scenario: str, 
                             seasons: int, 
                             terms: int, 
                             method: str = 'contiguous', 
                             representation: str = 'distribution_minmax',
                             symbols_to_aggregate: dict | str = 'auto',
                             incfile_symbol_relation: dict = {},
                             excluded_incfiles: list = [],
                             overwrite: bool = False):
        """
        Do temporal aggregation of scenario, using tsam.
        If symbols_to_aggregate is 'auto' (default setting), the 
        script will try to automatically find the timeseries data.

        NOTE:   If .inc files of the scenario you want to aggregate define both
        time-related symbols AND symbols without S or T sets, this script will
        produce new .inc files that does NOT include the non-S/T dependant
        symbols. Hence, remember to copy paste those parts into the newly
        generated .inc files afterwards.
                

        Args:
           scenario (str): scenario to aggregate.
           seasons (int): amount of seasons to aggregate to 
           terms (int): amount of terms to aggregate to
           method (str, optional): Aggregation method. Defaults to 'contiguous', options are: averaging, kmeans, kmedoids, kmaxoids, hierarchical, contiguous (default) and random choice
           representation (str, optional): How to represent cluster centers. Options are: mean, medoid, maxoid, distribution, distribution_minmax (default), minmax_mean
           symbols_to_aggregate (dict | str): 'auto' for automatically finding 
            the data. Otherwise, a dictionary with keys 'SSS,TTT', 'SSS'
            and 'TTT' that each point to a list of symbols to aggregate for manual 
            choice of aggregation.
           incfile_symbol_relation (dict): if manually defining symbols to 
            aggregate, this dict must be passed too. Keys should be symbols, 
            and the values should be a list of .inc file paths, where the first one 
            will be the new .inc file with aggregated data, and the others will be 
            empty. E.g.: {'DE_VAR_T' : ['base/data/DE_VAR_T.inc',
                                        'base/data/INDIVUSERS_DE_VAR_T.inc', 
                                        '/base/data/TRANSPORT_DE_VAR_T.inc']}
           excluded_incfiles (list): A list of .inc files to exclude when saving .inc files
           overwrite (bool): whether to use existing loaded data or overwrite and load again
        """

        from .timeagg import TimeAgg

        # Create temporal aggregation class
        self.ts = TimeAgg(parent=self)

        # Collect and standardise time series input 
        self.ts.collect_and_standardise(scenario, symbols_to_aggregate, 
                                        incfile_symbol_relation, overwrite)

        # Get weights
        weights_per_region, weights_per_area =self.ts.get_weights(scenario)

        # Cluster collected time series input
        self.ts.cluster(seasons, terms, method, representation, weights_per_region, weights_per_area)

        # Prepare and save incfiles
        self.ts.save_incfiles(scenario, excluded_incfiles=excluded_incfiles)


class GUI:
    def __init__(self) -> None:
        pass
    
    # Interactive bar chart plotting
    def bar_chart(self, MainResults_instance):
        """Interactive GUI to plot bar charts from MainResults

        Args:
            MainResults_instance (class): Loaded MainResults

        Returns:
            None: An interactive GUI is opened to plot bar charts 
        """                
        from .interactive.interactive_functions import interactive_bar_chart

        return  interactive_bar_chart(MainResults_instance)  
    
    def geofilemaker():
        """Opens a GUI to interactively generate necessary .inc files for Balmorel geography

        Returns:
            None: An interactive GUI to generate geographic .inc files
        """
        from .interactive.dashboard.eel_dashboard import interactive_geofilemaker

        return interactive_geofilemaker()
    

class WEATHERYEAR:

    """A class for processing the CorRES database and creating weather year 
    data CSV and .inc files for the Balmorel model for a specific year. The year
    must be covered by every input time series, or processing raises a ValueError.

    Args:
        year (int): The year for which weather data is processed.
        config_fn (str): The configuration file name.
        output_folder (str): The folder where output files will be stored.
    """

    def __init__(self, year: int, config_fn: str, output_folder: str):
        self.year = year
        self.config_fn = config_fn
        self.output_folder = output_folder

    def get_vre_data(self):

        export_timeseries_to_xlsx(self.config_fn,self.year,self.output_folder)
        dfs,FLH=export_timeseries_to_balmorel_format(self.config_fn,self.year,self.output_folder)

    def get_vre_related_files(self):

        AAA_renewable_df,RRRAAA_renewable_df,GKFX,GGG_renewable_df=create_additional_inc(self.config_fn,self.output_folder,self.year)
    
    def get_demand_data(self):

        generate_demand_balmorel_inc_files(self.config_fn,self.year,self.output_folder)

    def get_hydro_data(self):
        create_hydro_inc(self.config_fn,self.year,self.output_folder)

    def get_reservoir_hydro(self, gams_system_directory: str | None = None):
        """Write the reservoir_hydro overrides of the weather year into the
        scenario's data (see pybalmorel.weatheryear.reservoir_hydro, ADR 0020)."""
        from .weatheryear.config_models import ReservoirHydroConfig
        from .weatheryear.reservoir_hydro import write_reservoir_hydro

        return write_reservoir_hydro(ReservoirHydroConfig.from_file(self.config_fn), self.year,
                                     self.output_folder, gams_system_directory)

    def get_cop_data(self):
        create_cop_inc(self.config_fn,self.year,self.output_folder)