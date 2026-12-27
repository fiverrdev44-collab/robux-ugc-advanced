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
    return results


if __name__=="__main__":
    try:
        with open(os.devnull,"w") as sink,redirect_stdout(sink),redirect_stderr(sink):
            result=smoke()
    except Exception as exc:
        print("Omega read-only check failed",type(exc).__name__)
        raise SystemExit(1)
    for mode,typical,worst,n in result:
        print("Omega read-only",mode,"median_ms",typical,"max_ms",worst,"statements",n)
