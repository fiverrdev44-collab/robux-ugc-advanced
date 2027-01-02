"""Run in a uniquely named schema of the existing disposable integration database."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
from time import monotonic
from uuid import uuid4
from test_phase2_pg_integration import open_test_connection
from omega_command import run, InputError
from omega_store import sales_by_asset
from experiments import auto_apply_changes, mark_applied, measure_due

schema="omega_"+uuid4().hex
conn=open_test_connection()
conn.autocommit=True
cur=conn.cursor()
cur.execute(f"CREATE SCHEMA {schema}")
cur.execute(f"SET search_path TO {schema}")
try:
    cur.execute("""
      CREATE TABLE items(id bigint primary key,name text,creator_type text,creator_id bigint,creator_name text,
        created_at timestamptz,fetched_at timestamptz,favorite_status text,favorite_count int,
        price int,description text,updated_at timestamptz,asset_type_id int);
      CREATE TABLE launch_ledger(item_id bigint,published_at timestamptz);
      CREATE TABLE item_history(item_id bigint,snapshot_at timestamptz,favorite_count int,price int);
      CREATE INDEX history ON item_history(item_id,snapshot_at);
      CREATE TABLE creator_patterns(pattern_key text,pattern_value text);
      CREATE TABLE search_runs(id bigint,query_id bigint,started_at timestamptz,status text,
        sort_type text,source text,endpoint text,filters jsonb,results_seen int,pages int,error text);
      CREATE TABLE search_queries(id bigint,query text);
      CREATE TABLE search_observations(item_id bigint,position int,run_id bigint);
      CREATE TABLE learned_keywords(keyword text,score int);
      CREATE TABLE my_sales(group_id bigint,asset_id bigint,sale_time timestamptz,transaction_id text,
        status text,amount_robux int,amount_semantics text);
      CREATE TABLE recommendation_ledger(id serial primary key,item_id bigint,rec_type text,source text,
        created_at timestamptz default now(),status text,recommended_name text,applied_at timestamptz,
        measure_at timestamptz,application_status text,contaminated boolean,outcome jsonb,baseline_name text,
        baseline_price int,baseline_favs int,baseline_sales_30d int,baseline_velocity real,baseline_age_days real,
        evidence jsonb,hypothesis text,proposed_change jsonb,success_condition jsonb,alternatives jsonb,
        measured_at timestamptz,application_evidence jsonb,outcome_history jsonb,maturity text,recommended_price int);
      INSERT INTO items SELECT i,CASE WHEN i=1 THEN 'Arcade Arcade Background'
         WHEN i<=20 THEN 'Neon Arcade '||i||' Background' ELSE 'Lake '||i||' Background' END,
         'Group',CASE WHEN i=1 THEN 852118640 ELSE i END,'Example',now()-interval '100 days',
         now(),'known',80,50,'Arcade',NULL,92 FROM generate_series(1,4114) i;
      INSERT INTO items(id,asset_type_id) VALUES(5000,61);
      INSERT INTO item_history SELECT i,now()-d*interval '1 day',
         CASE WHEN i=1 THEN 40 ELSE 80-d END,50 FROM generate_series(1,1055) i CROSS JOIN generate_series(0,30) d;
      INSERT INTO my_sales VALUES
        (852118640,1,now()-interval '60 days','a','complete',30,'verified_net'),
        (852118640,1,now(),'b','complete',20,'verified_net'),
        (852118640,1,now(),'b','refunded',20,'verified_net'),
        (852118640,1,now(),'c','complete',20,'verified_net'),
        (852118640,1,now(),'c','complete',20,'verified_net'),
        (852118640,1,now(),NULL,'complete',100,'verified_net'),
        (123,1,now(),'x','complete',50,'verified_net'),
        (852118640,1,now(),'d','pending',40,'verified_net');
      ANALYZE items;
      ANALYZE item_history;
    """)
    sql=Path("migrations/2026-12-27_omega.sql").read_text().replace("public.",schema+".")
    cur.execute(sql)
    cur.execute(sql)
    for migration in ("bg92","bg92","bg92.rollback","bg92"):
        cur.execute(Path(f"migrations/2027-01-01_{migration}.sql").read_text().replace("public.",schema+"."))
    assert len(sales_by_asset(cur,[1])[1])==1
    from omega_portfolio import outcomes
    from omega_research import history
    from omega_scanner import coverage
    assert not outcomes(cur), "A refund, duplicate or other group leaked into store evidence"
    cur.execute("INSERT INTO my_sales VALUES (852118640,1,now(),'verified','complete',17,'verified_net')")
    linked=outcomes(cur)
    assert len(linked)==1 and linked[0][2:5]==(1,17,1)
    cur.execute("DELETE FROM my_sales WHERE transaction_id='verified'")
    assert history(cur,[1,2])[2]["windows"][7]["delta"]==7
    assert coverage(cur)[0].startswith("7d snapshot coverage")
    for iid in (5000,7777):
        try:
            run(cur,[iid],{"quick"},"",False)
        except InputError:
            continue
        raise AssertionError("wrong or unknown asset accepted")

    class Count:
        def __init__(self,c):
            self.c=c
            self.n=0
        def execute(self,*args):
            self.n+=1
            return self.c.execute(*args)
        def __getattr__(self,key):
            return getattr(self.c,key)

    for mode in ("quick","deep"):
        times=[]
        for _ in range(5):
            c=Count(cur)
            start=monotonic()
            pages=run(c,[1],{mode},"neon arcade",False)
            times.append(round(1000*(monotonic()-start),1))
            assert "RECOVERY_CANDIDATE" in str(pages["Overview"])
            assert c.n<=12
        print("Omega synthetic PostgreSQL",mode,"median ms",median(times),"max ms",max(times),"statements",c.n)

    def worker(_):
        other=open_test_connection()
        try:
            with other,other.cursor() as c:
                c.execute(f"SET search_path TO {schema}")
                return run(c,[1],{"deep"},"neon arcade")
        finally:
            other.close()
    with ThreadPoolExecutor(2) as pool:
        results=list(pool.map(worker,range(2)))
    cur.execute("SELECT count(*) FROM omega_history")
    assert cur.fetchone()==(1,)
    cur.execute("SELECT id,recommended_name FROM recommendation_ledger")
    rows=cur.fetchall()
    assert len(rows)==1
    rid,name=rows[0]
    cur.execute("UPDATE items SET name=%s WHERE id=1",(name,))
    assert auto_apply_changes(cur)==0
    from experiments import summary
    assert not summary(cur)["recent"]
    assert len(summary(cur,private=True)["recent"])==1
    cur.execute("UPDATE recommendation_ledger SET created_at=now()-interval '8 days', evidence=evidence-'reviewed_at'")
    assert mark_applied(cur,rid)[1]
    cur.execute("UPDATE items SET name='Arcade Arcade Background' WHERE id=1")
    worker(0)
    cur.execute("UPDATE items SET name=%s WHERE id=1",(name,))
    assert auto_apply_changes(cur)==0
    assert mark_applied(cur,rid)[1] is None
    assert mark_applied(cur,rid)[1]
    assert measure_due(cur,force=True)==0
    cur.execute("""UPDATE recommendation_ledger SET applied_at=now()-interval '14 days',measure_at=now();
                   UPDATE item_history SET favorite_count=40+greatest(0,14-extract(day from now()-snapshot_at)::int)*2
                   WHERE item_id=1""")
    assert measure_due(cur)==1
    cur.execute("SELECT outcome->>'result',application_status FROM recommendation_ledger")
    assert cur.fetchone()==("stronger","creator_reported")
    assert measure_due(cur)==0
    from background_feedback import checkpoints
    cur.execute("ALTER TABLE search_observations ADD COLUMN name text")
    assert checkpoints(cur)==4
    assert checkpoints(cur)==0
    cur.execute("SELECT day_no,evidence FROM bg92_checkpoints ORDER BY day_no")
    marks=cur.fetchall()
    assert [d for d,_ in marks]==[1,3,7,14]
    assert all(m["linked"] is None for _,m in marks)
    cur.execute("""INSERT INTO items VALUES(6000,'Japanese Neon Arcade Background','Group',
                   852118640,'Example',now()-interval '6 hours',now(),'known',17,50,NULL,NULL,92)""")
    from omega_command import paginate
    pages=run(cur,[6000],set(),"")
    opening=paginate(pages["Overview"])[0]
    assert "10 alternatives" in opening and "17 favorites" in opening and "NEW LISTING" in opening
    cur.execute("SELECT report, recommendation_id FROM omega_history WHERE item_id=6000")
    report, rec_id=cur.fetchone()
    assert rec_id is None and report["verdict"]=="TOO_EARLY" and not report["champion"]
    assert len(report["alternatives"])==11 and all(t in opening for t in report["alternatives"])
    cur.execute("SELECT count(*) FROM recommendation_ledger WHERE item_id=6000")
    assert cur.fetchone()==(0,)
    from revive_background import snapshot as revive_snapshot,stored,queries
    from revive_report import render
    cur.execute("""ALTER TABLE items ADD COLUMN creator_verified boolean;
                   ALTER TABLE item_history ADD COLUMN total_sales int;
                   ALTER TABLE item_history ALTER COLUMN snapshot_at SET DEFAULT now()""")
    def factory():
        db=open_test_connection()
        with db.cursor() as c:
            c.execute(f"SET search_path TO {schema}")
        return db
    cur.execute("SELECT now()")
    ts=cur.fetchone()[0]
    live=dict(id=7001,asset_type_id=92,name="Titanic Lost in the Ocean Background",
              description="April 1912. Somewhere in the North Atlantic. Just you and your companion",
              creator_verified=False,creator_type="Group",creator_id=852118640,creator_name="Example",
              price=200,favorite_count=4,created_at=ts,fetched_at=ts,updated_at=None,published_at=None)
    assert stored(factory,7001) is None
    for write in [False,True]:
        report=revive_snapshot(factory,live,[7001],"",[],write,True)
        assert len(report["options"])==11 and "Titanic" in report["options"][0]
        assert report["champion"] is None
        assert bool(stored(factory,7001))==write
    listing=stored(factory,7001)
    assert listing["price"]==200
    report=revive_snapshot(factory,listing,[7001],"",[],False,False)
    sections=render(report,[],"database only",True,queries(listing,""))
    assert len(sections)==7 and report["options"][0] in sections["Overview"][0].description
    assert all(t in sections["Alternatives"][0].description for t in report["options"][1:])
    cur.execute("SELECT count(*) FROM recommendation_ledger WHERE item_id=7001")
    assert cur.fetchone()==(0,)
    print("PASS Revive missing inventory, live insert, database-only delivery, ten alternatives, no premature intervention")
    print("PASS six-hour default Autopsy shows evidence, pick and ten alternatives without an intervention")
    print("PASS Omega migration twice, filtered sales, concurrency, identity, manual confirmation and mature control measurement")
finally:
    cur.execute("ROLLBACK")
    cur.execute(f"DROP SCHEMA {schema} CASCADE")
    conn.close()
