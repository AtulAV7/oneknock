"""Many claimers at once: threads, then separate processes, against one registry file. Synthetic people only."""
import multiprocessing as mp
import threading
from collections import Counter

from oneknock.registry import Registry


def _race(n, fn):
    gate, out, lock = threading.Barrier(n), [], threading.Lock()

    def run(i):
        gate.wait()
        r = fn(i)
        with lock:
            out.append(r)
    ts = [threading.Thread(target=run, args=(i,)) for i in range(n)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    return out


def test_forty_threads_one_person_exactly_one_grant(tmp_path):
    path = tmp_path / "r.db"
    Registry(path)
    out = _race(40, lambda i: Registry(path).claim(f"op{i}", {"email": "asha.rao@example.org"}, "email"))
    assert Counter(r["outcome"] for r in out) == {"granted": 1, "taken": 39}
    winner = next(r for r in out if r["outcome"] == "granted")["person"]["owner"]
    assert all(r["person"]["owner"] == winner for r in out)


def test_racers_using_different_identifiers_of_one_known_person(tmp_path):
    """Email, LinkedIn and X are already linked; operators race in on whichever one they happen to have."""
    path = tmp_path / "r.db"
    reg = Registry(path)
    pid = reg.claim("seed", {"email": "asha.rao@example.org", "linkedin": "in/asha-rao-example", "x": "@example_asha"},
                    "email")["person"]["person_id"]
    reg.release("seed", pid)
    ways = [("email", {"email": " Asha.Rao@Example.ORG "}), ("linkedin", {"linkedin": "linkedin.com/in/asha-rao-example/"}),
            ("x", {"x": "https://x.com/Example_Asha"})]
    out = _race(30, lambda i: Registry(path).claim(f"op{i}", ways[i % 3][1], ways[i % 3][0]))
    assert Counter(r["outcome"] for r in out) == {"granted": 1, "taken": 29}
    assert reg.stats()["people"] == 1


def test_many_people_many_operators_every_person_granted_once(tmp_path):
    path = tmp_path / "r.db"
    reg = Registry(path)
    people, operators = 60, 6
    out = _race(operators, lambda i: [Registry(path).claim(f"op{i}", {"email": f"person{p}@example.org"}, "email")
                                      ["outcome"] for p in range(people)])
    flat = Counter(o for per_op in out for o in per_op)
    assert flat == {"granted": people, "taken": people * (operators - 1)}
    s = reg.stats()
    assert s["states"]["claimed"] == people and sum(o["claimed"] for o in s["owners"].values()) == people


def _proc(path, i, start, q):
    start.wait()
    q.put(Registry(path).claim(f"proc{i}", {"x": "@example_asha"}, "x")["outcome"])


def test_separate_processes_one_person_exactly_one_grant(tmp_path):
    path = str(tmp_path / "r.db")
    Registry(path)
    ctx = mp.get_context("spawn")
    start, q = ctx.Event(), ctx.Queue()
    ps = [ctx.Process(target=_proc, args=(path, i, start, q)) for i in range(8)]
    [p.start() for p in ps]
    start.set()
    got = Counter(q.get(timeout=60) for _ in ps)
    [p.join(30) for p in ps]
    assert got == {"granted": 1, "taken": 7}


def test_a_claim_and_a_send_cannot_interleave_into_two_owners(tmp_path):
    path = tmp_path / "r.db"
    reg = Registry(path)

    def go(i):
        r = Registry(path)
        c = r.claim(f"op{i}", {"linkedin": "in/ben-okoro-example"}, "linkedin")
        if c["outcome"] == "granted":
            return r.sent(f"op{i}", c["person"]["person_id"])["outcome"]
        return r.sent(f"op{i}", c["person"]["person_id"])["outcome"]      # the losers try to cheat
    out = Counter(_race(20, go))
    assert out == {"recorded": 1, "not_yours": 19}
    assert reg.stats()["states"]["sent"] == 1
