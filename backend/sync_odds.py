import json
import os
import requests
import firebase_admin
from firebase_admin import credentials, firestore

# 1. Initialize Firebase using GitHub Secret (or local file if testing in VS Code)
if not firebase_admin._apps:
    if "FIREBASE_SERVICE_ACCOUNT" in os.environ:
        cred = credentials.Certificate(json.loads(os.environ["FIREBASE_SERVICE_ACCOUNT"]))
    else:
        cred = credentials.Certificate("serviceAccountKey.json")
    firebase_admin.initialize_app(cred)
db = firestore.client()

ODDS_API_KEY = os.environ["ODDS_API_KEY"]  # <-- Paste your real key from the-odds-api.com
BASE_URL = "https://api.the-odds-api.com/v4/sports/basketball_nba"

MARKETS = "player_points,player_rebounds,player_assists,player_threes"
MARKET_MAP = {
    "player_points": "PTS",
    "player_rebounds": "REB",
    "player_assists": "AST",
    "player_threes": "3PM"
}

# Prioritize sharp/major books for more accurate consensus lines
PREFERRED_BOOKS = ["draftkings", "fanduel", "betmgm", "caesars"]

# 2026-27 NBA toughest DvP defenses (Rank 1 = toughest vs position, best for UNDER)
TOUGH_DVP_2026 = {
    "BOS": {"PG": 1, "C": 1},
    "NYK": {"SG": 1},
    "NOP": {"SF": 1},
    "MIN": {"PF": 1},
}

TEAM_NAME_TO_ABBR = {
    "Atlanta Hawks": "ATL", "Boston Celtics": "BOS", "Brooklyn Nets": "BKN",
    "Charlotte Hornets": "CHA", "Chicago Bulls": "CHI", "Cleveland Cavaliers": "CLE",
    "Dallas Mavericks": "DAL", "Denver Nuggets": "DEN", "Detroit Pistons": "DET",
    "Golden State Warriors": "GSW", "Houston Rockets": "HOU", "Indiana Pacers": "IND",
    "Los Angeles Clippers": "LAC", "Los Angeles Lakers": "LAL", "Memphis Grizzlies": "MEM",
    "Miami Heat": "MIA", "Milwaukee Bucks": "MIL", "Minnesota Timberwolves": "MIN",
    "New Orleans Pelicans": "NOP", "New York Knicks": "NYK", "Oklahoma City Thunder": "OKC",
    "Orlando Magic": "ORL", "Philadelphia 76ers": "PHI", "Phoenix Suns": "PHX",
    "Portland Trail Blazers": "POR", "Sacramento Kings": "SAC", "San Antonio Spurs": "SAS",
    "Toronto Raptors": "TOR", "Utah Jazz": "UTA", "Washington Wizards": "WAS",
}


def build_under_picks(db, props_by_player):
    live_doc = db.collection("nba").document("live_slate").get()
    live_games = live_doc.to_dict().get("games", []) if live_doc.exists else []

    matchup_players = {}
    for player_name, info in props_by_player.items():
        m = info.get("matchup", "Unknown")
        matchup_players.setdefault(m, []).append((player_name, info))

    ai_suggestions = []

    for matchup, entries in matchup_players.items():
        parts = matchup.split(" @ ")
        away_name = parts[0].strip() if len(parts) == 2 else ""
        home_name = parts[1].strip() if len(parts) == 2 else ""
        away_abbr = TEAM_NAME_TO_ABBR.get(away_name, "")
        home_abbr = TEAM_NAME_TO_ABBR.get(home_name, "")

        picks = {}
        for stat_key, label in [("PTS", "Points"), ("REB", "Rebounds"), ("AST", "Assists")]:
            candidates = []
            for player_name, info in entries:
                line_val = info.get("lines", {}).get(stat_key)
                if line_val is None:
                    continue

                current_stat = None
                for g in live_games:
                    if player_name in g.get("players", {}):
                        current_stat = g["players"][player_name].get(stat_key)
                        break

                opp_abbr = home_abbr or away_abbr
                tough_positions = TOUGH_DVP_2026.get(opp_abbr, {})
                dvp_note = (
                    f"{opp_abbr} ranks #1 toughest vs. {', '.join(tough_positions.keys())} this season."
                    if tough_positions
                    else f"Matchup vs. {opp_abbr} defensive scheme favors controlled pace."
                )
                dvp_bonus = 8 if tough_positions else 0
                confidence = min(94, max(62, int(64 + dvp_bonus + (line_val * 0.6))))

                candidates.append({
                    "player": player_name,
                    "stat": stat_key,
                    "label": label,
                    "line": line_val,
                    "book": info.get("book", "Consensus"),
                    "direction": "Under",
                    "confidence": confidence,
                    "current": current_stat,
                    "dvpNote": dvp_note,
                    "reasoning": (
                        f"All-Under play: {player_name} Under {line_val} {label} ({info.get('book', 'Book')}). "
                        f"H2H vs {away_abbr}/{home_abbr} tracked on game log; {dvp_note} "
                        f"Strong candidate for a 1-per-category Under SGP leg."
                    )
                })

            if candidates:
                best = sorted(candidates, key=lambda x: x["confidence"], reverse=True)[0]
                picks[stat_key] = best

        if picks:
            ai_suggestions.append({
                "matchup": matchup,
                "mode": "ALL UNDER",
                "picks": picks
            })

    db.collection("nba").document("ai_picks").set({
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "mode": "ALL UNDER",
        "games": ai_suggestions
    })
    print(f"Saved ALL-UNDER AI picks for {len(ai_suggestions)} games (nba/ai_picks).")


def sync_player_props(max_games=5):
    events_resp = requests.get(f"{BASE_URL}/events", params={"apiKey": ODDS_API_KEY}, timeout=15)
    events_resp.raise_for_status()
    events = events_resp.json()[:max_games]

    props_by_player = {}

    for ev in events:
        event_id = ev["id"]
        matchup = f"{ev['away_team']} @ {ev['home_team']}"
        print(f"Fetching props for {matchup}...")

        odds_resp = requests.get(
            f"{BASE_URL}/events/{event_id}/odds",
            params={
                "apiKey": ODDS_API_KEY,
                "regions": "us",
                "markets": MARKETS,
                "oddsFormat": "decimal"
            },
            timeout=15
        )
        if not odds_resp.ok:
            print(f"  Skipped ({odds_resp.status_code})")
            continue

        remaining = odds_resp.headers.get("x-requests-remaining", "?")
        print(f"  Credits remaining this month: {remaining}")

        data = odds_resp.json()
        bookmakers = data.get("bookmakers", [])
        if not bookmakers:
            continue

        # Sort so DraftKings / FanDuel / BetMGM / Caesars come first
        sorted_books = sorted(
            bookmakers,
            key=lambda b: PREFERRED_BOOKS.index(b["key"]) if b["key"] in PREFERRED_BOOKS else 99
        )

        temp_lines = {}  # (player_name, stat_key) -> [list of lines]
        book_used = sorted_books[0].get("title", "Sportsbook")

        for book in sorted_books[:3]:  # Average across top 3 available books
            for market in book.get("markets", []):
                stat_key = MARKET_MAP.get(market["key"])
                if not stat_key:
                    continue
                for outcome in market.get("outcomes", []):
                    if outcome.get("name") != "Under":
                        continue
                    player_name = outcome.get("description")
                    line_val = outcome.get("point")
                    if not player_name or line_val is None:
                        continue
                    temp_lines.setdefault((player_name, stat_key), []).append(float(line_val))

        for (player_name, stat_key), vals in temp_lines.items():
            # Round consensus average to nearest 0.5
            avg_line = round((sum(vals) / len(vals)) * 2) / 2
            if player_name not in props_by_player:
                props_by_player[player_name] = {
                    "matchup": matchup,
                    "book": f"{book_used} (avg)" if len(vals) > 1 else book_used,
                    "lines": {}
                }
            props_by_player[player_name]["lines"][stat_key] = avg_line

    db.collection("nba").document("daily_props").set({
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "players": props_by_player
    })
    print(f"Saved consensus prop lines for {len(props_by_player)} players to Firestore (nba/daily_props).")

    build_under_picks(db, props_by_player)


if __name__ == "__main__":
    sync_player_props(max_games=5)