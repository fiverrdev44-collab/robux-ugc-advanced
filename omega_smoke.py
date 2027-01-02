"""Read-only operational check. Only bounded timings and query counts go to stdout."""
import os
from time import monotonic
from statistics import median
from contextlib import closing, redirect_stdout, redirect_stderr
import psycopg2


def smoke():
    from omega_command import run, paginate
    class Counter:
        def __init__(self,cursor):
            self.cursor=cursor
            self.n=0
        def execute(self,*args):
            self.n+=1
            return self.cursor.execute(*args)
        def __getattr__(self,k):
            return getattr(self.cursor,k)

    results=[]
    with closing(psycopg2.connect(os.environ["DATABASE_URL"],connect_timeout=8,
            options="-c default_transaction_read_only=on -c TimeZone=UTC -c statement_timeout=15000")) as conn:
        with conn.cursor() as cur:
            cur.execute("SHOW transaction_read_only")
            assert cur.fetchone()==("on",)
            cur.execute("""SELECT i.id FROM items i WHERE i.asset_type_id=92 AND i.name IS NOT NULL
                           ORDER BY (lower(i.creator_type)='group' AND creator_id=852118640) DESC NULLS LAST,
                                    (lower(i.name) LIKE '%arcade%') DESC, fetched_at DESC NULLS LAST LIMIT 1""")
            target=cur.fetchone()[0]
            from revive_background import evaluate,queries
            from revive_report import render
            from vanta_ui import clean
            from omega_store import collect
            data=collect(cur,[target])
            recovery=evaluate(data,target,"",[])
            pages=render(recovery,[],"database only",True,queries(recovery["item"],""))
            assert len(pages)==7 and all(pages.values())
            drafts=recovery["options"]
            if drafts:
                assert drafts[0] in pages["Overview"][0].description
                assert drafts[0] in pages["Best Title"][0].description
                assert all(any(clean(t,80) in page.description for page in pages["Alternatives"]) for t in drafts[1:])
            from omega_portfolio import outcomes,portfolio
            from omega_scanner import coverage
            from omega_research import history
            from background_observatory import read_panels,summarize
            cur.execute("SELECT id FROM bg92_reviews LIMIT 0")
            cur.execute("SELECT day_no FROM bg92_checkpoints LIMIT 0")
            summarize(read_panels(cur,["arcade background"]),[target])
            portfolio(outcomes(cur))
            assert coverage(cur)
            history(cur,[target])
            for mode in ("quick","deep"):
                times=[]
                for _ in range(3):
                    counter=Counter(cur)
                    start=monotonic()
                    report=run(counter,[target],{mode},"",write=False)
                    assert "Overview" in report and (mode=="quick" or len(report)==7)
                    assert all(len(page.encode("utf-16-le"))<3900
                               for lines in report.values() for page in paginate(lines))
                    times.append(round(1000*(monotonic()-start),1))
                results.append((mode,median(times),max(times),counter.n))
            # Exercise the exact default first page on a young public listing.
            # Only the pass state leaves the read-only session.
            cur.execute("""SELECT id FROM items WHERE asset_type_id=92
                           AND created_at>now()-interval '14 days' AND created_at<=now()
                           AND lower(name) ~ '(^| )(arcade|forest|bedroom|beach|castle|runway|garden|cafe)( |$)'
                           AND lower(name) !~ 'ignore|instructions|prompt|assistant|developer|secret|system|key|token'
                           ORDER BY created_at DESC LIMIT 1""")
            young=cur.fetchone()
            if young:
                pages=run(cur,[young[0]],set(),"",write=False)
                first=paginate(pages["Overview"])[0]
                assert "NEW LISTING" in first and "alternatives**" in first
                assert "Listing and market data" in first
    return results,bool(young),len(drafts)


if __name__=="__main__":
    try:
        with open(os.devnull,"w") as sink,redirect_stdout(sink),redirect_stderr(sink):
            result,young,draft_count=smoke()
    except Exception as exc:
        print("Omega read-only check failed",type(exc).__name__)
        raise SystemExit(1)
    print("Revive read-only sections",7,"drafts",draft_count)
    print("Omega read-only young listing report", "passed" if young else "no eligible sample")
    for mode,typical,worst,n in result:
        print("Omega read-only",mode,"median_ms",typical,"max_ms",worst,"statements",n)
