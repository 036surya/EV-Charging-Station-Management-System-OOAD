import pymysql
import pymysql.cursors
from config import Config

def get_db_connection(use_db=True):
    """
    Establish a connection to the MySQL server.
    Returns a PyMySQL connection object with DictCursor.
    """
    kwargs = {
        'host': Config.DB_HOST,
        'port': Config.DB_PORT,
        'user': Config.DB_USER,
        'password': Config.DB_PASSWORD,
        'charset': Config.DB_CHARSET,
        'cursorclass': pymysql.cursors.DictCursor,
        'autocommit': False
    }
    if use_db:
        kwargs['database'] = Config.DB_NAME

    try:
        return pymysql.connect(**kwargs)
    except pymysql.MySQLError as err:
        print(f"[Database Error] Connection failed: {err}")
        raise

def query_all(sql, params=None):
    """Execute a SELECT query and return all matching rows as dictionaries."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params or ())
            result = cursor.fetchall()
        return result
    finally:
        conn.close()

def query_one(sql, params=None):
    """Execute a SELECT query and return the first matching row as a dictionary."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params or ())
            result = cursor.fetchone()
        return result
    finally:
        conn.close()

def execute_query(sql, params=None):
    """Execute an INSERT, UPDATE, or DELETE query and commit changes."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            affected = cursor.execute(sql, params or ())
        conn.commit()
        return affected
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

def execute_insert(sql, params=None):
    """Execute an INSERT statement and return the inserted row ID."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cursor:
            cursor.execute(sql, params or ())
            last_id = cursor.lastrowid
        conn.commit()
        return last_id
    except Exception as e:
        conn.rollback()
        raise e
    finally:
        conn.close()

def init_database_if_needed():
    """
    Verify that the database and required tables exist.
    If the database is missing, automatically initialize it from database.sql.
    """
    try:
        conn = get_db_connection(use_db=False)
        with conn.cursor() as cursor:
            cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{Config.DB_NAME}` DEFAULT CHARACTER SET {Config.DB_CHARSET}")
            cursor.execute(f"USE `{Config.DB_NAME}`")
            cursor.execute("SHOW TABLES LIKE 'charging_stations'")
            table = cursor.fetchone()
            
            if not table:
                print(f"[Database Info] Initializing database tables from {Config.SQL_FILE}...")
                if Config.SQL_FILE.exists():
                    with open(Config.SQL_FILE, 'r', encoding='utf-8') as f:
                        sql_content = f.read()
                    
                    # Split into individual SQL commands
                    statements = []
                    current = []
                    for line in sql_content.splitlines():
                        s = line.strip()
                        if s.startswith('--') or not s:
                            continue
                        current.append(line)
                        if s.endswith(';'):
                            statements.append('\n'.join(current))
                            current = []
                    
                    for stmt in statements:
                        if stmt.strip():
                            cursor.execute(stmt)
                    conn.commit()
                    print("[Database Info] Database and tables successfully initialized!")
                else:
                    print(f"[Database Warning] SQL schema file not found at {Config.SQL_FILE}")
            else:
                print("[Database Info] smartev_charge_db is ready and connected.")
        conn.close()
        return True
    except Exception as e:
        print(f"[Database Error] Could not initialize database: {e}")
        return False
