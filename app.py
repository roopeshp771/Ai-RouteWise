import json
import os
import sqlite3
import time
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv, set_key
import streamlit as st
from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)
from streamlit.errors import StreamlitSecretNotFoundError

from ai import AIConfigurationError, ask_ai_with_tool, validate_gemini_api_key
from backend import (
    analyze_city_traffic_cascade,
    analyze_traffic_and_navigate,
    compare_routes,
    get_default_traffic_levels,
    retrieve_relevant_chunks,
    simulate_delivery_accident_reroute,
)
from db import (
    get_chat_history,
    get_recent_comparisons,
    save_chat_message,
    save_comparison,
    seed_routes,
)
from map_view import (
    build_delivery_reroute_deck,
    build_traffic_cascade_deck,
    show_route_map,
)


# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

CHAT_SESSION_ID = "routewise-local-demo"
APP_DIR = Path(__file__).parent
ENV_FILE = APP_DIR / ".env"
DOCS_DIRECTORY = APP_DIR / "data" / "docs"

QUICK_QUESTIONS = (
    "What is the student fare for Campus Shuttle CS-1?",
    "What are the safety rules for bus lanes?",
    "Analyze traffic from Central Station to Tech Park.",
)

NAV_ITEMS = (
    ("Route Comparator", ":material/alt_route:"),
    ("AI Transit Assistant", ":material/smart_toy:"),
    ("History & Tool Logs", ":material/history:"),
    ("City Guides", ":material/menu_book:"),
)

SAMPLE_JOURNEYS = (
    ("Central Station", "Tech Park"),
    ("University Campus", "City Museum"),
    ("University Campus", "Tech Park"),
)

KNOWN_PLACES = (
    "Central Station",
    "Tech Park",
    "University Campus",
    "City Museum",
    "Botanical Garden",
)


# --------------------------------------------------
# SESSION STATE
# --------------------------------------------------

def initialize_session_state() -> None:
    """Initialize all Streamlit session state defaults in one place."""
    defaults = {
        "splash_done": False,
        "active_section": "Route Comparator",
        "latest_comparison": None,
        "show_map": False,
        "show_osm_map": False,
        "osm_origin": "",
        "osm_destination": "",
        "quick_question": None,
        "origin_input": "",
        "destination_input": "",
        "api_key_status": None,
        "traffic_dialog_mode": "Multi-Route Traffic (R1 → R2 → R3)",
        "traffic_origin": "Central Station",
        "traffic_destination": "Tech Park",
        "traffic_manual_override": False,
        "traffic_r1_level": "HIGH",
        "traffic_r2_level": "MODERATE",
        "traffic_r3_level": "LOW",
        "delivery_progress_pct": 45,
        "delivery_accident_active": True,
        "delivery_r2_traffic": False,
    }

    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


# --------------------------------------------------
# API KEY HELPERS
# --------------------------------------------------

def _load_env_and_secret() -> None:
    """Load GEMINI_API_KEY from .env first, then fall back to Streamlit secrets."""
    if ENV_FILE.exists():
        load_dotenv(dotenv_path=ENV_FILE, override=False)

    environment_key = os.getenv("GEMINI_API_KEY", "").strip()
    if environment_key:
        return

    try:
        secret_key = st.secrets["GEMINI_API_KEY"]
    except (KeyError, StreamlitSecretNotFoundError):
        return

    if isinstance(secret_key, str) and secret_key.strip():
        os.environ["GEMINI_API_KEY"] = secret_key.strip()


def _save_api_key(raw_key: str) -> tuple[bool, str]:
    """Validate a user-entered key, activate it in-process, and persist to .env."""
    cleaned_key = raw_key.strip().strip('"').strip("'")
    if not cleaned_key:
        return False, "Please paste a Gemini API key before saving."

    os.environ["GEMINI_API_KEY"] = cleaned_key
    if not ENV_FILE.exists():
        ENV_FILE.write_text("", encoding="utf-8")
    set_key(str(ENV_FILE), "GEMINI_API_KEY", cleaned_key)

    return validate_gemini_api_key(cleaned_key)


def _friendly_ai_error(error: Exception) -> str:
    """Translate Gemini exceptions into safe, plain-English messages."""
    if (
        isinstance(error, AIConfigurationError)
        or isinstance(error, AuthenticationError)
        or (
            isinstance(error, APIStatusError)
            and error.status_code in {400, 401, 403}
        )
    ):
        return (
            "Gemini API key was missing or rejected. "
            "Open 'Gemini API key setup & status' above to save a valid key. "
            "Showing an offline local guide answer below in the meantime."
        )

    if isinstance(error, RateLimitError):
        return "Gemini is busy (rate limit). Showing an offline local guide answer below."

    if isinstance(error, APITimeoutError):
        return "The request to Gemini timed out. Showing an offline local guide answer below."

    if isinstance(error, APIConnectionError):
        return (
            "Could not connect to Gemini. "
            "Showing an offline local guide answer below."
        )

    if isinstance(error, APIStatusError):
        return "Gemini is temporarily unavailable. Showing an offline local guide answer below."

    return "Live Gemini AI is unavailable right now. Showing an offline local guide answer below."


# --------------------------------------------------
# STYLING & LIGHT B&W MAP BACKDROP
# --------------------------------------------------

_BW_CITY_MAP_SVG = """<svg xmlns="http://www.w3.org/2000/svg" width="480" height="480" viewBox="0 0 480 480">
  <rect width="480" height="480" fill="#F8FAFC"/>
  <g fill="#E2E8F0" opacity="0.30">
    <rect x="24" y="24" width="88" height="64" rx="6"/>
    <rect x="136" y="28" width="112" height="58" rx="6"/>
    <rect x="280" y="22" width="78" height="72" rx="6"/>
    <rect x="382" y="30" width="74" height="60" rx="6"/>
    <rect x="26" y="122" width="76" height="84" rx="6"/>
    <rect x="138" y="124" width="96" height="74" rx="6"/>
    <rect x="266" y="128" width="94" height="80" rx="6"/>
    <rect x="386" y="122" width="68" height="88" rx="6"/>
    <rect x="30" y="242" width="86" height="70" rx="6"/>
    <rect x="148" y="236" width="82" height="84" rx="6"/>
    <rect x="268" y="246" width="92" height="66" rx="6"/>
    <rect x="382" y="240" width="72" height="78" rx="6"/>
    <rect x="24" y="346" width="90" height="96" rx="6"/>
    <rect x="142" y="352" width="102" height="86" rx="6"/>
    <rect x="278" y="348" width="82" height="94" rx="6"/>
    <rect x="384" y="354" width="70" height="88" rx="6"/>
  </g>
  <path d="M-20 318 C 90 286, 165 348, 252 312 C 338 276, 405 328, 500 296" fill="none" stroke="#CBD5E1" stroke-width="20" stroke-linecap="round" opacity="0.34"/>
  <g stroke="#94A3B8" stroke-width="2" opacity="0.24" fill="none">
    <line x1="0" y1="106" x2="480" y2="106"/>
    <line x1="0" y1="224" x2="480" y2="224"/>
    <line x1="0" y1="334" x2="480" y2="334"/>
    <line x1="122" y1="0" x2="122" y2="480"/>
    <line x1="252" y1="0" x2="252" y2="480"/>
    <line x1="370" y1="0" x2="370" y2="480"/>
  </g>
  <g stroke="#334155" stroke-width="2.8" opacity="0.10" fill="none">
    <path d="M0 106 L122 106 L252 224 L370 224 L480 148"/>
    <path d="M122 0 L122 224 L252 334 L252 480"/>
    <path d="M0 412 L144 334 L370 334 L480 398"/>
  </g>
  <g stroke="#1E293B" stroke-width="1.4" stroke-dasharray="6 6" opacity="0.11" fill="none">
    <path d="M36 0 L122 106 L252 106 L370 224 L480 224"/>
    <path d="M370 0 L370 106 L252 224 L122 334 L122 480"/>
  </g>
  <g fill="#F8FAFC" stroke="#1E293B" stroke-width="2" opacity="0.15">
    <circle cx="122" cy="106" r="9"/>
    <circle cx="252" cy="224" r="11"/>
    <circle cx="370" cy="334" r="8"/>
  </g>
  <g fill="#1E293B" opacity="0.16">
    <circle cx="122" cy="106" r="3"/>
    <circle cx="252" cy="224" r="3.5"/>
    <circle cx="370" cy="334" r="3"/>
    <circle cx="252" cy="106" r="3"/>
    <circle cx="370" cy="224" r="3"/>
    <circle cx="122" cy="334" r="3"/>
  </g>
  <g stroke="#475569" stroke-width="1" opacity="0.12">
    <line x1="58" y1="60" x2="66" y2="60"/><line x1="62" y1="56" x2="62" y2="64"/>
    <line x1="312" y1="168" x2="320" y2="168"/><line x1="316" y1="164" x2="316" y2="172"/>
    <line x1="418" y1="280" x2="426" y2="280"/><line x1="422" y1="276" x2="422" y2="284"/>
  </g>
</svg>"""

_BW_MAP_BG_URL = f'url("data:image/svg+xml,{quote(_BW_CITY_MAP_SVG)}")'


def _inject_brand_styles() -> None:
    """Style the green/blue/red/orange/yellow UI over a subtle light B&W map backdrop."""
    css = f"""
        <style>
        @keyframes rwSpectrumFlow {{
            0% {{ background-position: 0% 50%; }}
            50% {{ background-position: 100% 50%; }}
            100% {{ background-position: 0% 50%; }}
        }}
        @keyframes rwPanelFadeIn {{
            from {{ opacity: 0; transform: translateY(8px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        @keyframes rwBadgeGlow {{
            0%, 100% {{ box-shadow: 0 0 8px rgba(34, 197, 94, 0.35); }}
            50% {{ box-shadow: 0 0 18px rgba(59, 130, 246, 0.55); }}
        }}
        @keyframes rwMapDrift {{
            0% {{ background-position: 0px 0px; }}
            50% {{ background-position: 48px 28px; }}
            100% {{ background-position: 0px 0px; }}
        }}
        [data-testid="stAppViewContainer"] {{
            background-color: #F8FAFC !important;
            background-image: {_BW_MAP_BG_URL} !important;
            background-size: 460px 460px !important;
            background-repeat: repeat !important;
            background-attachment: fixed !important;
            animation: rwMapDrift 42s ease-in-out infinite;
        }}
        [data-testid="stHeader"] {{
            background: rgba(248, 250, 252, 0.85) !important;
            backdrop-filter: blur(6px);
        }}
        .st-key-top_nav_bar {{
            background: rgba(255, 255, 255, 0.92);
            backdrop-filter: blur(8px);
            border: 1px solid #CBD5E1;
            border-radius: 14px;
            padding: 0.55rem 0.75rem;
            box-shadow: 0 8px 22px rgba(15, 23, 42, 0.08);
            margin-bottom: 0.5rem;
        }}
        .st-key-top_nav_bar button {{
            transition: transform 0.18s ease, box-shadow 0.22s ease, border-color 0.2s ease !important;
        }}
        .st-key-top_nav_bar button:hover {{
            transform: translateY(-2px);
            box-shadow: 0 6px 16px rgba(37, 99, 235, 0.24) !important;
        }}
        .st-key-nav_btn_route_comparator button {{
            border-bottom: 3px solid #16A34A !important;
        }}
        .st-key-nav_btn_ai_transit_assistant button {{
            border-bottom: 3px solid #2563EB !important;
        }}
        .st-key-nav_btn_history_\\&_tool_logs button {{
            border-bottom: 3px solid #DC2626 !important;
        }}
        .st-key-nav_btn_city_guides button {{
            border-bottom: 3px solid #EA580C !important;
        }}
        .st-key-replay_intro_btn button {{
            border-bottom: 3px solid #EAB308 !important;
        }}
        .st-key-nav_traffic_analysis_btn button {{
            background: linear-gradient(90deg, #DC2626 0%, #EA580C 100%) !important;
            color: #FFFFFF !important;
            border: 1px solid #FACC15 !important;
            font-weight: 700 !important;
            animation: rwBadgeGlow 2.6s ease-in-out infinite;
        }}
        @keyframes rwRadarPulse {{
            0% {{ transform: scale(0.95); box-shadow: 0 0 0 0 rgba(34, 197, 94, 0.75); }}
            70% {{ transform: scale(1.08); box-shadow: 0 0 0 10px rgba(34, 197, 94, 0); }}
            100% {{ transform: scale(0.95); box-shadow: 0 0 0 0 rgba(34, 197, 94, 0); }}
        }}
        @keyframes rwTrafficShimmer {{
            0% {{ background-position: 0% 50%; }}
            50% {{ background-position: 100% 50%; }}
            100% {{ background-position: 0% 50%; }}
        }}
        @keyframes rwCardSlideUp {{
            from {{ opacity: 0; transform: translateY(10px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        .rw-traffic-radar {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 0.75rem;
            padding: 0.7rem 1rem;
            border-radius: 12px;
            background: linear-gradient(120deg, #0F172A 0%, #1E293B 45%, #14532D 100%);
            background-size: 200% 200%;
            animation: rwTrafficShimmer 7s ease infinite, rwCardSlideUp 0.35s ease-out;
            color: #F8FAFC;
            border: 1px solid rgba(34, 197, 94, 0.45);
            box-shadow: 0 10px 24px rgba(15, 23, 42, 0.18);
            margin-bottom: 0.65rem;
        }}
        .rw-radar-left {{
            display: flex;
            align-items: center;
            gap: 0.6rem;
            font-weight: 700;
            font-size: 0.92rem;
        }}
        .rw-radar-dot {{
            width: 11px;
            height: 11px;
            border-radius: 999px;
            background: #22C55E;
            display: inline-block;
            animation: rwRadarPulse 1.6s infinite;
        }}
        .rw-radar-pill {{
            background: rgba(250, 204, 21, 0.18);
            border: 1px solid rgba(250, 204, 21, 0.65);
            color: #FEF08A;
            padding: 0.2rem 0.65rem;
            border-radius: 999px;
            font-size: 0.76rem;
            font-weight: 700;
            letter-spacing: 0.04em;
        }}
        .rw-load-track {{
            width: 100%;
            height: 8px;
            background: #E2E8F0;
            border-radius: 999px;
            overflow: hidden;
            margin: 0.35rem 0 0.45rem 0;
        }}
        .rw-load-fill {{
            height: 100%;
            border-radius: 999px;
            background-size: 180% 180%;
            animation: rwTrafficShimmer 3s ease infinite;
            transition: width 0.45s ease;
        }}
        .st-key-traffic_cascade_box {{
            background: linear-gradient(180deg, #F8FAFC 0%, #EFF6FF 100%);
            border: 1px solid #BFDBFE !important;
            border-left: 5px solid #2563EB !important;
            border-radius: 12px;
            animation: rwCardSlideUp 0.35s ease-out;
        }}
        .st-key-traffic_route_card_0,
        .st-key-traffic_route_card_1,
        .st-key-traffic_route_card_2 {{
            transition: transform 0.22s ease, box-shadow 0.22s ease;
            animation: rwCardSlideUp 0.4s ease-out;
        }}
        .st-key-traffic_route_card_0:hover,
        .st-key-traffic_route_card_1:hover,
        .st-key-traffic_route_card_2:hover {{
            transform: translateY(-3px);
            box-shadow: 0 10px 24px rgba(15, 23, 42, 0.12);
        }}
        .st-key-left_color_panel {{
            background: linear-gradient(145deg, #15803D 0%, #1D4ED8 26%, #B91C1C 52%, #C2410C 76%, #A16207 100%);
            background-size: 240% 240%;
            animation: rwSpectrumFlow 12s ease infinite, rwPanelFadeIn 0.45s ease-out;
            color: #FFFFFF;
            padding: 1.85rem 1.65rem;
            border-radius: 16px;
            min-height: 540px;
            border: 1.5px solid rgba(250, 204, 21, 0.72);
            box-shadow: 0 16px 36px rgba(15, 23, 42, 0.22), 0 0 24px rgba(37, 99, 235, 0.16);
        }}
        .st-key-left_color_panel h1,
        .st-key-left_color_panel h2,
        .st-key-left_color_panel h3,
        .st-key-left_color_panel p,
        .st-key-left_color_panel li,
        .st-key-left_color_panel span,
        .st-key-left_color_panel div[data-testid="stCaptionContainer"] {{
            color: #FFFFFF !important;
        }}
        .st-key-left_color_panel hr {{
            border-color: rgba(248, 250, 252, 0.35) !important;
        }}
        .st-key-right_form_panel {{
            position: relative;
            overflow: hidden;
            background-color: rgba(255, 255, 255, 0.94);
            backdrop-filter: blur(8px);
            border-radius: 16px;
            padding: 1.65rem 1.5rem 1.5rem 1.5rem;
            border: 1px solid #CBD5E1 !important;
            box-shadow: 0 12px 30px rgba(15, 23, 42, 0.09);
            animation: rwPanelFadeIn 0.35s ease-out;
        }}
        .st-key-right_form_panel::before {{
            content: "";
            position: absolute;
            top: 0;
            left: 0;
            right: 0;
            height: 5px;
            background: linear-gradient(90deg, #16A34A 0%, #2563EB 25%, #DC2626 50%, #EA580C 75%, #EAB308 100%);
        }}
        .st-key-right_form_panel button {{
            transition: transform 0.18s ease, box-shadow 0.2s ease !important;
        }}
        .st-key-right_form_panel button:hover {{
            transform: translateY(-1px);
            box-shadow: 0 4px 14px rgba(22, 163, 74, 0.24) !important;
        }}
        .rw-pill-badge {{
            display: inline-block;
            background: rgba(15, 23, 42, 0.52);
            border: 1px solid rgba(250, 204, 21, 0.85);
            color: #FEF08A;
            padding: 0.3rem 0.85rem;
            border-radius: 999px;
            font-size: 0.82rem;
            font-weight: 700;
            letter-spacing: 0.05em;
            margin-bottom: 0.85rem;
            animation: rwBadgeGlow 3s ease-in-out infinite;
        }}
        .st-key-left_feat_green,
        .st-key-left_feat_blue,
        .st-key-left_feat_red,
        .st-key-left_feat_orange,
        .st-key-left_feat_yellow {{
            background: rgba(15, 23, 42, 0.38);
            border: 1px solid rgba(248, 250, 252, 0.25);
            border-radius: 12px;
            padding: 0.65rem 0.95rem;
            transition: transform 0.22s ease, box-shadow 0.22s ease, border-color 0.22s ease, background 0.22s ease;
        }}
        .st-key-left_feat_green {{ border-left: 5px solid #22C55E; }}
        .st-key-left_feat_blue {{ border-left: 5px solid #3B82F6; }}
        .st-key-left_feat_red {{ border-left: 5px solid #EF4444; }}
        .st-key-left_feat_orange {{ border-left: 5px solid #F97316; }}
        .st-key-left_feat_yellow {{ border-left: 5px solid #FACC15; }}
        .st-key-left_feat_green:hover,
        .st-key-left_feat_blue:hover,
        .st-key-left_feat_red:hover,
        .st-key-left_feat_orange:hover,
        .st-key-left_feat_yellow:hover {{
            transform: translateY(-2px);
            background: rgba(15, 23, 42, 0.54);
            border-color: rgba(250, 204, 21, 0.88);
            box-shadow: 0 8px 20px rgba(15, 23, 42, 0.24);
        }}
        @media (prefers-reduced-motion: reduce) {{
            [data-testid="stAppViewContainer"],
            .st-key-left_color_panel,
            .st-key-right_form_panel,
            .rw-pill-badge,
            .st-key-nav_traffic_analysis_btn button,
            .rw-traffic-radar,
            .rw-radar-dot,
            .rw-load-fill,
            .st-key-traffic_cascade_box,
            .st-key-traffic_route_card_0,
            .st-key-traffic_route_card_1,
            .st-key-traffic_route_card_2 {{
                animation: none !important;
            }}
            .st-key-top_nav_bar button,
            .st-key-right_form_panel button,
            .st-key-left_feat_green,
            .st-key-left_feat_blue,
            .st-key-left_feat_red,
            .st-key-left_feat_orange,
            .st-key-left_feat_yellow {{
                transition: none !important;
            }}
        }}
        </style>
    """
    st.html(css)


# --------------------------------------------------
# 4-SECOND OVERLAPPING SPLASH SCREEN
# --------------------------------------------------

def _render_splash_overlay() -> None:
    """Show a 4-second overlapping loading screen with green/blue/red/orange/yellow tiles."""
    splash_slot = st.empty()
    with splash_slot.container():
        splash_css = f"""
            <style>
            @keyframes rwSpectrumShift {{
                0% {{ background-position: 0% 50%; }}
                50% {{ background-position: 100% 50%; }}
                100% {{ background-position: 0% 50%; }}
            }}
            @keyframes rwLocBounce {{
                0%, 100% {{ transform: translateY(0px) scale(1); }}
                50% {{ transform: translateY(-6px) scale(1.06); }}
            }}
            @keyframes rwFadeUp {{
                from {{ opacity: 0; transform: translateY(10px); }}
                to {{ opacity: 1; transform: translateY(0); }}
            }}
            [data-testid="stAppViewContainer"] {{
                background-color: #F8FAFC !important;
                background-image: {_BW_MAP_BG_URL} !important;
                background-size: 460px 460px !important;
                background-repeat: repeat !important;
            }}
            .st-key-splash_hero_card {{
                background: linear-gradient(135deg, #15803D 0%, #1D4ED8 26%, #B91C1C 52%, #C2410C 76%, #A16207 100%);
                background-size: 240% 240%;
                animation: rwSpectrumShift 4s ease infinite, rwFadeUp 0.45s ease-out;
                color: #FFFFFF;
                border-radius: 22px;
                padding: 2.1rem 1.85rem 1.85rem 1.85rem;
                text-align: center;
                border: 2px solid rgba(250, 204, 21, 0.78);
                box-shadow: 0 24px 55px rgba(15, 23, 42, 0.36), 0 0 28px rgba(37, 99, 235, 0.24);
                margin: 0.75rem auto;
                max-width: 880px;
            }}
            .st-key-splash_hero_card h1,
            .st-key-splash_hero_card p,
            .st-key-splash_hero_card span,
            .st-key-splash_hero_card div[data-testid="stCaptionContainer"] {{
                color: #FFFFFF !important;
            }}
            .st-key-splash_loc_tile_0,
            .st-key-splash_loc_tile_1,
            .st-key-splash_loc_tile_2,
            .st-key-splash_loc_tile_3,
            .st-key-splash_loc_tile_4 {{
                background: rgba(15, 23, 42, 0.44);
                border-radius: 16px;
                padding: 0.85rem 0.45rem;
                text-align: center;
                transition: transform 0.2s ease, box-shadow 0.2s ease;
                animation: rwLocBounce 1.5s ease-in-out infinite;
            }}
            .st-key-splash_loc_tile_0 {{
                border: 2px solid #22C55E;
                box-shadow: 0 8px 20px rgba(22, 163, 74, 0.40);
                animation-delay: 0s;
            }}
            .st-key-splash_loc_tile_1 {{
                border: 2px solid #3B82F6;
                box-shadow: 0 8px 20px rgba(37, 99, 235, 0.40);
                animation-delay: 0.15s;
            }}
            .st-key-splash_loc_tile_2 {{
                border: 2px solid #EF4444;
                box-shadow: 0 8px 20px rgba(220, 38, 38, 0.40);
                animation-delay: 0.3s;
            }}
            .st-key-splash_loc_tile_3 {{
                border: 2px solid #F97316;
                box-shadow: 0 8px 20px rgba(234, 88, 12, 0.40);
                animation-delay: 0.45s;
            }}
            .st-key-splash_loc_tile_4 {{
                border: 2px solid #FACC15;
                box-shadow: 0 8px 20px rgba(234, 179, 8, 0.40);
                animation-delay: 0.6s;
            }}
            .st-key-splash_loc_tile_0:hover,
            .st-key-splash_loc_tile_1:hover,
            .st-key-splash_loc_tile_2:hover,
            .st-key-splash_loc_tile_3:hover,
            .st-key-splash_loc_tile_4:hover {{
                transform: translateY(-4px) scale(1.05);
            }}
            .st-key-splash_loc_tile_0 h2,
            .st-key-splash_loc_tile_1 h2,
            .st-key-splash_loc_tile_2 h2,
            .st-key-splash_loc_tile_3 h2,
            .st-key-splash_loc_tile_4 h2 {{
                font-size: 2.15rem !important;
                margin: 0 !important;
                line-height: 1.2 !important;
            }}
            </style>
        """
        st.html(splash_css)

        location_tiles = (
            (":green[:material/location_on:]", "Origin Pin"),
            (":blue[:material/my_location:]", "Live GPS"),
            (":red[:material/alt_route:]", "Fast Route"),
            (":orange[:material/directions_transit:]", "Transit Hub"),
            (":yellow[:material/share_location:]", "Destination"),
        )

        with st.container(key="splash_hero_card"):
            icon_cols = st.columns(5, gap="small")
            for idx, (icon_md, tile_label) in enumerate(location_tiles):
                with icon_cols[idx]:
                    with st.container(key=f"splash_loc_tile_{idx}"):
                        st.markdown(f"## {icon_md}", text_alignment="center")
                        st.markdown(f"**{tile_label}**", text_alignment="center")

            st.space("small")
            st.markdown(
                "# ROUTEWISE",
                text_alignment="center",
            )
            st.markdown(
                "**Find the Smarter Way Across the City** · *Loading interactive transit workspace...*",
                text_alignment="center",
            )

        progress_col_left, progress_col_mid, progress_col_right = st.columns([1, 2, 1])
        with progress_col_mid:
            progress_bar = st.progress(0, text="Loading ROUTEWISE location workspace...")

    # Smooth 4.0 second loading sequence before entering the split workspace
    total_steps = 20
    for step in range(1, total_steps + 1):
        time.sleep(0.2)
        percent = int((step / total_steps) * 100)
        progress_bar.progress(
            percent,
            text=f"Loading ROUTEWISE... {percent}%",
        )

    st.session_state["splash_done"] = True
    splash_slot.empty()
    st.rerun()


# --------------------------------------------------
# INTERACTIVE NAVIGATION BAR
# --------------------------------------------------

def _navigate_to(section_name: str) -> None:
    """Switch the active workspace view."""
    st.session_state["active_section"] = section_name


def _replay_splash() -> None:
    """Reset the splash flag so the 4-second intro screen plays again."""
    st.session_state["splash_done"] = False


def _sync_default_traffic_for_pair() -> None:
    """Refresh Route 1/2/3 traffic levels automatically when city origin/destination change."""
    st.session_state["traffic_manual_override"] = False
    origin = st.session_state.get("traffic_origin", "").strip()
    destination = st.session_state.get("traffic_destination", "").strip()
    if origin and destination and origin.lower() != destination.lower():
        defaults = get_default_traffic_levels(origin, destination)
        st.session_state["traffic_r1_level"] = defaults["route_1"]
        st.session_state["traffic_r2_level"] = defaults["route_2"]
        st.session_state["traffic_r3_level"] = defaults["route_3"]


def _swap_traffic_cities() -> None:
    """Swap city origin and destination in the traffic box and recompute traffic."""
    orig = st.session_state.get("traffic_origin", "")
    dest = st.session_state.get("traffic_destination", "")
    st.session_state["traffic_origin"] = dest
    st.session_state["traffic_destination"] = orig
    _sync_default_traffic_for_pair()


def _enable_manual_traffic_override() -> None:
    """Mark manual override active when user adjusts Route 1/2/3 traffic directly."""
    st.session_state["traffic_manual_override"] = True


def _apply_traffic_preset(r1: str, r2: str, r3: str) -> None:
    """Apply a custom traffic level across Route 1, Route 2, and Route 3."""
    st.session_state["traffic_manual_override"] = True
    st.session_state["traffic_r1_level"] = r1
    st.session_state["traffic_r2_level"] = r2
    st.session_state["traffic_r3_level"] = r3


def _sync_traffic_journey(default_mode: str | None = None) -> None:
    """Sync the dialog origin/destination and mode from the active comparator inputs."""
    if default_mode:
        st.session_state["traffic_dialog_mode"] = default_mode

    current_origin = st.session_state.get("origin_input", "").strip()
    current_destination = st.session_state.get("destination_input", "").strip()
    if current_origin and current_destination and current_origin.lower() != current_destination.lower():
        st.session_state["traffic_origin"] = current_origin
        st.session_state["traffic_destination"] = current_destination
    _sync_default_traffic_for_pair()


@st.dialog("City traffic analysis & smart rerouting", width="large", icon=":material/traffic:")
def _open_traffic_analysis_dialog() -> None:
    """Render an overlapping city traffic analysis & delivery accident rerouting box."""
    mode = st.segmented_control(
        "Traffic analysis mode",
        [
            "Multi-Route Traffic (R1 → R2 → R3)",
            "Delivery Boy Accident Rerouting",
        ],
        key="traffic_dialog_mode",
        label_visibility="collapsed",
        width="stretch",
    )
    if not mode:
        mode = "Multi-Route Traffic (R1 → R2 → R3)"

    place_options = list(KNOWN_PLACES)
    for custom_place in (
        st.session_state.get("traffic_origin", ""),
        st.session_state.get("traffic_destination", ""),
    ):
        if custom_place and custom_place not in place_options:
            place_options.append(custom_place)

    if st.session_state.get("traffic_origin") not in place_options:
        st.session_state["traffic_origin"] = place_options[0]
    if st.session_state.get("traffic_destination") not in place_options:
        st.session_state["traffic_destination"] = place_options[1]

    col_orig, col_dest, col_swap = st.columns([5, 5, 1.4], vertical_alignment="bottom")
    origin = col_orig.selectbox(
        "City origin",
        place_options,
        key="traffic_origin",
        on_change=_sync_default_traffic_for_pair,
    )
    destination = col_dest.selectbox(
        "City destination",
        place_options,
        key="traffic_destination",
        on_change=_sync_default_traffic_for_pair,
    )
    col_swap.button(
        "Swap",
        icon=":material/swap_horiz:",
        key="traffic_swap_btn",
        width="stretch",
        on_click=_swap_traffic_cities,
    )

    if origin.lower() == destination.lower():
        st.warning(
            "Origin and destination are the same. Pick two different locations to analyze routes.",
            icon=":material/warning:",
        )
        return

    if mode == "Multi-Route Traffic (R1 → R2 → R3)":
        # Directly compute live city traffic cascade for the selected origin & destination
        if st.session_state.get("traffic_manual_override"):
            overrides: dict[str, str] | None = {
                "route_1": str(st.session_state.get("traffic_r1_level", "HIGH")),
                "route_2": str(st.session_state.get("traffic_r2_level", "MODERATE")),
                "route_3": str(st.session_state.get("traffic_r3_level", "LOW")),
            }
        else:
            overrides = None

        cascade = analyze_city_traffic_cascade(
            origin,
            destination,
            traffic_overrides=overrides,
        )

        # Animated live traffic radar banner
        st.html(
            f"""
            <div class="rw-traffic-radar">
                <div class="rw-radar-left">
                    <span class="rw-radar-dot"></span>
                    <span>LIVE CITY TRAFFIC RADAR: {origin} → {destination}</span>
                </div>
                <span class="rw-radar-pill">AUTO-SELECTED: {cascade['recommended_route_label'].upper()}</span>
            </div>
            """
        )

        st.success(
            cascade["decision_summary"],
            title=f"Recommended: Take {cascade['recommended_route_label']}",
            icon=":material/alt_route:",
        )

        # Interactive glowing multi-route city map shown immediately
        st.pydeck_chart(
            build_traffic_cascade_deck(cascade),
            height=340,
            key="traffic_cascade_map",
            alt=(
                f"City traffic map from {origin} to {destination} comparing Route 1, "
                f"Route 2, and Route 3, highlighting {cascade['recommended_route_label']}."
            ),
        )
        st.caption(
            "Map colors: Glowing Green = Recommended clear route | Red = Full traffic or blocked | "
            "Blue = Backup clear route. Hover over any route or junction for live details."
        )

        # Automatic cascade decision flow (Route 1 -> Route 2 -> Route 3)
        with st.container(key="traffic_cascade_box", border=True):
            st.markdown("**Automatic cascade decision (Route 1 → Route 2 → Route 3)**")
            for idx, step_text in enumerate(cascade["cascade_steps"], start=1):
                st.markdown(f"{idx}. {step_text}")

        # 3 animated route cards with congestion load bars
        card_cols = st.columns(3)
        for idx, route in enumerate(cascade["routes"]):
            with card_cols[idx].container(
                key=f"traffic_route_card_{idx}",
                border=True,
                height="stretch",
            ):
                st.markdown(f"**{route['route_label']}**")
                if route["status"] == "RECOMMENDED":
                    st.badge("RECOMMENDED", icon=":material/check_circle:", color="green")
                elif route["status"] == "ACCIDENT_BLOCKED":
                    st.badge("ACCIDENT BLOCKED", icon=":material/block:", color="red")
                elif route["status"] == "AVOID_TRAFFIC":
                    st.badge("FULL TRAFFIC — SKIP", icon=":material/traffic:", color="orange")
                else:
                    st.badge("BACKUP CLEAR", icon=":material/shield:", color="blue")

                st.caption(route["corridor_name"])
                eta_label = "Blocked" if route["eta_min"] is None else f"{route['eta_min']} min"
                st.metric(
                    f"Traffic: {route['traffic_level']} ({route['congestion_pct']}%)",
                    eta_label,
                    delta=(
                        f"+{route['delay_min']} min delay"
                        if route["delay_min"] and route["delay_min"] > 0
                        else ("Road closed" if route["eta_min"] is None else "On time")
                    ),
                    delta_color="inverse" if route["eta_min"] is None or (route["delay_min"] or 0) > 0 else "normal",
                )

                bar_gradient = (
                    "linear-gradient(90deg, #16A34A, #22C55E)"
                    if route["traffic_level"] == "LOW"
                    else (
                        "linear-gradient(90deg, #D97706, #F59E0B)"
                        if route["traffic_level"] == "MODERATE"
                        else "linear-gradient(90deg, #DC2626, #EF4444)"
                    )
                )
                st.html(
                    f'<div class="rw-load-track">'
                    f'<div class="rw-load-fill" style="width: {route["congestion_pct"]}%; background: {bar_gradient};"></div>'
                    f'</div>'
                )
                st.caption(f"Distance: {route['distance_km']} km · Load: {route['congestion_pct']}%")

        # Optional manual traffic simulation tucked cleanly in an expander below
        sim_expander = st.expander(
            "Simulate custom traffic / roadblock override (optional)",
            expanded=False,
            on_change="rerun",
        )
        if sim_expander.open:
            with sim_expander:
                level_options = ["LOW", "MODERATE", "HIGH", "BLOCKED"]
                ctrl_cols = st.columns(3)
                ctrl_cols[0].segmented_control(
                    "Route 1 traffic",
                    level_options,
                    key="traffic_r1_level",
                    width="stretch",
                    on_change=_enable_manual_traffic_override,
                )
                ctrl_cols[1].segmented_control(
                    "Route 2 traffic",
                    level_options,
                    key="traffic_r2_level",
                    width="stretch",
                    on_change=_enable_manual_traffic_override,
                )
                ctrl_cols[2].segmented_control(
                    "Route 3 traffic",
                    level_options,
                    key="traffic_r3_level",
                    width="stretch",
                    on_change=_enable_manual_traffic_override,
                )
                with st.container(horizontal=True):
                    st.button(
                        "Route 1 full → Route 2",
                        key="preset_r1_full",
                        type="secondary",
                        on_click=_apply_traffic_preset,
                        args=("HIGH", "LOW", "LOW"),
                    )
                    st.button(
                        "Route 1 & 2 full → Route 3",
                        key="preset_r1_r2_full",
                        type="secondary",
                        on_click=_apply_traffic_preset,
                        args=("HIGH", "HIGH", "LOW"),
                    )
                    st.button(
                        "Reset to live city feed",
                        key="preset_reset_live",
                        type="tertiary",
                        on_click=_sync_default_traffic_for_pair,
                    )

    else:
        st.html(
            f"""
            <div class="rw-traffic-radar">
                <div class="rw-radar-left">
                    <span class="rw-radar-dot" style="background: #F59E0B;"></span>
                    <span>DELIVERY REROUTE RADAR: {origin} → {destination}</span>
                </div>
                <span class="rw-radar-pill">LIVE ACCIDENT DETOUR</span>
            </div>
            """
        )

        rider_progress = st.slider(
            "Delivery boy progress along Route 1 (%)",
            min_value=15,
            max_value=80,
            step=5,
            key="delivery_progress_pct",
        )
        with st.container(horizontal=True):
            accident_active = st.toggle(
                "Accident occurs ahead on Route 1",
                key="delivery_accident_active",
            )
            r2_traffic = st.toggle(
                "Route 2 also has heavy traffic (auto-switch to Route 3)",
                key="delivery_r2_traffic",
            )

        reroute = simulate_delivery_accident_reroute(
            origin,
            destination,
            rider_progress_pct=rider_progress,
            accident_on_route_1=accident_active,
            route_2_traffic=r2_traffic,
        )

        if reroute["accident_on_route_1"]:
            st.error(
                reroute["alert_summary"],
                title="Accident detected — Showing different ways to reach destination",
                icon=":material/car_crash:",
            )
        else:
            st.success(
                reroute["alert_summary"],
                title="Active delivery corridor clear",
                icon=":material/local_shipping:",
            )

        st.pydeck_chart(
            build_delivery_reroute_deck(reroute),
            height=350,
            key="delivery_reroute_map",
            alt=(
                f"Delivery rider rerouting map from {origin} to {destination} showing "
                f"rider position, accident block, and alternate detour ways."
            ),
        )
        st.caption(
            "Map legend: Amber pin = Delivery Rider | Red pin & line = Accident Block on Route 1 | "
            "Glowing Green line = Best detour way | Blue lines = Other open ways to reach destination."
        )

        st.markdown("**Different ways to reach the destination from rider's spot**")
        way_cols = st.columns(3)
        for idx, way in enumerate(reroute["detour_ways"]):
            with way_cols[idx].container(
                key=f"traffic_route_card_{idx}",
                border=True,
                height="stretch",
            ):
                st.markdown(f"**{way['way_label']}**")
                if way["way_id"] == reroute["best_way_id"]:
                    st.badge("FASTEST DETOUR", icon=":material/directions:", color="green")
                elif way["status"] == "HEAVY_TRAFFIC":
                    st.badge("HEAVY TRAFFIC", icon=":material/warning:", color="orange")
                else:
                    st.badge("OPEN ALTERNATE", icon=":material/alt_route:", color="blue")

                st.metric(
                    f"Traffic: {way['traffic_level']}",
                    f"{way['eta_min']} min",
                    delta=f"{way['remaining_km']} km left",
                    delta_color="off",
                )
                for step_num, direction in enumerate(way["directions"], start=1):
                    st.caption(f"{step_num}. {direction}")

    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button("Close overlay", icon=":material/close:", key="close_traffic_dialog_btn"):
            st.rerun()


def _render_navigation_bar() -> None:
    """Render interactive navigation buttons at the top of the app."""
    active_section = st.session_state["active_section"]

    with st.container(key="top_nav_bar", horizontal=True, vertical_alignment="center"):
        for label, icon in NAV_ITEMS:
            button_type = "primary" if active_section == label else "secondary"
            st.button(
                label,
                icon=icon,
                type=button_type,
                key=f"nav_btn_{label.lower().replace(' ', '_')}",
                on_click=_navigate_to,
                args=(label,),
            )

        if st.button(
            "Traffic Analysis",
            icon=":material/traffic:",
            type="secondary",
            key="nav_traffic_analysis_btn",
        ):
            _sync_traffic_journey()
            _open_traffic_analysis_dialog()

        st.space("stretch")
        st.button(
            "Replay intro",
            icon=":material/replay:",
            type="tertiary",
            key="replay_intro_btn",
            on_click=_replay_splash,
        )


# --------------------------------------------------
# LEFT LIGHT COLOR PANEL
# --------------------------------------------------

def _render_left_color_panel() -> None:
    """Render the left soft light-colored panel with dark readable text."""
    active_section = st.session_state["active_section"]
    has_key = bool(os.getenv("GEMINI_API_KEY", "").strip())

    section_descriptions = {
        "Route Comparator": (
            "Enter your origin and destination on the right-hand form to compare "
            "Metro, Express Bus, City Bus, and Shuttle options in seconds."
        ),
        "AI Transit Assistant": (
            "Ask transit, fare, or traffic questions grounded in the ROUTEWISE city "
            "guides, or configure your Gemini API key directly from the setup panel."
        ),
        "History & Tool Logs": (
            "Review recent route comparisons and saved conversation messages stored "
            "in the local SQLite database."
        ),
        "City Guides": (
            "Explore all six local transit, fare, road map, traffic rule, and tourist "
            "destination guide documents."
        ),
    }

    with st.container(key="left_color_panel"):
        st.html(
            '<div class="rw-pill-badge">SMART CITY TRANSIT SUITE</div>'
        )
        st.title("ROUTEWISE", anchor=False)
        st.markdown("### Find the Smarter Way Across the City")
        st.markdown(section_descriptions.get(active_section, ""))

        with st.container(key="left_feat_green"):
            st.markdown(
                ":green[:material/alt_route:] **Fastest, Cheapest & Fewest Transfers**\n\n"
                "Compare sample city transit routes with instant metrics and charts."
            )
        with st.container(key="left_feat_blue"):
            st.markdown(
                ":blue[:material/map:] **Light B&W Interactive Map**\n\n"
                "Clean monochrome base maps with multi-color alternative route overlays."
            )
        with st.container(key="left_feat_red"):
            st.markdown(
                ":red[:material/traffic:] **City Traffic Analysis & Accident Rerouting**\n\n"
                "Auto-switch Route 1 → Route 2 → Route 3 and reroute delivery riders around accidents."
            )
        with st.container(key="left_feat_orange"):
            st.markdown(
                ":orange[:material/smart_toy:] **AI Transit & Traffic Assistant**\n\n"
                "Grounded in 6 city guides with traffic-aware turn-by-turn navigation."
            )
        with st.container(key="left_feat_yellow"):
            st.markdown(
                ":yellow[:material/directions_transit:] **Popular Corridors**\n\n"
                "Central Station → Tech Park · University Campus → City Museum"
            )

        key_label = "API Key Loaded" if has_key else "Offline Guide Mode"
        st.caption(f"Active view: {active_section} · AI status: {key_label}")


# --------------------------------------------------
# CHAT MESSAGE & OFFLINE FALLBACK
# --------------------------------------------------

def _show_chat_message(message: dict[str, str]) -> None:
    """Render one saved chat message and its source citations."""
    with st.chat_message(message["role"]):
        st.markdown(message["message"])

        if message["role"] == "assistant" and message["source_docs"]:
            try:
                source_names = json.loads(message["source_docs"])
            except json.JSONDecodeError:
                source_names = []

            if isinstance(source_names, list) and source_names:
                st.caption("Sources: " + ", ".join(source_names))


def _extract_places_for_offline_tool(question: str) -> tuple[str, str] | None:
    """Find two known sample places in a navigation/traffic question."""
    lowered = question.lower()
    if not any(
        word in lowered
        for word in ("traffic", "navigate", "navigation", "route", "way", "from")
    ):
        return None

    found = [
        (lowered.index(place.lower()), place)
        for place in KNOWN_PLACES
        if place.lower() in lowered
    ]
    found.sort(key=lambda item: item[0])
    if len(found) >= 2:
        return found[0][1], found[1][1]
    return None


def _build_offline_fallback_reply(
    question: str,
    chunks: list[dict[str, object]],
) -> tuple[str, list[str], bool]:
    """Generate a clearly labeled offline local answer when Gemini is unavailable."""
    pair = _extract_places_for_offline_tool(question)
    if pair is not None:
        origin, destination = pair
        priority = "fastest"
        if "cheap" in question.lower() or "fare" in question.lower():
            priority = "cheapest"
        elif "transfer" in question.lower():
            priority = "fewest_transfers"

        try:
            nav = analyze_traffic_and_navigate(origin, destination, priority)
            rec = nav["recommended_route"]
            steps_md = "\n".join(nav["turn_by_turn_steps"])
            reply = (
                f"**Offline Local Traffic & Navigation Result** "
                f"*(Configure a valid Gemini API key above for full AI chat)*\n\n"
                f"- **Route:** {rec['route_name']} ({rec['mode']})\n"
                f"- **Estimated time:** {rec['adjusted_time_min']} min "
                f"(base {rec['base_time_min']} min)\n"
                f"- **Fare:** INR {rec['cost_inr']} | **Transfers:** {rec['transfers']}\n"
                f"- **Traffic summary:** {nav['traffic_summary']}\n"
                f"- **Safety advisory:** {nav['safety_advisory']}\n\n"
                f"**Turn-by-turn steps:**\n{steps_md}"
            )
            return reply, ["traffic_status.json"], True
        except ValueError:
            pass

    if chunks:
        excerpts = "\n\n".join(
            f"**[{chunk['doc_name']}]**\n{chunk['text']}"
            for chunk in chunks[:2]
        )
        sources = sorted({str(chunk["doc_name"]) for chunk in chunks})
        reply = (
            "**Offline Local Guide Excerpts** "
            "*(Configure a valid Gemini API key above for summarized AI answers)*\n\n"
            f"{excerpts}"
        )
        return reply, sources, False

    return (
        "No matching ROUTEWISE local city guide excerpts were found for that question. "
        "Try asking about Campus Shuttle CS-1 fares, bus lane safety rules, or "
        "traffic from Central Station to Tech Park.",
        [],
        False,
    )


# --------------------------------------------------
# ROUTE COMPARATOR + OPENSTREETMAP (RIGHT FORM)
# --------------------------------------------------

def _fill_preset_journey(origin: str, destination: str) -> None:
    """Populate the origin and destination inputs from a preset button."""
    st.session_state["origin_input"] = origin
    st.session_state["destination_input"] = destination


def _swap_journey_inputs() -> None:
    """Swap current origin and destination input values."""
    current_origin = st.session_state.get("origin_input", "")
    current_destination = st.session_state.get("destination_input", "")
    st.session_state["origin_input"] = current_destination
    st.session_state["destination_input"] = current_origin


def _jump_to_ai_with_journey(origin: str, destination: str) -> None:
    """Switch to the AI Assistant and queue a traffic analysis question."""
    st.session_state["active_section"] = "AI Transit Assistant"
    st.session_state["quick_question"] = (
        f"Analyze traffic from {origin} to {destination}."
    )


def _render_route_comparison() -> None:
    """Render the right-side route filling form, comparisons, and map."""
    st.subheader("Plan & compare your route", icon=":material/alt_route:", anchor=False)
    st.caption("Fill in the form below or pick a quick preset corridor to compare options.")

    with st.container(key="preset_journeys_bar", horizontal=True, vertical_alignment="center"):
        for preset_origin, preset_dest in SAMPLE_JOURNEYS:
            st.button(
                f"{preset_origin} → {preset_dest}",
                key=f"preset_{preset_origin}_{preset_dest}",
                type="secondary",
                on_click=_fill_preset_journey,
                args=(preset_origin, preset_dest),
            )
        st.button(
            "Swap",
            icon=":material/swap_horiz:",
            key="swap_origin_dest_btn",
            type="tertiary",
            on_click=_swap_journey_inputs,
        )
        if st.button(
            "Delivery accident demo",
            icon=":material/car_crash:",
            key="delivery_accident_demo_btn",
            type="secondary",
        ):
            _sync_traffic_journey("Delivery Boy Accident Rerouting")
            _open_traffic_analysis_dialog()

    # Route filling form
    with st.form("route_comparison_form"):
        origin = st.text_input(
            "Origin",
            key="origin_input",
            placeholder="e.g., Central Station or Vijayawada",
        )

        destination = st.text_input(
            "Destination",
            key="destination_input",
            placeholder="e.g., Tech Park or Guntur",
        )

        route_preference = st.selectbox(
            "Route preference",
            ["Fastest", "Cheapest", "Fewest Transfers"],
        )

        compare_clicked = st.form_submit_button(
            "Compare routes",
            icon=":material/search:",
            type="primary",
            width="stretch",
        )

    # Handle form submission
    if compare_clicked:
        origin = origin.strip()
        destination = destination.strip()

        if not origin or not destination:
            st.error("Please enter both origin and destination.")
        elif origin.lower() == destination.lower():
            st.error("Origin and destination cannot be the same.")
        else:
            priority = {
                "Fastest": "fastest",
                "Cheapest": "cheapest",
                "Fewest Transfers": "fewest_transfers",
            }[route_preference]

            st.session_state["latest_comparison"] = None
            st.session_state["show_map"] = False
            st.session_state["show_osm_map"] = False

            try:
                comparison = compare_routes(
                    origin,
                    destination,
                    priority,
                )

                save_comparison(
                    comparison["origin"],
                    comparison["destination"],
                    comparison["priority"],
                    comparison["recommended_route_id"],
                    comparison["recommendation_reason"],
                )

                st.session_state["latest_comparison"] = comparison
                st.toast("Routes compared and saved!", icon=":material/check_circle:")

            except ValueError as error:
                if "No sample routes are available" in str(error):
                    st.session_state["osm_origin"] = origin
                    st.session_state["osm_destination"] = destination
                    st.session_state["show_osm_map"] = True
                else:
                    st.error(str(error))

            except sqlite3.Error:
                st.error(
                    "The route database is unavailable. "
                    "Please try again later."
                )

    # Display OpenStreetMap fallback when journey is outside sample DB
    if st.session_state["show_osm_map"]:
        st.caption(
            f"Journey: {st.session_state['osm_origin']} "
            f"to {st.session_state['osm_destination']}"
        )

        if st.button("Hide route map", icon=":material/close:", key="hide_osm_map"):
            st.session_state["show_osm_map"] = False
            st.rerun()

        try:
            show_route_map(
                st.session_state["osm_origin"],
                st.session_state["osm_destination"],
            )
        except Exception as error:
            st.error(f"Unable to display OpenStreetMap routes: {error}")

        return

    # Display database route comparison
    comparison = st.session_state.get("latest_comparison")

    if not comparison:
        st.info(
            "Enter your origin and destination, then click Compare routes.",
            icon=":material/info:",
        )
        return

    routes = comparison["routes"]
    recommended_route = next(
        route
        for route in routes
        if route["id"] == comparison["recommended_route_id"]
    )

    with st.container(border=True):
        st.markdown("### Recommended route")
        st.success(comparison["recommendation_reason"], icon=":material/recommend:")

        metric_columns = st.columns(3)
        metric_columns[0].metric(
            "Travel time",
            f"{recommended_route['travel_time_min']} min",
            border=True,
            height="stretch",
        )
        metric_columns[1].metric(
            "Fare",
            f"INR {recommended_route['cost_inr']}",
            border=True,
            height="stretch",
        )
        metric_columns[2].metric(
            "Transfers",
            recommended_route["transfers"],
            border=True,
            height="stretch",
        )

    st.subheader("Compare travel time and fare", icon=":material/bar_chart:", anchor=False)
    st.bar_chart(
        {
            "Route": [route["route_name"] for route in routes],
            "Travel time (min)": [route["travel_time_min"] for route in routes],
            "Fare (INR)": [route["cost_inr"] for route in routes],
        },
        x="Route",
        y=["Travel time (min)", "Fare (INR)"],
        alt="Travel time and fares for each available route.",
    )

    st.dataframe(
        [
            {
                "Recommended": route["id"] == comparison["recommended_route_id"],
                "Route": route["route_name"],
                "Mode": route["transport_mode"],
                "Travel time (min)": route["travel_time_min"],
                "Fare (INR)": route["cost_inr"],
                "Transfers": route["transfers"],
            }
            for route in routes
        ],
        width="stretch",
        alt="Route comparison results.",
    )

    with st.container(horizontal=True):
        if st.button("Show route map", icon=":material/map:", key="show_database_map", type="primary"):
            st.session_state["show_map"] = True

        if st.button(
            "Traffic analysis overlay",
            icon=":material/traffic:",
            key="open_traffic_box_btn",
            type="secondary",
        ):
            _sync_traffic_journey("Multi-Route Traffic (R1 → R2 → R3)")
            _open_traffic_analysis_dialog()

        st.button(
            "Ask AI about traffic on this route",
            icon=":material/smart_toy:",
            key="ask_ai_route_btn",
            on_click=_jump_to_ai_with_journey,
            args=(comparison["origin"], comparison["destination"]),
        )

    if st.session_state["show_map"]:
        show_route_map(
            comparison["origin"],
            comparison["destination"],
        )


# --------------------------------------------------
# AI TRANSIT ASSISTANT
# --------------------------------------------------

def _render_api_key_setup() -> None:
    """Provide in-app Gemini API key generation guidance, saving, and validation."""
    current_key = os.getenv("GEMINI_API_KEY", "").strip()
    key_status = st.session_state.get("api_key_status")
    should_expand = not current_key or (isinstance(key_status, tuple) and not key_status[0])

    with st.expander(
        "Gemini API key setup & status",
        icon=":material/key:",
        expanded=should_expand,
    ):
        if current_key:
            st.caption("An API key is currently loaded in `.env` / environment.")
        else:
            st.caption("No `GEMINI_API_KEY` is currently configured.")

        if isinstance(key_status, tuple):
            is_ok, status_msg = key_status
            if is_ok:
                st.success(status_msg, icon=":material/check_circle:")
            else:
                st.warning(status_msg, icon=":material/warning:")

        st.markdown(
            "1. Open Google AI Studio to create a free Gemini API key.\n"
            "2. If using a Google Cloud `AQ.` key, ensure **Generative Language API** "
            "is allowed under API restrictions (not internal *Gemini API*).\n"
            "3. Paste your key below and click **Save & test key**."
        )

        st.link_button(
            "Generate API key in Google AI Studio",
            "https://aistudio.google.com/apikey",
            icon=":material/open_in_new:",
        )

        with st.form("api_key_setup_form", border=False):
            new_key = st.text_input(
                "Gemini API key",
                type="password",
                key="gemini_api_key_input",
                placeholder="Paste your Gemini API key here...",
            )
            with st.container(horizontal=True):
                save_clicked = st.form_submit_button(
                    "Save & test key",
                    icon=":material/verified:",
                    type="primary",
                )
                test_current_clicked = st.form_submit_button(
                    "Test current key",
                    icon=":material/network_check:",
                )

        if save_clicked:
            is_ok, msg = _save_api_key(new_key)
            st.session_state["api_key_status"] = (is_ok, msg)
            st.rerun()

        if test_current_clicked:
            is_ok, msg = validate_gemini_api_key(current_key)
            st.session_state["api_key_status"] = (is_ok, msg)
            st.rerun()


def _render_ai_assistant() -> None:
    """Render the interactive AI Transit Assistant with RAG grounding and key setup."""
    st.subheader("AI Transit Assistant", icon=":material/smart_toy:", anchor=False)
    _render_api_key_setup()

    try:
        chat_history = get_chat_history(CHAT_SESSION_ID)
    except sqlite3.Error:
        st.error("Chat history is temporarily unavailable.")
        return

    for message in chat_history:
        _show_chat_message(message)

    st.markdown("**Quick questions**")
    quick_columns = st.columns(3)
    for index, question in enumerate(QUICK_QUESTIONS):
        if quick_columns[index].button(
            question,
            key=f"quick_question_{index}",
            width="stretch",
        ):
            st.session_state["quick_question"] = question

    user_message = st.chat_input("Ask a question about city transit")

    if user_message is None:
        user_message = st.session_state.pop("quick_question", None)
    else:
        st.session_state.pop("quick_question", None)

    if not user_message:
        return

    with st.chat_message("user"):
        st.markdown(user_message)

    try:
        save_chat_message(CHAT_SESSION_ID, "user", user_message)
    except sqlite3.Error:
        st.error(
            "Your message could not be saved because the chat database is unavailable."
        )
        return

    ai_history = [
        {"role": message["role"], "content": message["message"]}
        for message in chat_history
    ]

    try:
        chunks = retrieve_relevant_chunks(user_message, top_k=3)
        context = "\n\n".join(
            f"[Source: {chunk['doc_name']}]\n{chunk['text']}"
            for chunk in chunks
        )
        source_names = sorted({chunk["doc_name"] for chunk in chunks})
    except (OSError, ValueError):
        chunks = []
        context = ""
        source_names = []

    try:
        with st.spinner("Thinking with ROUTEWISE city guides..."):
            ai_reply = ask_ai_with_tool(
                user_message,
                context=context,
                history=ai_history,
            )
    except (
        AIConfigurationError,
        RateLimitError,
        APITimeoutError,
        APIConnectionError,
        AuthenticationError,
        APIStatusError,
        RuntimeError,
    ) as error:
        st.warning(_friendly_ai_error(error), icon=":material/warning:")
        fallback_text, fallback_sources, used_local_tool = _build_offline_fallback_reply(
            user_message,
            chunks,
        )
        with st.chat_message("assistant"):
            st.badge("Offline Local Guide", icon=":material/menu_book:", color="red")
            if used_local_tool:
                st.badge("Local Navigation Tool", icon=":material/build:", color="gray")
            st.markdown(fallback_text)
            if fallback_sources:
                st.caption("Sources: " + ", ".join(fallback_sources))

        try:
            save_chat_message(
                CHAT_SESSION_ID,
                "assistant",
                fallback_text,
                source_docs=json.dumps(fallback_sources),
            )
        except sqlite3.Error:
            pass

    except OSError:
        st.error("A local guide or traffic data file is unavailable.")
    except sqlite3.Error:
        st.error("The chat database is unavailable. Please try again later.")
    except ValueError as error:
        st.error(str(error))
    else:
        with st.chat_message("assistant"):
            if ai_reply["tool_used"]:
                st.badge("Tool Used", icon=":material/build:")
            st.markdown(ai_reply["text"])
            if source_names:
                st.caption("Sources: " + ", ".join(source_names))

        try:
            save_chat_message(
                CHAT_SESSION_ID,
                "assistant",
                ai_reply["text"],
                source_docs=json.dumps(source_names),
            )
        except sqlite3.Error:
            st.warning(
                "The reply was shown, but could not be saved to chat history."
            )


# --------------------------------------------------
# HISTORY AND TOOL LOGS
# --------------------------------------------------

def _render_history() -> None:
    """Render saved route comparisons and chat history from SQLite."""
    st.subheader("History & Tool Logs", icon=":material/history:", anchor=False)

    try:
        comparisons = get_recent_comparisons(limit=10)
        chat_history = get_chat_history(CHAT_SESSION_ID, limit=20)
    except sqlite3.Error:
        st.error("Saved history is temporarily unavailable.")
        return

    st.markdown("#### Recent route comparisons")
    if comparisons:
        st.dataframe(
            [
                {
                    "Journey": f"{comparison['origin']} → {comparison['destination']}",
                    "Preference": comparison["priority"],
                    "Recommended route ID": comparison["recommended_route_id"],
                    "Reason": comparison["reason"],
                    "Saved at": comparison["created_at"],
                }
                for comparison in comparisons
            ],
            width="stretch",
            alt="Recent route comparisons.",
        )
    else:
        st.info("No route comparisons have been saved yet.")

    st.markdown("#### Recent chat messages")
    if chat_history:
        for message in chat_history:
            _show_chat_message(message)
    else:
        st.info("No chat messages have been saved yet.")

    st.markdown("#### Traffic navigation tool logs")
    st.info(
        "Navigation calls are saved in SQLite. "
        "This app view cannot list them until "
        "a tool-log read helper is available in db.py."
    )


# --------------------------------------------------
# CITY GUIDES
# --------------------------------------------------

def _render_city_guides() -> None:
    """Render the local city guide documents browser."""
    st.subheader("City Guides", icon=":material/menu_book:", anchor=False)

    document_paths = sorted(DOCS_DIRECTORY.glob("*.txt"))
    if not document_paths:
        st.info("No city guide documents are available.")
        return

    selected_name = st.selectbox(
        "Choose a guide",
        [path.name for path in document_paths],
    )
    selected_path = DOCS_DIRECTORY / selected_name

    try:
        document_text = selected_path.read_text(encoding="utf-8")
    except OSError:
        st.error("The selected city guide could not be opened.")
        return

    st.markdown(f"**{selected_name}**")
    st.text(document_text)


# --------------------------------------------------
# MAIN APPLICATION
# --------------------------------------------------

st.set_page_config(
    page_title="ROUTEWISE – Smart City Transit",
    page_icon=":material/directions_transit:",
    layout="wide",
)

initialize_session_state()
_load_env_and_secret()

if "database_initialized" not in st.session_state:
    try:
        seed_routes()
    except sqlite3.Error:
        st.error("ROUTEWISE could not initialize its local database.")
        st.stop()
    else:
        st.session_state.database_initialized = True

# Step 1: 4-second overlapping splash screen with location icons
if not st.session_state["splash_done"]:
    _render_splash_overlay()

# Step 2: Interactive colored split interface + navigation buttons
_inject_brand_styles()
_render_navigation_bar()

left_col, right_col = st.columns([0.95, 1.45], gap="large")

with left_col:
    _render_left_color_panel()

with right_col:
    with st.container(key="right_form_panel", border=True):
        active = st.session_state["active_section"]
        if active == "Route Comparator":
            _render_route_comparison()
        elif active == "AI Transit Assistant":
            _render_ai_assistant()
        elif active == "History & Tool Logs":
            _render_history()
        else:
            _render_city_guides()
