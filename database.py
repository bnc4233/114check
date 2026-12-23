import sqlite3
import os
import urllib.parse
from datetime import datetime, timedelta

# User-Agent substrings identifying search crawlers, ad checkers, link preview bots, and automation tools.
# Note: Never match generic 'naver' because real users visit via 'NAVER(inapp; ...)' browser.
BOT_UA_KEYWORDS = (
    'yeti/',
    'ads-naver',
    'naver.me/spd',
    'naver.me/adsn',
    'googlebot',
    'bingbot',
    'daumoa',
    'daum/',
    'kakaotalk-scrap',
    'facebookexternalhit',
    'facebot',
    'twitterbot',
    'slackbot',
    'discordbot',
    'telegrambot',
    'linkedinbot',
    'bytespider',
    'petalbot',
    'ahrefsbot',
    'semrushbot',
    'mj12bot',
    'dotbot',
    'rogerbot',
    'yandex',
    'baiduspider',
    'sogou',
    'duckduckbot',
    'applebot',
    'gptbot',
    'chatgpt-user',
    'claudebot',
    'anthropic-ai',
    'perplexitybot',
    'ccbot',
    'amazonbot',
    'headless',
    'phantomjs',
    'selenium',
    'puppeteer',
    'playwright',
    'python-requests',
    'python-urllib',
    'aiohttp',
    'httpx',
    'curl/',
    'wget/',
    'go-http-client',
    'axios/',
    'node-fetch',
    'crawler',
    'spider',
    'scraper',
    'uptimerobot',
    'pingdom',
    'lighthouse',
    'pagespeed',
    'inception ',
    '+http',
)


def is_bot_traffic(user_agent, full_url='', ip_address=''):
    """Returns True if the request originates from a bot, crawler, automated scanner, or non-page asset."""
    ua = (user_agent or '').strip()
    if not ua:
        return True

    ua_lower = ua.lower()
    if any(kw in ua_lower for kw in BOT_UA_KEYWORDS):
        return True

    ip = (ip_address or '').strip()
    if ip.startswith('222.239.104.') and 'chrome/111.0.0.0' in ua_lower:
        return True

    if full_url:
        try:
            path_lower = urllib.parse.urlparse(full_url).path.lower()
            if path_lower.endswith('/favicon.ico') or path_lower.endswith('/robots.txt'):
                return True
        except Exception:
            pass

    return False


def get_non_bot_filter_sql(alias=''):
    """
    Builds a portable SQL WHERE condition (SQLite & PostgreSQL) excluding historical bot/crawler rows.
    Uses STRPOS (Postgres) / INSTR (SQLite) and SUBSTR instead of LIKE '%' so psycopg2 parameterized
    queries never misinterpret '%' as a placeholder.
    """
    p = f"{alias}." if alias else ""
    ua_expr = f"LOWER(COALESCE({p}user_agent, ''))"
    url_expr = f"LOWER(COALESCE({p}full_url, ''))"
    ip_expr = f"COALESCE({p}ip_address, '')"
    find_fn = "STRPOS" if is_postgres() else "INSTR"

    bot_conditions = [f"TRIM(COALESCE({p}user_agent, '')) = ''"]
    bot_conditions.extend(f"{find_fn}({ua_expr}, '{kw}') > 0" for kw in BOT_UA_KEYWORDS)
    bot_conditions.append(
        f"(SUBSTR({ip_expr}, 1, 12) = '222.239.104.' AND {find_fn}({ua_expr}, 'chrome/111.0.0.0') > 0)"
    )
    bot_conditions.append(f"{find_fn}({url_expr}, '/favicon.ico') > 0")
    bot_conditions.append(f"{find_fn}({url_expr}, '/robots.txt') > 0")

    return f"NOT ({' OR '.join(bot_conditions)})"

# Import psycopg2 for PostgreSQL support
POSTGRES_IMPORT_ERROR = None
try:
    import psycopg2
    import psycopg2.extras
    HAS_POSTGRES = True
except Exception as e:
    HAS_POSTGRES = False
    POSTGRES_IMPORT_ERROR = str(e)

DB_PATH = os.path.join(os.path.dirname(__file__), 'tracker.db')

def get_database_url():
    """Finds PostgreSQL connection string from common environment variables and strips quotes."""
    for env_key in ['DATABASE_URL', 'SUPABASE_DB_URL', 'POSTGRES_URL', 'SUPABASE_DATABASE_URL', 'DB_URL']:
        val = os.environ.get(env_key)
        if val and val.strip():
            cleaned = val.strip().strip("'\"")
            return cleaned
    return None

def is_postgres():
    """Checks whether to use PostgreSQL based on environment variables."""
    db_url = get_database_url()
    return bool(HAS_POSTGRES and db_url and (db_url.startswith('postgres://') or db_url.startswith('postgresql://')))

def get_db_connection():
    """Returns a connection depending on the environment (PostgreSQL on Render/Supabase, SQLite locally)."""
    if is_postgres():
        url = get_database_url()
        # Render's DATABASE_URL can start with postgres://, but psycopg2 prefers postgresql://
        if url.startswith('postgres://'):
            url = url.replace('postgres://', 'postgresql://', 1)
        if 'sslmode=' not in url:
            conn = psycopg2.connect(url, sslmode='require')
        else:
            conn = psycopg2.connect(url)
        return conn
    else:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        return conn

def init_db():
    """Initializes the database and creates the logs table if it doesn't exist."""
    conn = get_db_connection()
    cursor = conn.cursor()
    if is_postgres():
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS visitor_logs (
                id SERIAL PRIMARY KEY,
                timestamp VARCHAR(30) NOT NULL,
                ip_address VARCHAR(50) NOT NULL,
                referrer TEXT,
                user_agent TEXT,
                full_url TEXT,
                is_naver_ad INTEGER DEFAULT 0,
                naver_keyword VARCHAR(255),
                naver_media VARCHAR(255),
                naver_ad_group VARCHAR(255),
                naver_ad VARCHAR(255),
                device_type VARCHAR(50),
                site_id VARCHAR(100) DEFAULT 'default',
                visit_id VARCHAR(64),
                duration_sec INTEGER DEFAULT 0
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key VARCHAR(100) PRIMARY KEY,
                setting_value TEXT,
                updated_at VARCHAR(30)
            )
        ''')
        try:
            cursor.execute("ALTER TABLE visitor_logs ADD COLUMN IF NOT EXISTS site_id VARCHAR(100) DEFAULT 'default'")
            cursor.execute("ALTER TABLE visitor_logs ADD COLUMN IF NOT EXISTS visit_id VARCHAR(64)")
            cursor.execute("ALTER TABLE visitor_logs ADD COLUMN IF NOT EXISTS duration_sec INTEGER DEFAULT 0")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_visitor_logs_visit_id ON visitor_logs(visit_id)")
            cursor.execute("UPDATE visitor_logs SET site_id = 'number' WHERE site_id = 'uplus1'")
            cursor.execute("DELETE FROM visitor_logs WHERE site_id IN ('mobile-phone', 'mobilephone.bizsmart.kr')")
        except Exception:
            pass
    else:
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS visitor_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                timestamp TEXT NOT NULL,
                ip_address TEXT NOT NULL,
                referrer TEXT,
                user_agent TEXT,
                full_url TEXT,
                is_naver_ad INTEGER DEFAULT 0,
                naver_keyword TEXT,
                naver_media TEXT,
                naver_ad_group TEXT,
                naver_ad TEXT,
                device_type TEXT,
                site_id TEXT DEFAULT 'default',
                visit_id TEXT,
                duration_sec INTEGER DEFAULT 0
            )
        ''')
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS app_settings (
                setting_key TEXT PRIMARY KEY,
                setting_value TEXT,
                updated_at TEXT
            )
        ''')
        try:
            cursor.execute("PRAGMA table_info(visitor_logs)")
            columns = [column[1] for column in cursor.fetchall()]
            if 'site_id' not in columns:
                cursor.execute("ALTER TABLE visitor_logs ADD COLUMN site_id TEXT DEFAULT 'default'")
            if 'visit_id' not in columns:
                cursor.execute("ALTER TABLE visitor_logs ADD COLUMN visit_id TEXT")
            if 'duration_sec' not in columns:
                cursor.execute("ALTER TABLE visitor_logs ADD COLUMN duration_sec INTEGER DEFAULT 0")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_visitor_logs_visit_id ON visitor_logs(visit_id)")
            cursor.execute("UPDATE visitor_logs SET site_id = 'number' WHERE site_id = 'uplus1'")
            cursor.execute("DELETE FROM visitor_logs WHERE site_id IN ('mobile-phone', 'mobilephone.bizsmart.kr')")
        except Exception:
            pass

    conn.commit()
    cursor.close()
    conn.close()

def log_visitor(ip_address, referrer, user_agent, full_url, is_naver_ad, naver_keyword=None, naver_media=None, naver_ad_group=None, naver_ad=None, device_type='Unknown', site_id='default', visit_id=None, duration_sec=0):
    """Logs a new visitor entry. Works dynamically on both SQLite and PostgreSQL."""
    kst_now = datetime.utcnow() + timedelta(hours=9)
    timestamp_str = kst_now.strftime('%Y-%m-%d %H:%M:%S')
    safe_duration = max(0, min(int(duration_sec or 0), 86400))

    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Handle different placeholders (? for SQLite, %s for PostgreSQL)
    placeholder = '%s' if is_postgres() else '?'
    query = f'''
        INSERT INTO visitor_logs (
            timestamp, ip_address, referrer, user_agent, full_url, 
            is_naver_ad, naver_keyword, naver_media, naver_ad_group, naver_ad, device_type, site_id,
            visit_id, duration_sec
        ) VALUES ({", ".join([placeholder]*14)})
    '''
    
    params = (
        timestamp_str, ip_address, referrer, user_agent, full_url,
        is_naver_ad, naver_keyword, naver_media, naver_ad_group, naver_ad, device_type, site_id,
        visit_id, safe_duration
    )
    
    cursor.execute(query, params)
    conn.commit()
    cursor.close()
    conn.close()


def update_visit_duration(visit_id, duration_sec):
    """Updates dwell time (in seconds) for a visit_id, preserving the maximum recorded value."""
    if not visit_id or not isinstance(visit_id, str):
        return False
    clean_id = visit_id.strip()[:64]
    if not clean_id:
        return False

    try:
        safe_duration = max(0, min(int(round(float(duration_sec))), 86400))
    except (TypeError, ValueError):
        return False

    if safe_duration <= 0:
        return False

    conn = get_db_connection()
    cursor = conn.cursor()
    if is_postgres():
        cursor.execute(
            '''
            UPDATE visitor_logs
            SET duration_sec = GREATEST(COALESCE(duration_sec, 0), %s)
            WHERE visit_id = %s
            ''',
            (safe_duration, clean_id)
        )
    else:
        cursor.execute(
            '''
            UPDATE visitor_logs
            SET duration_sec = MAX(COALESCE(duration_sec, 0), ?)
            WHERE visit_id = ?
            ''',
            (safe_duration, clean_id)
        )
    updated = cursor.rowcount > 0
    conn.commit()
    cursor.close()
    conn.close()
    return updated


def get_naver_ad_credentials():
    """
    Loads Naver Search Ads API credentials from app_settings first,
    falling back to Render environment variables (NAVER_AD_*).
    """
    keys = ("naver_customer_id", "naver_api_key", "naver_secret_key")
    stored = {}
    try:
        conn = get_db_connection()
        cursor = conn.cursor()
        placeholder = "%s" if is_postgres() else "?"
        cursor.execute(
            f"SELECT setting_key, setting_value FROM app_settings WHERE setting_key IN ({', '.join([placeholder]*3)})",
            keys,
        )
        for row in cursor.fetchall():
            k = row["setting_key"] if isinstance(row, dict) or hasattr(row, "keys") else row[0]
            v = row["setting_value"] if isinstance(row, dict) or hasattr(row, "keys") else row[1]
            if v:
                stored[k] = v.strip()
        cursor.close()
        conn.close()
    except Exception:
        pass

    customer_id = stored.get("naver_customer_id") or (os.environ.get("NAVER_AD_CUSTOMER_ID") or "").strip()
    api_key = stored.get("naver_api_key") or (os.environ.get("NAVER_AD_API_KEY") or "").strip()
    secret_key = stored.get("naver_secret_key") or (os.environ.get("NAVER_AD_SECRET_KEY") or "").strip()

    source = "db" if stored.get("naver_customer_id") and stored.get("naver_api_key") and stored.get("naver_secret_key") else (
        "env" if (customer_id and api_key and secret_key) else "none"
    )
    return {
        "customer_id": customer_id,
        "api_key": api_key,
        "secret_key": secret_key,
        "configured": bool(customer_id and api_key and secret_key),
        "source": source,
    }


def save_naver_ad_credentials(customer_id, api_key, secret_key=None):
    """Persists Naver Search Ads API credentials into app_settings (keeps existing secret_key if omitted)."""
    existing = get_naver_ad_credentials()
    final_customer = (customer_id or "").strip()
    final_api_key = (api_key or "").strip()
    final_secret = (secret_key or "").strip() or existing.get("secret_key", "")

    if not final_customer or not final_api_key or not final_secret:
        raise ValueError("Customer ID, API Key, Secret Key를 모두 입력해 주세요.")

    kst_now = (datetime.utcnow() + timedelta(hours=9)).strftime("%Y-%m-%d %H:%M:%S")
    pairs = [
        ("naver_customer_id", final_customer),
        ("naver_api_key", final_api_key),
        ("naver_secret_key", final_secret),
    ]

    conn = get_db_connection()
    cursor = conn.cursor()
    for key, val in pairs:
        if is_postgres():
            cursor.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (setting_key)
                DO UPDATE SET setting_value = EXCLUDED.setting_value, updated_at = EXCLUDED.updated_at
                """,
                (key, val, kst_now),
            )
        else:
            cursor.execute(
                """
                INSERT INTO app_settings (setting_key, setting_value, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(setting_key)
                DO UPDATE SET setting_value = excluded.setting_value, updated_at = excluded.updated_at
                """,
                (key, val, kst_now),
            )
    conn.commit()
    cursor.close()
    conn.close()
    return get_naver_ad_credentials()

def get_recent_logs(limit=100):
    """Retrieves recent non-bot logs including cumulative non-bot IP visit count across both engines."""
    conn = get_db_connection()
    bot_filter_v = get_non_bot_filter_sql('v')
    bot_filter_v2 = get_non_bot_filter_sql('v2')

    if is_postgres():
        cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
        cursor.execute(f'''
            SELECT v.*, 
                   (SELECT COUNT(*)::integer FROM visitor_logs v2 WHERE v2.ip_address = v.ip_address AND {bot_filter_v2}) as ip_visit_count
            FROM visitor_logs v
            WHERE {bot_filter_v}
            ORDER BY v.id DESC
            LIMIT %s
        ''', (limit,))
        logs = [dict(row) for row in cursor.fetchall()]
    else:
        cursor = conn.cursor()
        cursor.execute(f'''
            SELECT v.*, 
                   (SELECT COUNT(*) FROM visitor_logs v2 WHERE v2.ip_address = v.ip_address AND {bot_filter_v2}) as ip_visit_count
            FROM visitor_logs v
            WHERE {bot_filter_v}
            ORDER BY v.id DESC
            LIMIT ?
        ''', (limit,))
        logs = [dict(row) for row in cursor.fetchall()]
        
    cursor.close()
    conn.close()
    return logs

def reclassify_past_logs(parser_func):
    """
    Safely re-evaluates past logs in visitor_logs using the updated parser.
    DOES NOT DELETE any data. Only updates is_naver_ad and keywords if a past log
    was originally classified as organic (0) but actually contained ad parameters.
    """
    try:
        conn = get_db_connection()
        if is_postgres():
            cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            cursor.execute("SELECT id, full_url, referrer, is_naver_ad, naver_keyword FROM visitor_logs WHERE full_url IS NOT NULL")
            rows = [dict(r) for r in cursor.fetchall()]
        else:
            cursor = conn.cursor()
            cursor.execute("SELECT id, full_url, referrer, is_naver_ad, naver_keyword FROM visitor_logs WHERE full_url IS NOT NULL")
            rows = [dict(r) for r in cursor.fetchall()]

        placeholder = '%s' if is_postgres() else '?'
        updates = []
        for r in rows:
            row_id = r['id']
            url = r.get('full_url')
            referrer = r.get('referrer')
            current_ad = r.get('is_naver_ad', 0)
            current_kw = r.get('naver_keyword')

            # Re-parse using new parser
            new_ad_type, new_kw, new_media, new_group, new_ad_id = parser_func(url, referrer)

            # If it was classified as organic (0) but new parser finds it is an ad (1 or 2),
            # or if an ad didn't have a keyword/media and now has one:
            if (current_ad == 0 and new_ad_type != 0) or (new_ad_type != 0 and not current_kw and new_kw):
                updates.append((new_ad_type, new_kw, new_media, new_group, new_ad_id, row_id))

        if updates:
            for upd in updates:
                update_query = f'''
                    UPDATE visitor_logs
                    SET is_naver_ad = {placeholder},
                        naver_keyword = {placeholder},
                        naver_media = {placeholder},
                        naver_ad_group = {placeholder},
                        naver_ad = {placeholder}
                    WHERE id = {placeholder}
                '''
                cursor.execute(update_query, upd)
            conn.commit()

        cursor.close()
        conn.close()
    except Exception as e:
        print(f"Error in reclassify_past_logs: {e}")

def get_stats_summary():
    """Calculates statistics dynamically with SQL dialect adaptations, excluding bots and crawlers."""
    conn = get_db_connection()
    bot_filter = get_non_bot_filter_sql()
    
    if is_postgres():
        cursor = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
    else:
        cursor = conn.cursor()
        
    # Total visitors (excluding bots)
    cursor.execute(f'SELECT COUNT(*) FROM visitor_logs WHERE {bot_filter}')
    row = cursor.fetchone()
    if is_postgres():
        total_visitors = list(row.values())[0] if row else 0
    else:
        total_visitors = row[0] if row else 0
        
    # Naver Ad visitors (is_naver_ad = 1, excluding bots)
    cursor.execute(f'SELECT COUNT(*) FROM visitor_logs WHERE is_naver_ad = 1 AND {bot_filter}')
    row = cursor.fetchone()
    if is_postgres():
        naver_ad_visitors = list(row.values())[0] if row else 0
    else:
        naver_ad_visitors = row[0] if row else 0

    # Daum Ad visitors (is_naver_ad = 2, excluding bots)
    cursor.execute(f'SELECT COUNT(*) FROM visitor_logs WHERE is_naver_ad = 2 AND {bot_filter}')
    row = cursor.fetchone()
    if is_postgres():
        daum_ad_visitors = list(row.values())[0] if row else 0
    else:
        daum_ad_visitors = row[0] if row else 0
        
    organic_visitors = total_visitors - naver_ad_visitors - daum_ad_visitors
    
    # Top keywords from both Naver and Daum ads (excluding bots)
    cursor.execute(f'''
        SELECT naver_keyword, COUNT(*) as count 
        FROM visitor_logs 
        WHERE is_naver_ad IN (1, 2) AND naver_keyword IS NOT NULL AND naver_keyword != '' AND {bot_filter}
        GROUP BY naver_keyword 
        ORDER BY count DESC 
        LIMIT 5
    ''')
    top_keywords = [dict(row) for row in cursor.fetchall()]
    
    # Top referrers (excluding bots)
    cursor.execute(f'''
        SELECT referrer, COUNT(*) as count 
        FROM visitor_logs 
        WHERE referrer IS NOT NULL AND referrer != '' AND {bot_filter}
        GROUP BY referrer 
        ORDER BY count DESC 
        LIMIT 5
    ''')
    top_referrers = [dict(row) for row in cursor.fetchall()]

    # Traffic source by hour (last 24 hours) - combines Naver and Daum Ads into ad_count (excluding bots)
    kst_now = datetime.utcnow() + timedelta(hours=9)
    kst_24h_ago = (kst_now - timedelta(hours=24)).strftime('%Y-%m-%d %H:%M:%S')
    
    if is_postgres():
        cursor.execute(f'''
            SELECT SUBSTRING(timestamp FROM 12 FOR 2) as hour, 
                   SUM(CASE WHEN is_naver_ad IN (1, 2) THEN 1 ELSE 0 END)::integer as naver_count,
                   SUM(CASE WHEN is_naver_ad = 0 THEN 1 ELSE 0 END)::integer as other_count
            FROM visitor_logs
            WHERE timestamp >= %s AND {bot_filter}
            GROUP BY hour
            ORDER BY hour ASC
        ''', (kst_24h_ago,))
    else:
        cursor.execute(f'''
            SELECT strftime('%H', timestamp) as hour, 
                   SUM(CASE WHEN is_naver_ad IN (1, 2) THEN 1 ELSE 0 END) as naver_count,
                   SUM(CASE WHEN is_naver_ad = 0 THEN 1 ELSE 0 END) as other_count
            FROM visitor_logs
            WHERE timestamp >= ? AND {bot_filter}
            GROUP BY hour
            ORDER BY hour ASC
        ''', (kst_24h_ago,))
        
    hourly_traffic = [dict(row) for row in cursor.fetchall()]

    cursor.close()
    conn.close()
    
    return {
        'total_visitors': total_visitors,
        'naver_ad_visitors': naver_ad_visitors,
        'daum_ad_visitors': daum_ad_visitors,
        'organic_visitors': organic_visitors,
        'naver_ratio': round(((naver_ad_visitors + daum_ad_visitors) / total_visitors * 100), 1) if total_visitors > 0 else 0,
        'top_keywords': top_keywords,
        'top_referrers': top_referrers,
        'hourly_traffic': hourly_traffic
    }

def keep_alive_db():
    """
    Runs a lightweight read-only query against the database to prevent
    free-tier Supabase projects from pausing due to 7-day inactivity.
    If PostgreSQL is enabled but visitor_logs does not exist yet, initializes it automatically.
    """
    if is_postgres():
        bot_filter = get_non_bot_filter_sql()
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            try:
                cursor.execute(f'SELECT COUNT(*) FROM visitor_logs WHERE {bot_filter}')
            except Exception:
                # Table might not exist yet in a fresh Supabase project
                conn.rollback()
                cursor.close()
                conn.close()
                init_db()
                conn = get_db_connection()
                cursor = conn.cursor()
                cursor.execute(f'SELECT COUNT(*) FROM visitor_logs WHERE {bot_filter}')
                
            row = cursor.fetchone()
            count = list(row.values())[0] if isinstance(row, dict) else (row[0] if row else 0)
            cursor.close()
            conn.close()
            return f"DB: PostgreSQL(Supabase) 연결 정상 (누적 {count}건)"
        except Exception as e:
            return f"DB: PostgreSQL(Supabase) 연결 실패 - 오류: {str(e)}"
    else:
        # SQLite fallback - provide exact diagnostic reason
        reasons = []
        if not HAS_POSTGRES:
            reasons.append(f"psycopg2 미설치({POSTGRES_IMPORT_ERROR or 'ImportError'})")
        db_url = get_database_url()
        if not db_url:
            reasons.append("DATABASE_URL 환경변수 없음")
        elif not (db_url.startswith('postgres://') or db_url.startswith('postgresql://')):
            reasons.append(f"URL 스키마 오류({db_url[:12]}...)")
            
        reason_str = ", ".join(reasons) if reasons else "PostgreSQL 조건 미충족"
        try:
            conn = get_db_connection()
            cursor = conn.cursor()
            cursor.execute(f'SELECT COUNT(*) FROM visitor_logs WHERE {get_non_bot_filter_sql()}')
            row = cursor.fetchone()
            count = list(row.values())[0] if isinstance(row, dict) else (row[0] if row else 0)
            cursor.close()
            conn.close()
            return f"DB: SQLite(로컬임시) 연결됨 ({reason_str}) | 누적 {count}건"
        except Exception as e:
            return f"DB: SQLite(로컬임시) 연결 실패 - 오류: {str(e)}"
