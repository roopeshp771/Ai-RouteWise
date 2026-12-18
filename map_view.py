
import pydeck as pdk
import streamlit as st
import folium
import requests

from geopy.geocoders import Nominatim
from streamlit_folium import st_folium

from backend import CityTrafficCascadeResult, DeliveryAccidentRerouteResult


# ---------------------------------------
# GEOCODING: CONVERT PLACE INTO COORDINATES
# ---------------------------------------

@st.cache_data(ttl=86400)
def get_coordinates(place):

    geolocator = Nominatim(
        user_agent="routewise_route_finder"
    )

    location = geolocator.geocode(
        f"{place}, Andhra Pradesh, India",
        timeout=10
    )

    if location is None:
        raise ValueError(
            f"Location not found: {place}. Check the spelling."
        )

    return location.latitude, location.longitude


# ---------------------------------------
# GET ALTERNATIVE ROUTES USING OSRM
# ---------------------------------------

def get_routes_from_osrm(origin, destination):

    start_lat, start_lon = get_coordinates(origin)
    end_lat, end_lon = get_coordinates(destination)

    url = (
        "https://router.project-osrm.org/route/v1/driving/"
        f"{start_lon},{start_lat};{end_lon},{end_lat}"
    )

    params = {
        "alternatives": "true",
        "steps": "false",
        "geometries": "geojson",
        "overview": "full"
    }

    response = requests.get(
        url,
        params=params,
        timeout=(5, 25)
    )

    response.raise_for_status()

    data = response.json()

    if data.get("code") != "Ok":
        raise ValueError(
            "No driving routes were found for these locations."
        )

    routes = data.get("routes", [])

    if not routes:
        raise ValueError("No alternative routes were returned.")

    return routes, (start_lat, start_lon), (end_lat, end_lon)


# ---------------------------------------
# DISPLAY ROUTE MAP
# ---------------------------------------

def show_route_map(origin, destination):

    st.subheader("ROUTEWISE Route Map")

    simulate_accident = st.toggle(
        "Simulate accident on Route 1 (show alternate detours)",
        value=False,
        key=f"osm_accident_toggle_{origin}_{destination}",
    )

    try:

        with st.spinner(
            "Finding road routes using OpenStreetMap..."
        ):

            routes, start, end = get_routes_from_osrm(
                origin,
                destination
            )

        route_map = folium.Map(
            location=start,
            zoom_start=10,
            tiles="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
            attr="&copy; OpenStreetMap contributors &copy; CARTO",
        )

        # Let users switch between the light black-and-white map and street view
        folium.TileLayer(
            tiles="OpenStreetMap",
            name="Street Map (Color)",
        ).add_to(route_map)

        # Origin marker
        folium.Marker(
            location=start,
            tooltip=f"Origin: {origin}",
            popup=f"Starting point: {origin}",
            icon=folium.Icon(color="green")
        ).add_to(route_map)

        # Destination marker
        folium.Marker(
            location=end,
            tooltip=f"Destination: {destination}",
            popup=f"Destination: {destination}",
            icon=folium.Icon(color="red")
        ).add_to(route_map)

        colors = [
            "green",
            "blue",
            "orange",
            "#EAB308",
            "purple",
        ]

        st.markdown("### Available Alternative Routes")

        if simulate_accident and len(routes) >= 2:
            st.warning(
                "Accident reported on Route 1! Redirecting onto Route 2 / Route 3.",
                title="Live accident detour active",
                icon=":material/warning:",
            )
        elif simulate_accident:
            st.info(
                "Only one OSRM road route was returned here; use the City Traffic Analysis box "
                "for full multi-corridor delivery rerouting.",
                icon=":material/info:",
            )

        for index, route in enumerate(routes):

            coordinates = [
                (lat, lon)
                for lon, lat in route["geometry"]["coordinates"]
            ]

            distance_km = route["distance"] / 1000
            duration_min = route["duration"] / 60

            is_blocked = simulate_accident and index == 0
            color = "red" if is_blocked else colors[index % len(colors)]
            dash_array = "10, 8" if is_blocked else None
            route_status = "BLOCKED (Accident)" if is_blocked else (
                "DETOUR RECOMMENDED" if simulate_accident and index == 1 else "Available"
            )

            folium.PolyLine(
                locations=coordinates,
                color=color,
                weight=7 if (simulate_accident and index == 1) else 6,
                opacity=0.6 if is_blocked else 0.9,
                dash_array=dash_array,
                tooltip=f"Route {index + 1} - {route_status}",
            ).add_to(route_map)

            if is_blocked and len(coordinates) >= 2:
                accident_point = coordinates[len(coordinates) // 2]
                folium.Marker(
                    location=accident_point,
                    tooltip="Accident spot on Route 1",
                    popup="Accident reported here — take Route 2 or Route 3",
                    icon=folium.Icon(color="red", icon="exclamation-sign"),
                ).add_to(route_map)

            st.write(
                f"**Route {index + 1} ({route_status})**"
                f" | Distance: {distance_km:.2f} km"
                f" | Estimated time: {duration_min:.0f} minutes"
            )

        folium.LayerControl().add_to(route_map)

        # Zoom map to show complete journey
        route_map.fit_bounds([start, end])

        st_folium(
            route_map,
            width=None,
            height=550,
            use_container_width=True
        )

        st.caption(
            "Map style: Light Black & White (CartoDB Positron) with Street Map toggle. "
            "Routes calculated using the OSRM routing service."
        )

    except requests.Timeout:
        st.error(
            "The routing service took too long to respond. "
            "Please try again."
        )

    except requests.RequestException:
        st.error(
            "Could not connect to the routing service. "
            "Check your internet connection and try again."
        )

    except Exception as error:
        st.error(f"Unable to display routes: {error}")


# ---------------------------------------
# PYDECK MAPS FOR TRAFFIC ANALYSIS OVERLAY
# ---------------------------------------

def _compute_bounds_view(points: list[list[float]]) -> pdk.ViewState:
    """Compute a centered PyDeck ViewState covering all [lon, lat] coordinates."""
    if not points:
        return pdk.ViewState(latitude=16.512, longitude=80.644, zoom=12.2, pitch=26)
    lons = [pt[0] for pt in points]
    lats = [pt[1] for pt in points]
    center_lon = sum(lons) / len(lons)
    center_lat = sum(lats) / len(lats)
    return pdk.ViewState(latitude=center_lat, longitude=center_lon, zoom=12.2, pitch=26)


def build_traffic_cascade_deck(cascade: CityTrafficCascadeResult) -> pdk.Deck:
    """Build a glowing multi-route PyDeck map showing Route 1, Route 2, and Route 3 traffic."""
    status_colors = {
        "RECOMMENDED": [22, 163, 74, 245],       # Bright green for active clear route
        "AVOID_TRAFFIC": [220, 38, 38, 220],     # Red for full traffic
        "ACCIDENT_BLOCKED": [153, 27, 27, 235],  # Dark red for blocked road
        "STANDBY": [37, 99, 235, 210],           # Blue for secondary standby
    }
    glow_colors = {
        "RECOMMENDED": [34, 197, 94, 85],        # Neon green glow under recommended route
        "AVOID_TRAFFIC": [239, 68, 68, 65],      # Red congestion aura
        "ACCIDENT_BLOCKED": [220, 38, 38, 85],   # Red accident aura
        "STANDBY": [59, 130, 246, 55],           # Soft blue aura
    }

    glow_rows = []
    path_rows = []
    waypoint_rows = []
    label_rows = []
    all_points: list[list[float]] = [cascade["origin_coord"], cascade["destination_coord"]]

    for route in cascade["routes"]:
        path = route["path"]
        all_points.extend(path)
        eta_text = "BLOCKED" if route["eta_min"] is None else f"{route['eta_min']} min"
        status_text = route["status"].replace("_", " ")
        is_rec = route["status"] == "RECOMMENDED"

        glow_rows.append(
            {
                "path": path,
                "color": glow_colors.get(route["status"], [100, 116, 139, 55]),
                "width": 26 if is_rec else 16,
                "label": f"{route['route_label']} ({status_text})",
                "details": f"{route['corridor_name']} | Congestion: {route['congestion_pct']}%",
            }
        )
        path_rows.append(
            {
                "path": path,
                "color": status_colors.get(route["status"], [100, 116, 139, 200]),
                "width": 11 if is_rec else 7,
                "label": f"{route['route_label']} ({status_text})",
                "details": (
                    f"{route['corridor_name']} | Traffic: {route['traffic_level']} "
                    f"({route['congestion_pct']}%) | ETA: {eta_text}"
                ),
            }
        )

        # Intermediate junction nodes along each corridor
        for j_idx, pt in enumerate(path[1:-1], start=1):
            junction_name = (
                route["junctions"][j_idx]
                if j_idx < len(route["junctions"])
                else f"Junction {j_idx}"
            )
            waypoint_rows.append(
                {
                    "position": pt,
                    "color": status_colors.get(route["status"], [100, 116, 139, 200]),
                    "radius": 115 if is_rec else 80,
                    "label": f"{route['route_label']}: {junction_name}",
                    "details": f"Traffic load: {route['congestion_pct']}% ({route['traffic_level']})",
                }
            )

        midpoint = path[len(path) // 2]
        label_rows.append(
            {
                "position": midpoint,
                "text": (
                    f"★ {route['route_label']}: {eta_text} (TAKE)"
                    if is_rec
                    else f"{route['route_label']}: {route['traffic_level']} ({eta_text})"
                ),
                "color": [21, 128, 61, 255] if is_rec else [30, 41, 59, 240],
            }
        )

    halo_rows = [
        {
            "position": cascade["origin_coord"],
            "color": [34, 197, 94, 70],
            "radius": 440,
            "label": f"Origin: {cascade['origin']}",
            "details": "Trip starting point",
        },
        {
            "position": cascade["destination_coord"],
            "color": [249, 115, 22, 70],
            "radius": 440,
            "label": f"Destination: {cascade['destination']}",
            "details": "Target drop location",
        },
    ]
    marker_rows = [
        {
            "position": cascade["origin_coord"],
            "color": [22, 163, 74, 255],
            "radius": 210,
            "label": f"Origin: {cascade['origin']}",
            "details": "Trip starting point",
        },
        {
            "position": cascade["destination_coord"],
            "color": [234, 88, 12, 255],
            "radius": 210,
            "label": f"Destination: {cascade['destination']}",
            "details": "Target drop location",
        },
    ]
    marker_labels = [
        {"position": cascade["origin_coord"], "text": f"START: {cascade['origin']}", "color": [21, 128, 61, 255]},
        {"position": cascade["destination_coord"], "text": f"END: {cascade['destination']}", "color": [194, 65, 12, 255]},
    ]

    layers = [
        pdk.Layer(
            "PathLayer",
            data=glow_rows,
            get_path="path",
            get_color="color",
            get_width="width",
            width_min_pixels=8,
            pickable=False,
        ),
        pdk.Layer(
            "PathLayer",
            data=path_rows,
            get_path="path",
            get_color="color",
            get_width="width",
            width_min_pixels=4,
            pickable=True,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            data=halo_rows,
            get_position="position",
            get_fill_color="color",
            get_radius="radius",
            radius_min_pixels=14,
            pickable=False,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            data=[*waypoint_rows, *marker_rows],
            get_position="position",
            get_fill_color="color",
            get_radius="radius",
            radius_min_pixels=5,
            pickable=True,
        ),
        pdk.Layer(
            "TextLayer",
            data=[*label_rows, *marker_labels],
            get_position="position",
            get_text="text",
            get_color="color",
            get_size=13,
            get_pixel_offset=[0, -16],
            background=True,
            get_background_color=[255, 255, 255, 232],
            background_padding=[5, 3],
        ),
    ]

    return pdk.Deck(
        layers=layers,
        initial_view_state=_compute_bounds_view(all_points),
        map_style=None,
        tooltip={"text": "{label}\n{details}"},
    )


def build_delivery_reroute_deck(reroute: DeliveryAccidentRerouteResult) -> pdk.Deck:
    """Build a glowing live delivery map showing an accident block and alternate detour ways."""
    way_colors = {
        "RECOMMENDED": [22, 163, 74, 245],     # Bright green best detour
        "OPEN_ALT": [37, 99, 235, 215],        # Blue open alternative way
        "HEAVY_TRAFFIC": [234, 88, 12, 215],   # Orange heavy traffic alternative
    }
    way_glows = {
        "RECOMMENDED": [34, 197, 94, 85],
        "OPEN_ALT": [59, 130, 246, 60],
        "HEAVY_TRAFFIC": [249, 115, 22, 60],
    }

    glow_rows = []
    path_rows = [
        {
            "path": reroute["completed_segment"],
            "color": [14, 116, 144, 235],
            "width": 7,
            "label": "Completed delivery path",
            "details": f"Rider traveled from {reroute['origin']} to {reroute['rider_location_label']}",
        }
    ]
    all_points: list[list[float]] = [
        reroute["origin_coord"],
        reroute["destination_coord"],
        reroute["rider_position"],
        reroute["accident_position"],
        *reroute["completed_segment"],
        *reroute["blocked_segment"],
    ]

    if reroute["accident_on_route_1"]:
        glow_rows.append(
            {"path": reroute["blocked_segment"], "color": [239, 68, 68, 75], "width": 18}
        )
        path_rows.append(
            {
                "path": reroute["blocked_segment"],
                "color": [220, 38, 38, 225],
                "width": 7,
                "label": "BLOCKED Route 1 (Accident ahead)",
                "details": reroute["accident_label"],
            }
        )
    else:
        glow_rows.append(
            {"path": reroute["blocked_segment"], "color": [34, 197, 94, 75], "width": 22}
        )
        path_rows.append(
            {
                "path": reroute["blocked_segment"],
                "color": [22, 163, 74, 235],
                "width": 9,
                "label": "Route 1 Clear",
                "details": "No accident reported; continue on Route 1",
            }
        )

    label_rows = []
    for way in reroute["detour_ways"]:
        all_points.extend(way["path"])
        is_best = way["way_id"] == reroute["best_way_id"]
        glow_rows.append(
            {
                "path": way["path"],
                "color": way_glows.get(way["status"], [59, 130, 246, 55]),
                "width": 25 if is_best else 14,
            }
        )
        path_rows.append(
            {
                "path": way["path"],
                "color": way_colors.get(way["status"], [37, 99, 235, 200]),
                "width": 11 if is_best else 6,
                "label": way["way_label"],
                "details": (
                    f"Status: {way['status'].replace('_', ' ')} | "
                    f"{way['remaining_km']} km | ETA: {way['eta_min']} min"
                ),
            }
        )
        mid_pt = way["path"][len(way["path"]) // 2]
        label_rows.append(
            {
                "position": mid_pt,
                "text": (
                    f"★ {way['way_label'].split(':')[0]} ({way['eta_min']} min)"
                    if is_best
                    else f"{way['way_label'].split(':')[0]} ({way['eta_min']} min)"
                ),
                "color": [21, 128, 61, 255] if is_best else [30, 64, 175, 240],
            }
        )

    halo_rows = [
        {"position": reroute["rider_position"], "color": [245, 158, 11, 85], "radius": 480},
        {"position": reroute["destination_coord"], "color": [37, 99, 235, 70], "radius": 420},
    ]
    marker_rows = [
        {
            "position": reroute["origin_coord"],
            "color": [22, 163, 74, 255],
            "radius": 180,
            "label": f"Pickup Hub: {reroute['origin']}",
            "details": "Delivery starting hub",
        },
        {
            "position": reroute["rider_position"],
            "color": [245, 158, 11, 255],
            "radius": 240,
            "label": "Delivery Rider (Live Spot)",
            "details": reroute["rider_location_label"],
        },
        {
            "position": reroute["destination_coord"],
            "color": [37, 99, 235, 255],
            "radius": 200,
            "label": f"Customer Drop: {reroute['destination']}",
            "details": "Final delivery destination",
        },
    ]
    marker_labels = [
        {"position": reroute["origin_coord"], "text": f"HUB: {reroute['origin']}", "color": [21, 128, 61, 255]},
        {"position": reroute["rider_position"], "text": "DELIVERY RIDER", "color": [180, 83, 9, 255]},
        {"position": reroute["destination_coord"], "text": f"DROP: {reroute['destination']}", "color": [29, 78, 216, 255]},
    ]

    if reroute["accident_on_route_1"]:
        halo_rows.append(
            {"position": reroute["accident_position"], "color": [220, 38, 38, 95], "radius": 560}
        )
        marker_rows.append(
            {
                "position": reroute["accident_position"],
                "color": [220, 38, 38, 255],
                "radius": 260,
                "label": "ACCIDENT ZONE",
                "details": reroute["accident_label"],
            }
        )
        marker_labels.append(
            {
                "position": reroute["accident_position"],
                "text": "ACCIDENT BLOCK",
                "color": [185, 28, 28, 255],
            }
        )

    layers = [
        pdk.Layer(
            "PathLayer",
            data=glow_rows,
            get_path="path",
            get_color="color",
            get_width="width",
            width_min_pixels=8,
            pickable=False,
        ),
        pdk.Layer(
            "PathLayer",
            data=path_rows,
            get_path="path",
            get_color="color",
            get_width="width",
            width_min_pixels=4,
            pickable=True,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            data=halo_rows,
            get_position="position",
            get_fill_color="color",
            get_radius="radius",
            radius_min_pixels=14,
            pickable=False,
        ),
        pdk.Layer(
            "ScatterplotLayer",
            data=marker_rows,
            get_position="position",
            get_fill_color="color",
            get_radius="radius",
            radius_min_pixels=7,
            pickable=True,
        ),
        pdk.Layer(
            "TextLayer",
            data=[*label_rows, *marker_labels],
            get_position="position",
            get_text="text",
            get_color="color",
            get_size=13,
            get_pixel_offset=[0, -16],
            background=True,
            get_background_color=[255, 255, 255, 232],
            background_padding=[5, 3],
        ),
    ]

    return pdk.Deck(
        layers=layers,
        initial_view_state=_compute_bounds_view(all_points),
        map_style=None,
        tooltip={"text": "{label}\n{details}"},
    )
