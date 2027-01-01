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
    from background_market_worker import due_ids
    assert due_ids(cur,3)==[]
    cur.execute("INSERT INTO items(id,name,asset_type_id,created_at) VALUES (6,'Another scene',92,now()-interval '8 days'),(7,'Hat',8,now())")
    assert due_ids(cur,3)==[6]
    cur.execute("DELETE FROM items WHERE id IN (6,7)")
    from background_observatory import read_panels
    assert read_panels(cur,["arcade background"])[0]["hits"][1]["pos"]==2
    data = analyze_stored_backgrounds(cur, {}, "neon arcade", stamp)
    assert data["angles"][0]["median_week"] == 7, data
    assert find_rising_gaps(cur,7,"backgrounds")["candidates"]
    from background_portfolio import diagnosis, portfolio
    cur.execute("""
        CREATE TEMP TABLE my_sales(asset_id bigint,amount_robux integer,amount_semantics text,
                                   sale_time timestamptz,status text);
        INSERT INTO my_sales VALUES(1,60,'inferred_combined',now(),'Complete'),
            (1,30,'verified_net',now(),'Complete'),(1,NULL,'pending_or_range',now(),'Complete'),
            (NULL,999,'verified_net',now(),'Complete');
    """)
    text = portfolio(cur)
    assert "verified net R$ 30" in text and "inferred combined R$ 60" in text and "1 unclassified" in text
    assert "Weekly change" in diagnosis(cur,1,"Neon Arcade Background",50)
    from background_market_worker import DISCOVERY, plan_cycle
    from background_research import discovery_summary, owner_sales, read_market, study
    store_visibility(cur,[(DISCOVERY,stamp,30,[(7,hit)])],pressured=True)
    assert "#7" in discovery_summary(cur)
    assert "unfiltered catalog API #7" in visibility(cur,[1])[0]
    assert plan_cycle(cur,stamp)[1]==1
    cur.execute("""
        ALTER TABLE my_sales ADD COLUMN transaction_id text;
        UPDATE my_sales SET transaction_id='checked' WHERE amount_robux=30;
        INSERT INTO my_sales VALUES (2,123,'verified_net',now(),'Complete','duplicate'),
                                    (3,123,'verified_net',now(),'Complete','duplicate');
        UPDATE item_history SET favorite_count=CASE
            WHEN snapshot_at=now() THEN 12 WHEN snapshot_at=now()-interval '3 days' THEN 3 ELSE 0 END;
    """)
    cur.execute("ALTER TABLE my_sales ADD COLUMN group_id bigint DEFAULT 852118640")
    linked=owner_sales(cur)
    assert len(linked)==1 and linked[0][3]==30,linked
    data=study(read_market(cur),linked)
    assert data["ideas"][0]["rate"]==3 and data["ideas"][0]["net"]==30, data
    print("PASS background panels, discovery, paired research and private accounting PostgreSQL")
finally:
    conn.rollback()
    conn.close()
