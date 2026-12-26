from datetime import datetime, timezone
from test_phase2_pg_integration import open_test_connection
from background_market_worker import store_visibility
from background_opportunities import analyze_stored_backgrounds, visibility
from rising_gaps import find_rising_gaps

conn = open_test_connection()
try:
    cur = conn.cursor()
    cur.execute("""
        CREATE TEMP TABLE items (id bigint,name text,asset_type_id int,favorite_count int,
            favorite_status text,price int,created_at timestamptz,creator_type text,
            creator_id bigint,fetched_at timestamptz);
        CREATE TEMP TABLE item_history(id serial,item_id bigint,favorite_count int,snapshot_at timestamptz);
        CREATE TEMP TABLE search_queries(id serial,query text unique,family text,source text,
            enabled boolean,updated_at timestamptz);
        CREATE TEMP TABLE search_runs(id serial,query_id int,started_at timestamptz,
            finished_at timestamptz,status text,endpoint text,sort_type text,filters jsonb,
            pages int,results_seen int,source text);
        CREATE TEMP TABLE search_observations(run_id int,query_id int,item_id bigint,
            position int,page int,name text,favorite_count int,price int,is_exact boolean,
            observed_at timestamptz,unique(run_id,item_id));
        INSERT INTO items SELECT i,'Neon Arcade Background',92,10,'known',50,now()-interval '15 days',
            'User',i,now() FROM generate_series(1,5) i;
        INSERT INTO item_history(item_id,favorite_count,snapshot_at)
            SELECT id,greatest(0,7-d),now()-d*interval '1 day'
            FROM items CROSS JOIN generate_series(0,14) d;
    """)
    cur.execute("SELECT now()")
    stamp = cur.fetchone()[0]
    hit = dict(id=1,name="Neon Arcade Background",favorite_count=10,price=50)
    store_visibility(cur,[("arcade background",stamp,30,[(2,hit),(3,hit)])])
    assert "#2/30" in visibility(cur,[1])[0]
    data = analyze_stored_backgrounds(cur, {}, "neon arcade", stamp)
    assert data["angles"][0]["median_week"] == 7, data
    assert find_rising_gaps(cur,7,"backgrounds")["candidates"]
    print("PASS background panels PostgreSQL")
finally:
    conn.rollback()
    conn.close()
