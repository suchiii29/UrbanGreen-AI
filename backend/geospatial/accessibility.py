from pathlib import Path
from time import time

import osmnx as ox
import networkx as nx
import geopandas as gpd

from backend.geospatial.park_data import (
    GREEN_SPACE_CACHE_TTL_SECONDS,
    fetch_green_spaces,
    capture_overpass_request_metadata,
    overpass_area_lock,
    overpass_request_budget,
    overpass_request_policy,
    _summarize_request_metadata,
)
from backend.timing import timed_stage

OSMNX_CACHE_TTL_SECONDS = GREEN_SPACE_CACHE_TTL_SECONDS


def _expire_stale_osmnx_cache() -> int:
    cache_dir = Path(ox.settings.cache_folder)
    if not cache_dir.is_absolute():
        cache_dir = Path.cwd() / cache_dir
    if not cache_dir.is_dir():
        return 0

    cutoff = time() - OSMNX_CACHE_TTL_SECONDS
    expired_entries = 0
    for cache_file in cache_dir.glob("*.json"):
        if (
            len(cache_file.stem) != 40
            or any(
                character not in "0123456789abcdef"
                for character in cache_file.stem
            )
        ):
            continue

        try:
            if cache_file.stat().st_mtime < cutoff:
                cache_file.unlink()
                expired_entries += 1
        except FileNotFoundError:
            continue

    return expired_entries


def calculate_accessibility(latitude, longitude, distance=3000):
    """
    Calculate walking distance from locations in a city
    to the nearest mapped green space.
    """

    timings = {}

    cache_metrics = {
        "cache_ttl_seconds": OSMNX_CACHE_TTL_SECONDS,
    }
    with timed_stage(
        "green_accessibility",
        "osm_cache_maintenance",
        timings,
        cache_metrics,
    ):
        cache_metrics["expired_entries"] = _expire_stale_osmnx_cache()

    # Step 1: Download the walking network.
    walking_metrics = {
        "http_cache_enabled": bool(ox.settings.use_cache),
    }
    green_space_metrics = {
        "http_cache_enabled": bool(ox.settings.use_cache),
    }
    with overpass_area_lock(latitude, longitude, distance):
        with overpass_request_budget():
            with timed_stage(
                "green_accessibility",
                "walking_network_download",
                timings,
                walking_metrics,
            ):
                with capture_overpass_request_metadata() as request_records:
                    with overpass_request_policy():
                        graph = ox.graph_from_point(
                            (latitude, longitude),
                            dist=distance,
                            network_type="walk",
                            simplify=True,
                        )
                walking_metrics["data_source"] = (
                    _summarize_request_metadata(request_records)
                )
                walking_metrics["node_count"] = graph.number_of_nodes()
                walking_metrics["edge_count"] = graph.number_of_edges()

            # Retrieve parks and green spaces.
            with timed_stage(
                "green_accessibility",
                "green_space_download",
                timings,
                green_space_metrics,
            ):
                parks = fetch_green_spaces(
                    latitude,
                    longitude,
                    distance,
                    cache_metrics=green_space_metrics,
                )
                green_space_metrics.setdefault(
                    "data_source",
                    _summarize_request_metadata([]),
                )
                green_space_metrics["feature_count"] = len(parks)

    if parks.empty:
        raise ValueError(
            "No green spaces were found in this study area."
        )

    # Step 3: Find a representative point inside each park.
    calculation_metrics = {
        "green_space_feature_count": len(parks),
    }
    with timed_stage(
        "green_accessibility",
        "accessibility_calculation",
        timings,
        calculation_metrics,
    ):
        park_points = parks.geometry.representative_point()

        # Step 4: Find the nearest walking-network node for each park.
        park_nodes = ox.distance.nearest_nodes(
            graph,
            X=park_points.x.to_numpy(),
            Y=park_points.y.to_numpy(),
        )

        # Remove duplicate park nodes.
        park_nodes = set(park_nodes)

        # Step 5: Convert the walking network into an undirected graph.
        walking_graph = graph.to_undirected()

        # Step 6: Calculate shortest walking distances
        # from every network node to its nearest park node.
        distances = nx.multi_source_dijkstra_path_length(
            walking_graph,
            sources=park_nodes,
            weight="length",
        )

        # Step 7: Convert network nodes into a GeoDataFrame.
        nodes = ox.graph_to_gdfs(
            graph,
            nodes=True,
            edges=False,
        )

        # Step 8: Attach walking distances.
        nodes["distance_to_park"] = nodes.index.map(
            lambda node: distances.get(node, float("inf"))
        )

        # Step 9: Classify accessibility.
        def classify_accessibility(distance):
            if distance <= 500:
                return "High"
            elif distance <= 1000:
                return "Moderate"
            else:
                return "Low"

        nodes["accessibility"] = nodes[
            "distance_to_park"
        ].apply(classify_accessibility)
        calculation_metrics["network_node_count"] = len(nodes)
        calculation_metrics["reachable_node_count"] = len(distances)

    data_sources = {
        "walking_network": walking_metrics["data_source"],
        "green_spaces": green_space_metrics["data_source"],
    }
    return nodes, parks, timings, data_sources

from backend.geospatial.accessibility_statistics import (
    calculate_accessibility_statistics,
)


def analyse_green_accessibility(latitude, longitude, distance=3000):
    """
    Run complete green-space accessibility analysis.
    """

    nodes, parks, timings, data_sources = calculate_accessibility(
        latitude=latitude,
        longitude=longitude,
        distance=distance,
    )

    with timed_stage("green_accessibility", "statistics", timings):
        statistics = calculate_accessibility_statistics(
            nodes,
            parks,
        )

    return {
        "statistics": statistics,
        "nodes": nodes,
        "parks": parks,
        "timings_seconds": timings,
        "data_sources": data_sources,
    }