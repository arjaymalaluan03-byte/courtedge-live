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

ODDS_API_KEY = os.environ["ODDS_API_KEY"]
BASE_URL = "https://api.the-odds-api.com/v4/sports/basketball_nba"

MARKETS = "player_points,player_rebounds,player_assists,player_threes"
MARKET_MAP = {
    "player_points": "PTS",
    "player_rebounds": "REB",
    "player_assists": "AST",
    "player_threes": "3PM"
}

PREFERRED_BOOKS = ["draftkings", "fanduel", "betmgm", "caesars"]

# 2026-27 NBA DvP ranks (1 = toughest defense / fewest allowed -> best for UNDER)
DVP_RANKS_2026 = {
    "BOS": {"PG": 1, "SG": 4, "SF": 5, "PF": 6, "C": 1},
    "NYK": {"PG": 6, "SG": 1, "SF": 7, "PF": 9, "C": 10},
    "NOP": {"PG": 14, "SG": 10, "SF": 1, "PF": 12, "C": 16},
    "MIN": {"PG": 5, "SG": 3, "SF": 4, "PF": 1, "C": 3},
    "OKC": {"PG": 2, "SG": 2, "SF": 2, "PF": 4, "C": 5},
    "ORL": {"PG": 4, "SG": 5, "SF": 6, "PF": 3, "C": 4},
    "MIA": {"PG": 8, "SG": 7, "SF": 8, "PF": 5, "C": 9},
    "CLE": {"PG": 7, "SG": 8, "SF": 9, "PF": 2, "C": 2},
    "HOU": {"PG": 9, "SG": 6, "SF": 3, "PF": 7, "C": 8},
    "DEN": {"PG": 15, "SG": 14, "SF": 13, "PF": 11, "C": 12},
    "LAL": {"PG": 18, "SG": 16, "SF": 15, "PF": 10, "C": 14},
    "GSW": {"PG": 12, "SG": 11, "SF": 10, "PF": 14, "C": 15},
    "PHX": {"PG": 13, "SG": 12, "SF": 11, "PF": 13, "C": 11},
    "DAL": {"PG": 11, "SG": 13, "SF": 12, "PF": 15, "C": 7},
    "MIL": {"PG": 16, "SG": 15, "SF": 14, "PF": 8, "C": 6},
    "PHI": {"PG": 10, "SG": 9, "SF": 16, "PF": 16, "C": 13},
    "MEM": {"PG": 3, "SG": 10, "SF": 9, "PF": 17, "C": 18},
    "SAC": {"PG": 20, "SG": 19, "SF": 18, "PF": 19, "C": 20},
    "IND": {"PG": 24, "SG": 23, "SF": 22, "PF": 21, "C": 22},
    "ATL": {"PG": 26, "SG": 25, "SF": 24, "PF": 23, "C": 24},
    "CHI": {"PG": 22, "SG": 21, "SF": 20, "PF": 20, "C": 21},
    "TOR": {"PG": 19, "SG": 18, "SF": 17, "PF": 18, "C": 19},
    "BKN": {"PG": 21, "SG": 22, "SF": 21, "PF": 22, "C": 23},
    "CHA": {"PG": 23, "SG": 24, "SF": 23, "PF": 24, "C": 25},
    "DET": {"PG": 17, "SG": 17, "SF": 19, "PF": 15, "C": 17},
    "POR": {"PG": 25, "SG": 26, "SF": 25, "PF": 25, "C": 26},
    "SAS": {"PG": 27, "SG": 27, "SF": 26, "PF": 26, "C": 27},
    "UTA": {"PG": 28, "SG": 28, "SF": 27, "PF": 27, "C": 28},
    "WAS": {"PG": 30, "SG": 30, "SF": 30, "PF": 30, "C": 30},
    "LAC": {"PG": 6, "SG": 8, "SF": 11, "PF": 9, "C": 11},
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

# Normalize ESPN alternate abbreviations to match our 3-letter keys
ESPN_ABBR_FIX = {"GS": "GSW", "NO": "NOP", "NY": "NYK", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}

session = requests.Session()
session.headers.update({"User-Agent": "CourtEdgeLive/1.0"})


def norm_abbr(abbr):
    a = (abbr or "").upper().strip()
    return ESPN_ABBR_FIX.get(a, a)


def decimal_to_american(dec):
    if not dec or dec <= 1.0:
        return None
    if dec >= 2.0:
        return f"+{int(round((dec - 1) * 100))}"
    return f"{int(round(-100 / (dec - 1)))}"


def get_espn_player_info_and_log(player_name, away_abbr, home_abbr):
    """Fetch accurate player team, position, and recent game log from ESPN."""
    try:
        search_resp = session.get(
            "https://site.web.api.espn.com/apis/common/v3/search",
            params={"query": player_name, "limit": 5, "type": "player", "sport": "basketball", "league": "nba"},
            timeout=10,
        )
        if not search_resp.ok:
            return None
        items = search_resp.json().get("items", [])
        if not items:
            return None

        # Prefer exact name match
        athlete = next(
            (it for it in items if it.get("displayName", "").lower() == player_name.lower()),
            items[0]
        )
        athlete_id = athlete.get("id")
        if not athlete_id:
            return None

        # 1. Fetch player profile for accurate current team & position
        prof_resp = session.get(
            f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{athlete_id}",
            timeout=10,
        )
        team_abbr = ""
        pos = ""
        if prof_resp.ok:
            a_data = prof_resp.json().get("athlete", {})
            team_abbr = norm_abbr(a_data.get("team", {}).get("abbreviation", ""))
            pos = a_data.get("position", {}).get("abbreviation", "")

        # 2. Fetch game log using LABELS (not names!) so PTS/REB/AST parse accurately
        log_resp = session.get(
            f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{athlete_id}/gamelog",
            timeout=10,
        )
        games = []
        if log_resp.ok:
            log_data = log_resp.json()
            labels = log_data.get("labels", [])  # ["MIN", "FG", "FG%", "3PT", "3P%", "FT", "FT%", "REB", "AST", "BLK", "STL", "PF", "TO", "PTS"]
            events_map = log_data.get("events", {})

            for season_type in log_data.get("seasonTypes", []):
                # Only use Regular Season games
                if "regular" not in season_type.get("displayName", "").lower():
                    continue
                for cat in season_type.get("categories", []):
                    for ev in cat.get("events", []):
                        ev_id = str(ev.get("eventId", ""))
                        stats = ev.get("stats", [])
                        if not stats or len(stats) != len(labels):
                            continue
                        stat_map = dict(zip(labels, stats))
                        if "PTS" not in stat_map or "REB" not in stat_map or "AST" not in stat_map:
                            continue
                        ev_meta = events_map.get(ev_id, {})
                        opp_abbr = norm_abbr(ev_meta.get("opponent", {}).get("abbreviation", ""))
                        at_vs = ev_meta.get("atVs", "")
                        is_home = (at_vs == "vs")

                        games.append({
                            "date": ev_meta.get("gameDate", ""),
                            "opp": opp_abbr,
                            "is_home": is_home,
                            "PTS": float(stat_map["PTS"]),
                            "REB": float(stat_map["REB"]),
                            "AST": float(stat_map["AST"]),
                        })

            # Sort newest game first
            games.sort(key=lambda g: g.get("date", ""), reverse=True)

        return {
            "team": team_abbr,
            "position": pos,
            "games": games
        }
    except Exception as e:
        print(f"  [ESPN lookup error for {player_name}]: {e}")
        return None


def compute_trends(games, stat_key, line_val, opp_abbr, is_home):
    if not games:
        return {}
    trends = {}

    last5 = games[:5]
    if last5:
        hits = sum(1 for g in last5 if g[stat_key] < line_val)
        trends["last5"] = {"hit": hits, "total": len(last5)}

    h2h = [g for g in games if g.get("opp") == opp_abbr][:5]
    if h2h:
        hits = sum(1 for g in h2h if g[stat_key] < line_val)
        trends["h2h"] = {"hit": hits, "total": len(h2h)}

    split_games = [g for g in games if g.get("is_home") == is_home][:10]
    if split_games:
        hits = sum(1 for g in split_games if g[stat_key] < line_val)
        trends["split"] = {
            "label": "home" if is_home else "away",
            "hit": hits,
            "total": len(split_games)
        }
    return trends


def ordinal(n):
    if 11 <= (n % 100) <= 13:
        return f"{n}th"
    return f"{n}{['th', 'st', 'nd', 'rd', 'th'][min(n % 10, 4)]}"


def build_under_picks(db, props_by_player):
    live_doc = db.collection("nba").document("live_slate").get()
    live_games = live_doc.to_dict().get("games", []) if live_doc.exists else []

    matchup_players = {}
    for player_name, info in props_by_player.items():
        m = info.get("matchup", "Unknown")
        matchup_players.setdefault(m, []).append((player_name, info))

    ai_suggestions = []
    player_cache = {}

    for matchup, entries in matchup_players.items():
        parts = matchup.split(" @ ")
        away_name = parts[0].strip() if len(parts) == 2 else ""
        home_name = parts[1].strip() if len(parts) == 2 else ""
        away_abbr = TEAM_NAME_TO_ABBR.get(away_name, "")
        home_abbr = TEAM_NAME_TO_ABBR.get(home_name, "")

        picks = {}
        for stat_key, label in [("PTS", "Points"), ("REB", "Rebounds"), ("AST", "Assists")]:
            # Take top 6 players with the highest lines in this category and evaluate their REAL Under hit rates
            eligible = [
                (name, info) for name, info in entries
                if info.get("lines", {}).get(stat_key) is not None
            ]
            eligible.sort(key=lambda pair: pair[1]["lines"][stat_key], reverse=True)
            top_pool = eligible[:6]

            scored_candidates = []
            for player_name, info in top_pool:
                line_val = info["lines"][stat_key]
                odds_str = info.get("odds", {}).get(stat_key)

                if player_name not in player_cache:
                    player_cache[player_name] = get_espn_player_info_and_log(player_name, away_abbr, home_abbr)
                p_info = player_cache[player_name]
                if not p_info or not p_info.get("games"):
                    continue

                team_abbr = p_info["team"]
                # Match opponent based on the player's actual team
                if team_abbr == home_abbr:
                    is_home = True
                    opp_abbr = away_abbr
                elif team_abbr == away_abbr:
                    is_home = False
                    opp_abbr = home_abbr
                else:
                    continue  # Skip mismatched/traded players

                pos = p_info.get("position", "")
                pos_key = pos if pos in ("PG", "SG", "SF", "PF", "C") else ("SG" if "G" in pos else ("SF" if "F" in pos else "C"))
                dvp_rank = DVP_RANKS_2026.get(opp_abbr, {}).get(pos_key, 15)
                dvp_rating = "Tough" if dvp_rank <= 10 else ("Average" if dvp_rank <= 20 else "Soft")

                trends = compute_trends(p_info["games"], stat_key, line_val, opp_abbr, is_home)
                l5 = trends.get("last5", {"hit": 0, "total": 1})
                l5_rate = l5["hit"] / l5["total"]
                sp = trends.get("split", {"hit": 0, "total": 1})
                sp_rate = sp["hit"] / sp["total"]

                # Real Under score: prioritizes actual Last 5 Under hit rate, Home/Away hit rate, and tough DvP
                dvp_score = (30 - dvp_rank) / 30.0
                total_score = (l5_rate * 50) + (sp_rate * 30) + (dvp_score * 20)
                confidence = min(95, max(30, int(round(total_score))))

                scored_candidates.append({
                    "player": player_name,
                    "team": team_abbr,
                    "opponent": opp_abbr,
                    "position": pos_key,
                    "stat": stat_key,
                    "label": label,
                    "line": line_val,
                    "odds": odds_str,
                    "book": info.get("book", "Consensus"),
                    "direction": "Under",
                    "confidence": confidence,
                    "trends": trends,
                    "dvp": {
                        "rank": dvp_rank,
                        "label": f"{opp_abbr} allows {ordinal(dvp_rank)} fewest {stat_key} to {pos_key}s",
                        "rating": dvp_rating
                    },
                    "reasoning": f"Under {line_val} {label}: hit {l5['hit']}/{l5['total']} of last 5 games vs {opp_abbr}."
                })

            if scored_candidates:
                best = sorted(scored_candidates, key=lambda x: x["confidence"], reverse=True)[0]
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
    print(f"Saved REAL-STATS ALL-UNDER AI picks for {len(ai_suggestions)} games (nba/ai_picks).")


def sync_player_props(max_games=6):
    events_resp = session.get(f"{BASE_URL}/events", params={"apiKey": ODDS_API_KEY}, timeout=15)
    events_resp.raise_for_status()
    events = events_resp.json()[:max_games]

    props_by_player = {}

    for ev in events:
        event_id = ev["id"]
        matchup = f"{ev['away_team']} @ {ev['home_team']}"
        print(f"Fetching props for {matchup}...")

        odds_resp = session.get(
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

        sorted_books = sorted(
            bookmakers,
            key=lambda b: PREFERRED_BOOKS.index(b["key"]) if b["key"] in PREFERRED_BOOKS else 99
        )

        temp_lines = {}
        temp_prices = {}
        book_used = sorted_books[0].get("title", "Sportsbook")

        for book in sorted_books[:3]:
            for market in book.get("markets", []):
                stat_key = MARKET_MAP.get(market["key"])
                if not stat_key:
                    continue
                for outcome in market.get("outcomes", []):
                    if outcome.get("name") != "Under":
                        continue
                    player_name = outcome.get("description")
                    line_val = outcome.get("point")
                    price_val = outcome.get("price")
                    if not player_name or line_val is None:
                        continue
                    temp_lines.setdefault((player_name, stat_key), []).append(float(line_val))
                    if price_val:
                        temp_prices.setdefault((player_name, stat_key), []).append(float(price_val))

        for (player_name, stat_key), vals in temp_lines.items():
            avg_line = round((sum(vals) / len(vals)) * 2) / 2
            prices = temp_prices.get((player_name, stat_key), [])
            avg_price = (sum(prices) / len(prices)) if prices else None
            american_odds = decimal_to_american(avg_price)

            if player_name not in props_by_player:
                props_by_player[player_name] = {
                    "matchup": matchup,
                    "book": f"{book_used} (avg)" if len(vals) > 1 else book_used,
                    "lines": {},
                    "odds": {}
                }
            props_by_player[player_name]["lines"][stat_key] = avg_line
            if american_odds:
                props_by_player[player_name]["odds"][stat_key] = american_odds

    db.collection("nba").document("daily_props").set({
        "updatedAt": firestore.SERVER_TIMESTAMP,
        "players": props_by_player
    })
    print(f"Saved consensus prop lines for {len(props_by_player)} players to Firestore (nba/daily_props).")

    build_under_picks(db, props_by_player)


if __name__ == "__main__":
    sync_player_props(max_games=6)