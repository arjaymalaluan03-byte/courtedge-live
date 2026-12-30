import json
import os
import time
from datetime import datetime, timedelta, timezone
import requests
import firebase_admin
from firebase_admin import credentials, firestore

# Read Firebase key from GitHub Secrets instead of a local file
cred_info = json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"])
cred = credentials.Certificate(cred_info)
firebase_admin.initialize_app(cred)
db = firestore.client()

SCOREBOARD_URL = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
SUMMARY_URL = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/summary"

INTERVAL_SECONDS = 15   # Update every 15 seconds while games are live
MAX_RUN_SECONDS = 270   # Stop after ~4.5 minutes so the next cron run takes over cleanly

session = requests.Session()
session.headers.update({"User-Agent": "CourtEdgeLive/1.0"})

def fetch_scoreboard(date_str=None):
    params = {"dates": date_str} if date_str else {}
    resp = session.get(SCOREBOARD_URL, params=params, timeout=15)
    resp.raise_for_status()
    return resp.json()

def parse_events(events):
    games_payload = []
    any_live = False
    for event in events:
        game_id = event["id"]
        status = event["status"]["type"]["shortDetail"]
        state = event["status"]["type"]["state"]
        if state == "in":
            any_live = True

        competitors = event["competitions"][0]["competitors"]
        home = next(c for c in competitors if c["homeAway"] == "home")
        away = next(c for c in competitors if c["homeAway"] == "away")

        game_doc = {
            "id": game_id,
            "matchup": f"{away['team']['abbreviation']} @ {home['team']['abbreviation']}",
            "homeScore": int(home.get("score", 0) or 0),
            "awayScore": int(away.get("score", 0) or 0),
            "status": status,
            "state": state,
            "players": {}
        }

        if state in ("in", "post"):
            box_resp = session.get(SUMMARY_URL, params={"event": game_id}, timeout=15)
            if box_resp.ok:
                for team_box in box_resp.json().get("boxscore", {}).get("players", []):
                    stats_list = team_box.get("statistics", [])
                    if not stats_list:
                        continue
                    labels = stats_list[0].get("labels", [])
                    for athlete_entry in stats_list[0].get("athletes", []):
                        name = athlete_entry["athlete"]["displayName"]
                        values = athlete_entry.get("stats", [])
                        if not values:
                            continue
                        stat_map = dict(zip(labels, values))
                        fg3_raw = stat_map.get("3PT", "0-0")
                        game_doc["players"][name] = {
                            "PTS": int(stat_map.get("PTS", 0) or 0),
                            "REB": int(stat_map.get("REB", 0) or 0),
                            "AST": int(stat_map.get("AST", 0) or 0),
                            "3PM": int(fg3_raw.split("-")[0]) if "-" in fg3_raw else 0,
                            "MIN": stat_map.get("MIN", "0")
                        }
        games_payload.append(game_doc)
    return games_payload, any_live

def sync_once():
    data = fetch_scoreboard()
    events = data.get("events", [])

    # Check if every game on today's slate is Final ("post") or empty
    all_final = (not events) or all(
        ev.get("status", {}).get("type", {}).get("state") == "post"
        for ev in events
    )

    is_next_day = False
    slate_date = data.get("day", {}).get("date", "")

    if all_final:
        # Calculate tomorrow's date from ESPN's current slate date (or UTC fallback)
        if slate_date:
            base_dt = datetime.strptime(slate_date, "%Y-%m-%d")
        else:
            base_dt = datetime.now(timezone.utc)

        # Look ahead up to 3 days in case tomorrow has no scheduled NBA games
        for days_ahead in (1, 2, 3):
            next_dt = base_dt + timedelta(days=days_ahead)
            next_data = fetch_scoreboard(next_dt.strftime("%Y%m%d"))
            next_events = next_data.get("events", [])
            if next_events:
                events = next_events
                slate_date = next_dt.strftime("%Y-%m-%d")
                is_next_day = True
                break

    games_payload, any_live = parse_events(events)

    db.collection("nba").document("live_slate").set({
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "slateDate": slate_date,
        "isNextDay": is_next_day,
        "games": games_payload
    })
    label = f"NEXT DAY ({slate_date})" if is_next_day else f"TODAY ({slate_date})"
    print(f"Synced {len(games_payload)} NBA games for {label} (live={any_live}).")
    return any_live

# Poll every 15 seconds for up to ~4.5 minutes; exit early if no games are live
start_time = time.time()
cycle = 0
while True:
    cycle += 1
    try:
        any_live = sync_once()
    except Exception as e:
        print(f"[Cycle {cycle}] Sync error: {e}")
        any_live = True

    if not any_live:
        print("No live games right now — exiting early to save writes.")
        break

    elapsed = time.time() - start_time
    if elapsed + INTERVAL_SECONDS >= MAX_RUN_SECONDS:
        print("Reached cycle window — exiting cleanly for the next run.")
        break

    time.sleep(INTERVAL_SECONDS)