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

# Prioritize sharp/major books for more accurate consensus lines
PREFERRED_BOOKS = ["draftkings", "fanduel", "betmgm", "caesars"]

# 2026-27 NBA DvP ranks (1 = toughest defense / fewest allowed -> best for UNDER)
# Update these anytime as the season progresses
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

session = requests.Session()
session.headers.update({"User-Agent": "CourtEdgeLive/1.0"})


def decimal_to_american(dec):
    if not dec or dec <= 1.0:
        return None
    if dec >= 2.0:
        return f"+{int(round((dec - 1) * 100))}"
    return f"{int(round(-100 / (dec - 1)))}"


def get_espn_player_info_and_log(player_name, away_abbr, home_abbr):
    """Fetch player team, position, and recent game log from ESPN (free)."""
    try:
        search_resp = session.get(
            "https://site.web.api.espn.com/apis/common/v3/search",
            params={"query": player_name, "limit": 3, "type": "player", "sport": "basketball", "league": "nba"},
            timeout=10,
        )
        if not search_resp.ok:
            return None
        items = search_resp.json().get("items", [])
        if not items:
            return None
        athlete = items[0]
        athlete_id = athlete.get("id")
        team_abbr = athlete.get("team", {}).get("abbreviation", "")
        pos = athlete.get("position", {}).get("abbreviation", "")

        # Fetch game log
        log_resp = session.get(
            f"https://site.web.api.espn.com/apis/common/v3/sports/basketball/nba/athletes/{athlete_id}/gamelog",
            timeout=10,
        )
        games = []
        if log_resp.ok:
            log_data = log_resp.json()
            labels = log_data.get("names", [])
            events_map = log_data.get("events", {})
            for season_type in log_data.get("seasonTypes", []):
                for cat in season_type.get("categories", []):
                    for ev in cat.get("events", []):
                        ev_id = ev.get("eventId")
                        stats = ev.get("stats", [])
                        if not stats or len(stats) != len(labels):
                            continue
                        stat_map = dict(zip(labels, stats))
                        ev_meta = events_map.get(ev_id, {})
                        opp_abbr = ev_meta.get("opponent", {}).get("abbreviation", "")
                        at_vs = ev_meta.get("atVs", "")
                        is_home = at_vs == "vs"
                        games.append({
                            "opp": opp_abbr,
                            "is_home": is_home,
                            "PTS": float(stat_map.get("PTS", 0) or 0),
                            "REB": float(stat_map.get("REB", 0) or 0),
                            "AST": float(stat_map.get("AST", 0) or 0),
                        })
        return {
            "team": team_abbr,
            "position": pos,
            "games": games
        }
    except Exception:
        return None


def compute_trends(games, stat_key, line_val, opp_abbr, is_home):
    if not games:
        return {}
    trends = {}

    # Last 5 games (Under hits when stat < line)
    last5 = games[:5]
    if last5:
        hits = sum(1 for g in last5 if g.get(stat_key, 0) < line_val)
        trends["last5"] = {"hit": hits, "total": len(last5)}

    # Head-to-head vs opponent
    h2h = [g for g in games if g.get("opp") == opp_abbr][:5]
    if h2h:
        hits = sum(1 for g in h2h if g.get(stat_key, 0) < line_val)
        trends["h2h"] = {"hit": hits, "total": len(h2h)}

    # Home / Away split
    split_games = [g for g in games if g.get("is_home") == is_home][:10]
    if split_games:
        hits = sum(1 for g in split_games if g.get(stat_key, 0) < line_val)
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
            candidates = []
            for player_name, info in entries:
                line_val = info.get("lines", {}).get(stat_key)
                if line_val is None:
                    continue

                odds_str = info.get("odds", {}).get(stat_key)

                current_stat = None
                for g in live_games:
                    if player_name in g.get("players", {}):
                        current_stat = g["players"][player_name].get(stat_key)
                        break

                opp_abbr = home_abbr or away_abbr
                dvp_rank = DVP_RANKS_2026.get(opp_abbr, {}).get("PG", 15)
                dvp_bonus = 8 if dvp_rank <= 10 else (0 if dvp_rank <= 20 else -5)
                confidence = min(94, max(58, int(64 + dvp_bonus + (line_val * 0.55))))

                candidates.append({
                    "player": player_name,
                    "stat": stat_key,
                    "label": label,
                    "line": line_val,
                    "odds": odds_str,
                    "book": info.get("book", "Consensus"),
                    "direction": "Under",
                    "confidence": confidence,
                    "current": current_stat,
                    "reasoning": f"All-Under play: {player_name} Under {line_val} {label} ({info.get('book', 'Book')})."
                })

            if candidates:
                best = sorted(candidates, key=lambda x: x["confidence"], reverse=True)[0]
                p_name = best["player"]

                # Enrich the winning pick with real ESPN game logs & position DvP
                if p_name not in player_cache:
                    player_cache[p_name] = get_espn_player_info_and_log(p_name, away_abbr, home_abbr)
                p_info = player_cache[p_name]

                team_abbr = (p_info or {}).get("team") or ""
                pos = (p_info or {}).get("position") or ""
                is_home = (team_abbr == home_abbr) if team_abbr else True
                opp_abbr = away_abbr if is_home else home_abbr

                # Normalize position (e.g. "G" -> "SG", "F" -> "SF")
                pos_key = pos if pos in ("PG", "SG", "SF", "PF", "C") else ("SG" if "G" in pos else ("SF" if "F" in pos else "C"))
                dvp_rank = DVP_RANKS_2026.get(opp_abbr, {}).get(pos_key, 15)
                dvp_rating = "Tough" if dvp_rank <= 10 else ("Average" if dvp_rank <= 20 else "Soft")

                best["team"] = team_abbr or away_abbr
                best["opponent"] = opp_abbr
                best["position"] = pos_key
                best["dvp"] = {
                    "rank": dvp_rank,
                    "label": f"{opp_abbr} allows {ordinal(dvp_rank)} fewest {stat_key} to {pos_key}s",
                    "rating": dvp_rating
                }

                if p_info and p_info.get("games"):
                    best["trends"] = compute_trends(p_info["games"], stat_key, best["line"], opp_abbr, is_home)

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
    print(f"Saved ALL-UNDER AI picks with trends & DvP for {len(ai_suggestions)} games (nba/ai_picks).")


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