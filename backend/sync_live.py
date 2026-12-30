import time
import requests
import firebase_admin
from firebase_admin import credentials, firestore

# 1. Initialize Firebase
cred = credentials.Certificate("serviceAccountKey.json")
firebase_admin.initialize_app(cred)
db = firestore.client()

# Use site.web.api.espn.com (fixes 2026 403 errors on site.api.espn.com)
SCOREBOARD_URL = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard"
SUMMARY_URL = "https://site.web.api.espn.com/apis/site/v2/sports/basketball/nba/summary"


def fetch_and_update():
    resp = requests.get(SCOREBOARD_URL, timeout=15)
    resp.raise_for_status()
    data = resp.json()

    games_payload = []

    for event in data.get("events", []):
        game_id = event["id"]
        status = event["status"]["type"]["shortDetail"]  # e.g., "Q3 04:12" or "Final"
        state = event["status"]["type"]["state"]         # "pre", "in", or "post"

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

        # Pull live player box score stats if the game has started or finished
        if state in ("in", "post"):
            box_resp = requests.get(SUMMARY_URL, params={"event": game_id}, timeout=15)
            if box_resp.ok:
                box_data = box_resp.json()
                for team_box in box_data.get("boxscore", {}).get("players", []):
                    stats_list = team_box.get("statistics", [])
                    if not stats_list:
                        continue

                    stats_block = stats_list[0]
                    labels = stats_block.get("labels", [])

                    for athlete_entry in stats_block.get("athletes", []):
                        name = athlete_entry["athlete"]["displayName"]
                        values = athlete_entry.get("stats", [])
                        if not values:
                            continue

                        stat_map = dict(zip(labels, values))
                        fg3_raw = stat_map.get("3PT", "0-0")
                        fg3_made = int(fg3_raw.split("-")[0]) if "-" in fg3_raw else 0

                        game_doc["players"][name] = {
                            "PTS": int(stat_map.get("PTS", 0) or 0),
                            "REB": int(stat_map.get("REB", 0) or 0),
                            "AST": int(stat_map.get("AST", 0) or 0),
                            "3PM": fg3_made,
                            "MIN": stat_map.get("MIN", "0")
                        }

        games_payload.append(game_doc)

    # Write today's slate and live stats into Cloud Firestore
    db.collection("nba").document("live_slate").set({
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "games": games_payload
    })
    print(f"Synced {len(games_payload)} NBA games.")


if __name__ == "__main__":
    print("Starting CourtEdge live NBA sync...")
    while True:
        try:
            fetch_and_update()
        except Exception as e:
            print("Sync error:", e)
        time.sleep(30)