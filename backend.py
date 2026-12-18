import json
import re
from collections import Counter
from pathlib import Path
from typing import TypedDict

from ai import ask_ai
from db import (
    RouteRecord,
    get_chat_history,
    get_routes,
    init_db,
    save_chat_message,
    save_tool_log,
)


DOCS_DIRECTORY = Path(__file__).parent / "data" / "docs"
TRAFFIC_STATUS_FILE = Path(__file__).parent / "data" / "traffic_status.json"
CHUNK_SIZE = 120
CHUNK_OVERLAP = 25
STOP_WORDS = {"the", "is", "in", "a", "to", "of", "and", "for", "on"}
TRAFFIC_DELAYS = {"LOW": 0, "MODERATE": 6, "HIGH": 15, "BLOCKED": 0}
TRAFFIC_SEVERITY = {"LOW": 1, "MODERATE": 2, "HIGH": 3, "BLOCKED": 4}
CASCADE_CONGESTION_PCT = {"LOW": 22, "MODERATE": 58, "HIGH": 92, "BLOCKED": 100}
CASCADE_DELAY_MIN = {"LOW": 0, "MODERATE": 6, "HIGH": 18, "BLOCKED": 999}
TOOL_SESSION_ID = "routewise-navigation"

# Sample city coordinates (lat, lon) for offline interactive traffic maps
CITY_LANDMARK_COORDS: dict[str, tuple[float, float]] = {
    "central station": (16.5186, 80.6199),
    "knowledge hub": (16.5120, 80.6440),
    "tech park": (16.5015, 80.6725),
    "university campus": (16.5350, 80.6310),
    "city museum": (16.5095, 80.6320),
    "botanical garden": (16.4945, 80.6540),
}


class TrafficCorridor(TypedDict):
    name: str
    level: str
    safe: bool
    safety_note: str


class RecommendedRoute(TypedDict):
    route_name: str
    mode: str
    base_time_min: int
    adjusted_time_min: int
    cost_inr: int
    transfers: int


class NavigationResult(TypedDict):
    origin: str
    destination: str
    traffic_summary: str
    safety_advisory: str
    recommended_route: RecommendedRoute
    turn_by_turn_steps: list[str]


class DocumentChunk(TypedDict):
    doc_name: str
    chunk_id: int
    text: str


class ComparisonResult(TypedDict):
    origin: str
    destination: str
    priority: str
    recommended_route_id: int
    recommendation_reason: str
    routes: list[RouteRecord]


def load_documents() -> list[tuple[str, str]]:
    """Read the local text guides in a stable filename order."""
    if not DOCS_DIRECTORY.is_dir():
        raise FileNotFoundError(f"Knowledge document folder was not found: {DOCS_DIRECTORY}")

    document_paths = sorted(DOCS_DIRECTORY.glob("*.txt"))
    if not document_paths:
        raise FileNotFoundError(f"No .txt knowledge documents found in {DOCS_DIRECTORY}")

    return [
        (path.name, path.read_text(encoding="utf-8"))
        for path in document_paths
    ]


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE,
    overlap: int = CHUNK_OVERLAP,
) -> list[str]:
    """Split text into word chunks with the requested overlap."""
    if chunk_size < 1:
        raise ValueError("Chunk size must be at least 1.")
    if overlap < 0 or overlap >= chunk_size:
        raise ValueError("Overlap must be non-negative and smaller than chunk size.")

    words = text.split()
    chunks: list[str] = []
    start = 0

    while start < len(words):
        end = start + chunk_size
        chunks.append(" ".join(words[start:end]))
        if end >= len(words):
            break
        start = end - overlap

    return chunks


def load_document_chunks() -> list[DocumentChunk]:
    """Load each guide and assign an ID to every word chunk."""
    chunks: list[DocumentChunk] = []
    for doc_name, text in load_documents():
        for chunk_id, chunk in enumerate(chunk_text(text)):
            chunks.append(
                {
                    "doc_name": doc_name,
                    "chunk_id": chunk_id,
                    "text": chunk,
                }
            )
    return chunks


def _tokenize(text: str) -> list[str]:
    """Lowercase text and split it into alphanumeric words."""
    return re.findall(r"[a-z0-9]+", text.lower())


def retrieve_relevant_chunks(
    query: str,
    top_k: int = 3,
) -> list[DocumentChunk]:
    """Rank guide chunks by query-term frequency and an exact phrase bonus."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Search query must be a non-empty string.")
    if not isinstance(top_k, int) or isinstance(top_k, bool) or top_k < 1:
        raise ValueError("top_k must be a positive integer.")

    query_words = _tokenize(query)
    query_tokens = {
        word for word in query_words if word not in STOP_WORDS
    }
    query_phrases = [
        " ".join(query_words[index:index + 2])
        for index in range(len(query_words) - 1)
    ]

    scored_chunks: list[tuple[float, DocumentChunk]] = []
    for chunk in load_document_chunks():
        chunk_words = _tokenize(chunk["text"])
        word_counts = Counter(chunk_words)
        score = float(sum(word_counts[word] for word in query_tokens))
        normalized_chunk = " ".join(chunk_words)
        if any(phrase in normalized_chunk for phrase in query_phrases):
            score += 2.0
        scored_chunks.append((score, chunk))

    ranked_chunks = sorted(
        (item for item in scored_chunks if item[0] > 0),
        key=lambda item: (-item[0], item[1]["doc_name"], item[1]["chunk_id"]),
    )
    return [chunk for _, chunk in ranked_chunks[:top_k]]


def answer_question(session_id: str, question: str) -> str:
    """Retrieve supporting guide text, ask Gemini, and save both chat turns."""
    if not isinstance(session_id, str) or not session_id.strip():
        raise ValueError("Session ID must be a non-empty string.")
    if not isinstance(question, str) or not question.strip():
        raise ValueError("Question must be a non-empty string.")

    init_db()
    previous_messages = get_chat_history(session_id)
    chunks = retrieve_relevant_chunks(question, top_k=3)
    if chunks:
        context = "\n\n".join(
            f"[Source: {chunk['doc_name']}]\n{chunk['text']}"
            for chunk in chunks
        )
    else:
        context = "No matching document excerpts were found."
    source_docs = sorted({chunk["doc_name"] for chunk in chunks})

    save_chat_message(session_id, "user", question)
    history = [
        {"role": message["role"], "content": message["message"]}
        for message in previous_messages
    ]
    reply = ask_ai(question, context=context, history=history)
    save_chat_message(
        session_id,
        "assistant",
        reply,
        source_docs=json.dumps(source_docs),
    )
    return reply


def compare_routes(
    origin: str,
    destination: str,
    priority: str,
) -> ComparisonResult:
    """Rank routes from SQLite and explain why the top route was chosen."""
    if not isinstance(origin, str) or not origin.strip():
        raise ValueError("Origin must be a non-empty string.")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("Destination must be a non-empty string.")
    if not isinstance(priority, str):
        raise ValueError("Priority must be fastest, cheapest, or fewest_transfers.")

    priority = priority.strip().lower()
    if priority not in {"fastest", "cheapest", "fewest_transfers"}:
        raise ValueError("Priority must be fastest, cheapest, or fewest_transfers.")

    origin = origin.strip()
    destination = destination.strip()
    routes = get_routes(origin, destination)
    if not routes:
        raise ValueError(
            f"No sample routes are available from {origin} to {destination}."
        )

    if priority == "fastest":
        ranked_routes = sorted(
            routes,
            key=lambda route: (route["travel_time_min"], route["id"]),
        )
    elif priority == "cheapest":
        ranked_routes = sorted(
            routes,
            key=lambda route: (route["cost_inr"], route["id"]),
        )
    else:
        ranked_routes = sorted(
            routes,
            key=lambda route: (route["transfers"], route["id"]),
        )

    winner = ranked_routes[0]
    if priority == "fastest":
        reason = (
            f"{winner['route_name']} is fastest at {winner['travel_time_min']} mins "
            f"(INR {winner['cost_inr']}, {winner['transfers']} transfer)."
        )
    elif priority == "cheapest":
        reason = (
            f"{winner['route_name']} is cheapest at INR {winner['cost_inr']} "
            f"({winner['travel_time_min']} mins, {winner['transfers']} transfer)."
        )
    else:
        reason = (
            f"{winner['route_name']} has the fewest transfers "
            f"({winner['transfers']}) at {winner['travel_time_min']} mins "
            f"(INR {winner['cost_inr']})."
        )

    return {
        "origin": origin,
        "destination": destination,
        "priority": priority,
        "recommended_route_id": winner["id"],
        "recommendation_reason": reason,
        "routes": ranked_routes,
    }


def _load_traffic_status() -> dict[str, TrafficCorridor]:
    """Load and validate the sample traffic feed before using its advisories."""
    data = json.loads(TRAFFIC_STATUS_FILE.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("corridors"), dict):
        raise ValueError("Traffic status must contain a corridors object.")

    corridors: dict[str, TrafficCorridor] = {}
    for corridor_key, value in data["corridors"].items():
        if not isinstance(corridor_key, str) or not isinstance(value, dict):
            raise ValueError("Each traffic corridor must have a name and status.")

        name = value.get("name")
        level = value.get("level")
        safe = value.get("safe")
        safety_note = value.get("safety_note")
        if (
            not isinstance(name, str)
            or not isinstance(level, str)
            or level not in TRAFFIC_DELAYS
            or not isinstance(safe, bool)
            or not isinstance(safety_note, str)
        ):
            raise ValueError(f"Traffic data for {corridor_key} is invalid.")

        corridors[corridor_key] = {
            "name": name,
            "level": level,
            "safe": safe,
            "safety_note": safety_note,
        }

    return corridors


def _format_traffic_summary(
    corridors: dict[str, TrafficCorridor],
) -> str:
    """Describe congestion and delays for the journey's sample corridors."""
    ordered_corridors = sorted(
        corridors.values(),
        key=lambda corridor: (
            -TRAFFIC_SEVERITY[corridor["level"]],
            corridor["name"],
        ),
    )
    summaries: list[str] = []
    for corridor in ordered_corridors:
        level = corridor["level"]
        if level == "LOW":
            summaries.append(f"{corridor['name']} running on time.")
        elif level == "BLOCKED":
            summaries.append(f"{corridor['name']} is BLOCKED and excluded.")
        else:
            delay = TRAFFIC_DELAYS[level]
            summaries.append(
                f"{level} congestion on {corridor['name']} "
                f"(+{delay} min delay)."
            )
    return "; ".join(summaries)


def analyze_traffic_and_navigate(
    origin: str,
    destination: str,
    priority: str = "fastest",
) -> NavigationResult:
    """Choose a safe route using sample traffic and log the recommendation."""
    if not isinstance(origin, str) or not origin.strip():
        raise ValueError("Origin must be a non-empty string.")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("Destination must be a non-empty string.")
    if not isinstance(priority, str):
        raise ValueError("Priority must be fastest, cheapest, or fewest_transfers.")

    priority = priority.strip().lower()
    if priority not in {"fastest", "cheapest", "fewest_transfers"}:
        raise ValueError("Priority must be fastest, cheapest, or fewest_transfers.")

    origin = origin.strip()
    destination = destination.strip()
    routes = get_routes(origin, destination)
    if not routes:
        raise ValueError(
            f"No sample routes are available from {origin} to {destination}."
        )

    traffic_status = _load_traffic_status()
    journey_corridors: dict[str, TrafficCorridor] = {}
    safe_routes: list[tuple[RouteRecord, TrafficCorridor, int]] = []
    for route in routes:
        corridor = traffic_status.get(route["corridor_key"])
        if corridor is None:
            raise ValueError(
                f"No traffic status is available for {route['corridor_key']}."
            )
        journey_corridors[route["corridor_key"]] = corridor

        if not corridor["safe"] or corridor["level"] == "BLOCKED":
            continue
        adjusted_time = (
            route["travel_time_min"] + TRAFFIC_DELAYS[corridor["level"]]
        )
        safe_routes.append((route, corridor, adjusted_time))

    if not safe_routes:
        raise ValueError(
            f"No safe sample routes are available from {origin} to {destination}."
        )

    if priority == "fastest":
        ranked_routes = sorted(
            safe_routes,
            key=lambda item: (item[2], item[0]["cost_inr"], item[0]["id"]),
        )
    elif priority == "cheapest":
        ranked_routes = sorted(
            safe_routes,
            key=lambda item: (item[0]["cost_inr"], item[2], item[0]["id"]),
        )
    else:
        ranked_routes = sorted(
            safe_routes,
            key=lambda item: (
                item[0]["transfers"],
                item[2],
                item[0]["cost_inr"],
                item[0]["id"],
            ),
        )

    winner, winner_corridor, adjusted_time = ranked_routes[0]
    steps = json.loads(winner["steps_json"])
    if not isinstance(steps, list) or not all(
        isinstance(step, str) and step.strip() for step in steps
    ):
        raise ValueError(f"Turn-by-turn steps for {winner['route_name']} are invalid.")
    numbered_steps = [
        f"{number}. {step.strip()}"
        for number, step in enumerate(steps, start=1)
    ]

    traffic_summary = _format_traffic_summary(journey_corridors)
    safety_notes = [
        corridor["safety_note"]
        for corridor in journey_corridors.values()
        if not corridor["safe"]
    ]
    safety_notes.append(winner_corridor["safety_note"])
    result: NavigationResult = {
        "origin": origin,
        "destination": destination,
        "traffic_summary": traffic_summary,
        "safety_advisory": " ".join(safety_notes),
        "recommended_route": {
            "route_name": winner["route_name"],
            "mode": winner["transport_mode"],
            "base_time_min": winner["travel_time_min"],
            "adjusted_time_min": adjusted_time,
            "cost_inr": winner["cost_inr"],
            "transfers": winner["transfers"],
        },
        "turn_by_turn_steps": numbered_steps,
    }

    save_tool_log(
        TOOL_SESSION_ID,
        "analyze_traffic_and_navigate",
        origin,
        destination,
        winner["id"],
        traffic_summary,
    )
    return result


class CityRouteOption(TypedDict):
    route_id: str
    route_label: str
    route_name: str
    corridor_name: str
    traffic_level: str
    congestion_pct: int
    distance_km: float
    base_time_min: int
    delay_min: int | None
    eta_min: int | None
    status: str
    reason: str
    path: list[list[float]]
    junctions: list[str]
    turn_by_turn: list[str]


class CityTrafficCascadeResult(TypedDict):
    origin: str
    destination: str
    origin_coord: list[float]
    destination_coord: list[float]
    recommended_route_id: str
    recommended_route_label: str
    recommended_route_name: str
    decision_summary: str
    cascade_steps: list[str]
    routes: list[CityRouteOption]


class DeliveryDetourWay(TypedDict):
    way_id: str
    way_label: str
    corridor_name: str
    status: str
    traffic_level: str
    remaining_km: float
    eta_min: int
    path: list[list[float]]
    directions: list[str]


class DeliveryAccidentRerouteResult(TypedDict):
    origin: str
    destination: str
    origin_coord: list[float]
    destination_coord: list[float]
    rider_progress_pct: int
    rider_position: list[float]
    rider_location_label: str
    accident_on_route_1: bool
    accident_position: list[float]
    accident_label: str
    completed_segment: list[list[float]]
    blocked_segment: list[list[float]]
    best_way_id: str
    best_way_label: str
    alert_summary: str
    detour_ways: list[DeliveryDetourWay]


def _resolve_city_pair_coords(
    origin: str,
    destination: str,
) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return (lat, lon) coordinates for known sample places or deterministic defaults."""
    start = CITY_LANDMARK_COORDS.get(origin.strip().lower(), (16.5186, 80.6199))
    end = CITY_LANDMARK_COORDS.get(destination.strip().lower(), (16.5015, 80.6725))
    if start == end:
        end = (start[0] - 0.016, start[1] + 0.048)
    return start, end


def _build_curved_path(
    start_lat_lon: tuple[float, float],
    end_lat_lon: tuple[float, float],
    lateral_offset: float,
) -> list[list[float]]:
    """Create a 5-point [lon, lat] polyline curved north, middle, or south."""
    s_lat, s_lon = start_lat_lon
    e_lat, e_lon = end_lat_lon
    d_lat = e_lat - s_lat
    d_lon = e_lon - s_lon
    length = (d_lat ** 2 + d_lon ** 2) ** 0.5 or 1.0
    # Perpendicular unit vector so alternate routes separate clearly on the map
    perp_lat = -d_lon / length
    perp_lon = d_lat / length

    points: list[list[float]] = []
    for fraction, weight in ((0.0, 0.0), (0.25, 0.72), (0.5, 1.0), (0.75, 0.72), (1.0, 0.0)):
        lat = s_lat + d_lat * fraction + perp_lat * lateral_offset * weight
        lon = s_lon + d_lon * fraction + perp_lon * lateral_offset * weight
        points.append([round(lon, 6), round(lat, 6)])
    return points


def get_default_traffic_levels(origin: str, destination: str) -> dict[str, str]:
    """Return realistic automatic Route 1/2/3 traffic levels for a city pair."""
    traffic_feed = _load_traffic_status()
    pair = (origin.strip().lower(), destination.strip().lower())

    # Named showcase city corridors with distinct automatic cascade outcomes
    preset_profiles: dict[tuple[str, str], tuple[str, str, str]] = {
        ("central station", "tech park"): (
            traffic_feed.get("express_corridor", {}).get("level", "HIGH"),
            traffic_feed.get("city_bus_corridor", {}).get("level", "MODERATE"),
            traffic_feed.get("blue_line", {}).get("level", "LOW"),
        ),
        ("university campus", "tech park"): ("HIGH", "HIGH", "LOW"),
        ("city museum", "botanical garden"): ("BLOCKED", "HIGH", "LOW"),
        ("university campus", "city museum"): ("LOW", "MODERATE", "LOW"),
        ("central station", "botanical garden"): ("HIGH", "LOW", "LOW"),
        ("tech park", "central station"): ("HIGH", "HIGH", "LOW"),
    }

    if pair in preset_profiles:
        r1, r2, r3 = preset_profiles[pair]
    else:
        # Deterministic fallback profile so every city pair gives a repeatable pattern
        rotating_profiles = (
            ("HIGH", "LOW", "LOW"),
            ("HIGH", "HIGH", "LOW"),
            ("LOW", "MODERATE", "LOW"),
            ("BLOCKED", "HIGH", "LOW"),
        )
        pair_score = sum(ord(ch) for ch in f"{pair[0]}->{pair[1]}")
        r1, r2, r3 = rotating_profiles[pair_score % len(rotating_profiles)]

    return {"route_1": r1, "route_2": r2, "route_3": r3}


def _build_city_route_templates(
    origin: str,
    destination: str,
) -> list[dict[str, object]]:
    """Build three distinct city routes (Route 1, Route 2, Route 3) for any journey."""
    start, end = _resolve_city_pair_coords(origin, destination)
    defaults = get_default_traffic_levels(origin, destination)

    r1_default = defaults["route_1"]
    r2_default = defaults["route_2"]
    r3_default = defaults["route_3"]

    return [
        {
            "route_id": "route_1",
            "route_label": "Route 1",
            "route_name": f"Route 1: Ring Road Flyover ({origin} → {destination})",
            "corridor_name": "Ring Road Flyover Corridor",
            "default_level": r1_default,
            "distance_km": 9.4,
            "base_time_min": 22,
            "path": _build_curved_path(start, end, 0.0085),
            "junctions": [
                f"{origin} Gate",
                "Ring Road Flyover Entry",
                "Central Flyover Span",
                "East Tech Signal",
                f"{destination} Drop",
            ],
            "turn_by_turn": [
                f"Start at {origin} and take the Ring Road Flyover ramp.",
                "Stay on the Ring Road express lanes past Central Flyover Span.",
                f"Exit at East Tech Signal toward {destination}.",
            ],
        },
        {
            "route_id": "route_2",
            "route_label": "Route 2",
            "route_name": f"Route 2: MG Road – Knowledge Hub ({origin} → {destination})",
            "corridor_name": "MG Road & Knowledge Hub Avenue",
            "default_level": r2_default,
            "distance_km": 10.8,
            "base_time_min": 27,
            "path": _build_curved_path(start, end, 0.0005),
            "junctions": [
                f"{origin} Gate",
                "Old Town Crossroad",
                "Knowledge Hub Circle",
                "MG Market Signal",
                f"{destination} Drop",
            ],
            "turn_by_turn": [
                f"Leave {origin} via Old Town Crossroad onto MG Road.",
                "Pass Knowledge Hub Circle and continue straight past MG Market Signal.",
                f"Turn into the main boulevard to reach {destination}.",
            ],
        },
        {
            "route_id": "route_3",
            "route_label": "Route 3",
            "route_name": f"Route 3: Canal Green Bypass ({origin} → {destination})",
            "corridor_name": "Canal Bypass & Metro Feeder Road",
            "default_level": r3_default,
            "distance_km": 12.1,
            "base_time_min": 29,
            "path": _build_curved_path(start, end, -0.0085),
            "junctions": [
                f"{origin} Gate",
                "South Feeder Junction",
                "Canal Bypass Bridge",
                "Green Corridor Link",
                f"{destination} Drop",
            ],
            "turn_by_turn": [
                f"Head south from {origin} onto South Feeder Junction.",
                "Cross Canal Bypass Bridge along the uncongested Green Corridor Link.",
                f"Follow the ring feeder directly to {destination}.",
            ],
        },
    ]


def analyze_city_traffic_cascade(
    origin: str,
    destination: str,
    traffic_overrides: dict[str, str] | None = None,
) -> CityTrafficCascadeResult:
    """Evaluate Route 1 -> Route 2 -> Route 3 in order and auto-switch on traffic."""
    if not isinstance(origin, str) or not origin.strip():
        raise ValueError("Origin must be a non-empty string.")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("Destination must be a non-empty string.")

    clean_origin = origin.strip()
    clean_destination = destination.strip()
    templates = _build_city_route_templates(clean_origin, clean_destination)
    overrides = traffic_overrides or {}

    evaluated_routes: list[CityRouteOption] = []
    cascade_steps: list[str] = []
    chosen_route: CityRouteOption | None = None

    for template in templates:
        route_id = str(template["route_id"])
        route_label = str(template["route_label"])
        raw_level = overrides.get(route_id, str(template["default_level"])).upper()
        if raw_level not in CASCADE_CONGESTION_PCT:
            raw_level = "MODERATE"

        congestion_pct = CASCADE_CONGESTION_PCT[raw_level]
        base_time = int(template["base_time_min"])

        if raw_level == "BLOCKED":
            delay_min = None
            eta_min = None
            is_clear = False
        elif raw_level == "HIGH":
            delay_min = CASCADE_DELAY_MIN[raw_level]
            eta_min = base_time + delay_min
            is_clear = False
        else:
            delay_min = CASCADE_DELAY_MIN[raw_level]
            eta_min = base_time + delay_min
            is_clear = True

        if chosen_route is None and is_clear:
            status = "RECOMMENDED"
            reason = (
                f"Selected {route_label}: {raw_level} traffic ({congestion_pct}% load), "
                f"estimated arrival in {eta_min} min."
            )
            cascade_steps.append(
                f"{route_label} ({template['corridor_name']}): {raw_level} ({congestion_pct}%) "
                f"-> Clear to drive! Take {route_label} ({eta_min} min)."
            )
        elif chosen_route is None and raw_level == "BLOCKED":
            status = "ACCIDENT_BLOCKED"
            reason = f"{route_label} is BLOCKED due to an accident or road closure."
            cascade_steps.append(
                f"{route_label} ({template['corridor_name']}): BLOCKED (100%) "
                "-> Road closed, switching to next route..."
            )
        elif chosen_route is None and raw_level == "HIGH":
            status = "AVOID_TRAFFIC"
            reason = (
                f"{route_label} has FULL TRAFFIC ({congestion_pct}% load, +{delay_min} min delay)."
            )
            cascade_steps.append(
                f"{route_label} ({template['corridor_name']}): FULL TRAFFIC ({congestion_pct}%, "
                f"+{delay_min} min) -> Too congested, checking next route..."
            )
        else:
            if raw_level == "BLOCKED":
                status = "ACCIDENT_BLOCKED"
                reason = f"{route_label} is BLOCKED."
            elif raw_level == "HIGH":
                status = "AVOID_TRAFFIC"
                reason = f"{route_label} has FULL TRAFFIC ({congestion_pct}%)."
            else:
                status = "STANDBY"
                reason = f"Backup clear option ({eta_min} min)."

        option: CityRouteOption = {
            "route_id": route_id,
            "route_label": route_label,
            "route_name": str(template["route_name"]),
            "corridor_name": str(template["corridor_name"]),
            "traffic_level": raw_level,
            "congestion_pct": congestion_pct,
            "distance_km": float(template["distance_km"]),
            "base_time_min": base_time,
            "delay_min": delay_min,
            "eta_min": eta_min,
            "status": status,
            "reason": reason,
            "path": list(template["path"]),  # type: ignore[arg-type]
            "junctions": list(template["junctions"]),  # type: ignore[arg-type]
            "turn_by_turn": list(template["turn_by_turn"]),  # type: ignore[arg-type]
        }
        evaluated_routes.append(option)
        if chosen_route is None and is_clear:
            chosen_route = option

    # Fallback if all three routes are congested or blocked
    if chosen_route is None:
        usable = [route for route in evaluated_routes if route["eta_min"] is not None]
        if usable:
            chosen_route = min(usable, key=lambda route: int(route["eta_min"] or 999))
            chosen_route["status"] = "RECOMMENDED"
            chosen_route["reason"] = (
                f"All routes have heavy traffic; {chosen_route['route_label']} has the "
                f"lowest ETA ({chosen_route['eta_min']} min)."
            )
            cascade_steps.append(
                f"All corridors congested -> Least-delayed fallback is {chosen_route['route_label']}."
            )
        else:
            chosen_route = evaluated_routes[-1]
            cascade_steps.append(
                "All three primary routes are currently blocked; wait for clearance or use local feeder."
            )

    start_lat_lon, end_lat_lon = _resolve_city_pair_coords(clean_origin, clean_destination)

    # Summarize why Route 2 or Route 3 was picked in plain English
    r1 = evaluated_routes[0]
    r2 = evaluated_routes[1]
    if chosen_route["route_id"] == "route_1":
        decision_summary = (
            f"Route 1 is clear ({r1['traffic_level']}, {r1['eta_min']} min) — stay on Route 1."
        )
    elif chosen_route["route_id"] == "route_2":
        decision_summary = (
            f"Route 1 has {r1['traffic_level']} traffic -> Switched to Route 2 "
            f"({chosen_route['eta_min']} min)."
        )
    else:
        decision_summary = (
            f"Route 1 ({r1['traffic_level']}) and Route 2 ({r2['traffic_level']}) are congested/blocked "
            f"-> Auto-routed to {chosen_route['route_label']} ({chosen_route['eta_min']} min)."
        )

    return {
        "origin": clean_origin,
        "destination": clean_destination,
        "origin_coord": [start_lat_lon[1], start_lat_lon[0]],
        "destination_coord": [end_lat_lon[1], end_lat_lon[0]],
        "recommended_route_id": chosen_route["route_id"],
        "recommended_route_label": chosen_route["route_label"],
        "recommended_route_name": chosen_route["route_name"],
        "decision_summary": decision_summary,
        "cascade_steps": cascade_steps,
        "routes": evaluated_routes,
    }


def _interpolate_along_path(
    path: list[list[float]],
    progress_pct: int,
) -> tuple[list[float], list[list[float]], list[list[float]]]:
    """Return [lon, lat] at progress_pct plus completed and remaining sub-paths."""
    if len(path) < 2:
        return path[0], path, path

    clamped = max(10, min(85, progress_pct))
    total_segments = len(path) - 1
    scaled = (clamped / 100.0) * total_segments
    seg_idx = min(total_segments - 1, int(scaled))
    local_t = scaled - seg_idx

    p1 = path[seg_idx]
    p2 = path[seg_idx + 1]
    interp = [
        round(p1[0] + (p2[0] - p1[0]) * local_t, 6),
        round(p1[1] + (p2[1] - p1[1]) * local_t, 6),
    ]

    completed = [*path[: seg_idx + 1], interp]
    remaining = [interp, *path[seg_idx + 1 :]]
    return interp, completed, remaining


def simulate_delivery_accident_reroute(
    origin: str,
    destination: str,
    rider_progress_pct: int = 45,
    accident_on_route_1: bool = True,
    route_2_traffic: bool = False,
) -> DeliveryAccidentRerouteResult:
    """Compute live detour paths when an accident occurs ahead of a delivery rider."""
    if not isinstance(origin, str) or not origin.strip():
        raise ValueError("Origin must be a non-empty string.")
    if not isinstance(destination, str) or not destination.strip():
        raise ValueError("Destination must be a non-empty string.")

    clean_origin = origin.strip()
    clean_destination = destination.strip()
    templates = _build_city_route_templates(clean_origin, clean_destination)

    route_1_path: list[list[float]] = list(templates[0]["path"])  # type: ignore[arg-type]
    route_2_path: list[list[float]] = list(templates[1]["path"])  # type: ignore[arg-type]
    route_3_path: list[list[float]] = list(templates[2]["path"])  # type: ignore[arg-type]

    rider_pos, completed_seg, blocked_seg = _interpolate_along_path(
        route_1_path, rider_progress_pct
    )
    accident_pct = min(90, max(20, rider_progress_pct + 14))
    accident_pos, _, _ = _interpolate_along_path(route_1_path, accident_pct)

    junctions: list[str] = list(templates[0]["junctions"])  # type: ignore[arg-type]
    junction_idx = min(len(junctions) - 2, max(1, (rider_progress_pct * len(junctions)) // 100))
    rider_location_label = f"Near {junctions[junction_idx]} ({rider_progress_pct}% into delivery)"
    accident_label = f"Accident & roadblock ahead near {junctions[min(len(junctions) - 1, junction_idx + 1)]}"

    start_lat_lon, end_lat_lon = _resolve_city_pair_coords(clean_origin, clean_destination)
    dest_lon_lat = [end_lat_lon[1], end_lat_lon[0]]
    orig_lon_lat = [start_lat_lon[1], start_lat_lon[0]]

    remaining_fraction = max(0.25, (100 - rider_progress_pct) / 100.0)

    # Way 1: Cut south-east from rider's current spot onto Route 2 (MG Road)
    way1_mid = route_2_path[min(len(route_2_path) - 2, max(2, len(route_2_path) // 2))]
    way1_path = [rider_pos, way1_mid, *route_2_path[-2:]]
    way1_eta = max(8, round(27 * remaining_fraction) + (14 if route_2_traffic else 2))
    way1_status = "HEAVY_TRAFFIC" if route_2_traffic else "RECOMMENDED"

    # Way 2: Cut further south from rider's current spot onto Route 3 (Canal Green Bypass)
    way2_mid = route_3_path[min(len(route_3_path) - 2, max(2, len(route_3_path) // 2))]
    way2_path = [rider_pos, way2_mid, *route_3_path[-2:]]
    way2_eta = max(10, round(29 * remaining_fraction) + 3)
    way2_status = "RECOMMENDED" if route_2_traffic else "OPEN_ALT"

    # Way 3: Inner-city service lane loop around the accident zone back to destination
    mid_lon = round((rider_pos[0] + dest_lon_lat[0]) / 2.0 + 0.004, 6)
    mid_lat = round((rider_pos[1] + dest_lon_lat[1]) / 2.0 - 0.011, 6)
    way3_path = [rider_pos, [mid_lon, mid_lat], dest_lon_lat]
    way3_eta = max(11, round(31 * remaining_fraction) + 4)

    detour_ways: list[DeliveryDetourWay] = [
        {
            "way_id": "way_1",
            "way_label": "Way 1: Detour via Route 2 (MG Road)",
            "corridor_name": "MG Road & Knowledge Hub Avenue",
            "status": way1_status,
            "traffic_level": "HIGH" if route_2_traffic else "LOW",
            "remaining_km": round(10.8 * remaining_fraction + 0.9, 1),
            "eta_min": way1_eta,
            "path": way1_path,
            "directions": [
                f"Turn right at {junctions[junction_idx]} away from the accident zone.",
                "Merge onto MG Road (Route 2) near Knowledge Hub Circle.",
                f"Continue straight to customer drop at {clean_destination}.",
            ],
        },
        {
            "way_id": "way_2",
            "way_label": "Way 2: Detour via Route 3 (Canal Bypass)",
            "corridor_name": "Canal Bypass & Metro Feeder Road",
            "status": way2_status,
            "traffic_level": "LOW",
            "remaining_km": round(12.1 * remaining_fraction + 1.2, 1),
            "eta_min": way2_eta,
            "path": way2_path,
            "directions": [
                f"Take the cross-link south from {junctions[junction_idx]} to Canal Bypass.",
                "Use the clear Green Corridor Link (Route 3) bypassing city congestion.",
                f"Approach {clean_destination} from the south feeder gate.",
            ],
        },
        {
            "way_id": "way_3",
            "way_label": "Way 3: Local Service Lane Bypass",
            "corridor_name": "Outer Service Road & Market Bypass",
            "status": "OPEN_ALT",
            "traffic_level": "MODERATE",
            "remaining_km": round(11.6 * remaining_fraction + 1.5, 1),
            "eta_min": way3_eta,
            "path": way3_path,
            "directions": [
                f"Exit {junctions[junction_idx]} onto the local two-wheeler service lane.",
                "Bypass the main signal block via Outer Service Road.",
                f"Reconnect to the final block leading to {clean_destination}.",
            ],
        },
    ]

    if not accident_on_route_1:
        best_way_id = "route_1_clear"
        best_way_label = "Continue on Route 1 (No Accident)"
        alert_summary = (
            f"Delivery rider at {rider_location_label}. Route 1 is currently open with no reported accident."
        )
    else:
        open_ways = [way for way in detour_ways if way["status"] != "HEAVY_TRAFFIC"]
        best_way = min(open_ways or detour_ways, key=lambda way: way["eta_min"])
        best_way_id = best_way["way_id"]
        best_way_label = best_way["way_label"]
        if route_2_traffic:
            alert_summary = (
                f"Accident ahead on Route 1 and heavy traffic on Way 1 (Route 2) -> "
                f"Rerouting delivery rider to {best_way_label} ({best_way['eta_min']} min)."
            )
        else:
            alert_summary = (
                f"Accident ahead on Route 1! Rerouting delivery rider from {junctions[junction_idx]} "
                f"to {best_way_label} ({best_way['eta_min']} min)."
            )

    return {
        "origin": clean_origin,
        "destination": clean_destination,
        "origin_coord": orig_lon_lat,
        "destination_coord": dest_lon_lat,
        "rider_progress_pct": rider_progress_pct,
        "rider_position": rider_pos,
        "rider_location_label": rider_location_label,
        "accident_on_route_1": accident_on_route_1,
        "accident_position": accident_pos,
        "accident_label": accident_label,
        "completed_segment": completed_seg,
        "blocked_segment": blocked_seg,
        "best_way_id": best_way_id,
        "best_way_label": best_way_label,
        "alert_summary": alert_summary,
        "detour_ways": detour_ways,
    }
