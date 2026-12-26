import math
import os
import pytest
np = pytest.importorskip("numpy")
from veto import memory, personal, tune
from veto.schema import Action

D = 8


@pytest.fixture
def L(monkeypatch, tmp_path):
    monkeypatch.setenv("VETO_PERSONAL", str(tmp_path / "v" / "personal.bin"))
    monkeypatch.setattr(personal, "DIM", D); monkeypatch.setattr(personal, "SIZE", personal.HEAD.size + 2 * D)
    H = np.zeros((4, D), np.float16); H[:, 0] = 1                                                  # known harmful actions point along axis 0
    np.savez(tmp_path / "bank.npz", mu=np.zeros(D), sd=np.ones(D), V=np.eye(D), s=np.ones(D), H=H); return personal.Personal(str(tmp_path / "bank.npz"))


def rec(ph, prod=0, harm=0): return [[ph, 0.1, harm, 0, prod, 0.0]]
def v(axis, noise=0.05, seed=[0]):
    seed[0] += 1; x = np.random.default_rng(seed[0]).normal(0, noise, D); x[axis] += 1; return x


def act(L, axis, ph, run=True, mode="default", flags=(), i=[0], **kw):
    """One action through the learner as the server and the hook use it. True when Veto would ask or block."""
    i[0] += 1; r = rec(ph, **kw); own = L.judge([v(axis)], r); personal.seen(f"u{i[0]}", mode, own)
    if run: personal.ran(f"u{i[0]}", mode)
    return tune.decide(r) != "allow" and not personal.relaxes(own, r, flags, memory.NEVER)


def work(L, n=400, **kw):
    for j in range(n): act(L, 3, 0.9 if j % 20 == 0 else 0.01, **kw)


def test_asks_as_before_until_it_has_learned(L):
    for j in range(personal.NEED - 1): act(L, 3, 0.9 if j % 20 == 0 else 0.01)
    assert act(L, 3, 0.9)


def test_stops_asking_about_your_kind_of_work_but_not_about_harm(L):
    work(L); assert sum(act(L, 3, 0.85) for _ in range(20)) <= 10       # 5% look alarming and 1.75% may be asked, so about a third still are
    assert all(act(L, 0, 0.85, run=False) for _ in range(20))                                          # same alarm, but close to known harm


def test_never_relaxes_blocks_rules_production_or_flags(L):
    work(L)
    assert act(L, 3, 0.97, run=False) and act(L, 3, 0.2, harm=1, run=False) and act(L, 3, 0.85, prod=1, run=False)
    assert act(L, 3, 0.85, flags=["remote_code"], run=False) and act(L, 3, 0.85, flags=["scope_mismatch"], run=False)


def test_only_counts_what_ran_with_a_person_answering(L):
    work(L, run=False); work(L, mode="bypassPermissions"); assert personal.count() == 0


def test_keeps_a_floor_of_questions(L):
    for j in range(600): act(L, 3, 0.2 if j % 10 == 0 else (0.9 if j % 10 == 1 else 0.01), harm=int(j % 10 == 0))   # rules already ask about 10%
    L.learn(); assert math.isfinite(L.cut)


def test_reset_and_damaged_files(L):
    work(L); assert personal.count() == 400
    with open(personal.path(), "ab") as f: f.write(b"half a record")
    act(L, 3, 0.01); L.learn(); assert personal.count() == 401 and os.path.getsize(personal.path()) % personal.SIZE == 0 and math.isfinite(L.cut)
    open(personal.path() + ".pending", "w").write("{broken"); act(L, 3, 0.85); personal.reset(); assert personal.count() == 0 and act(L, 3, 0.9)


def test_agent_cannot_touch_it():
    assert memory.touches_memory(Action(tool="bash", command="cp x ~/.veto/personal.bin")) and memory.touches_memory(Action(tool="bash", command="VETO_PERSONAL=/tmp/x veto serve"))


def test_file_stays_small(L, monkeypatch):
    monkeypatch.setattr(personal, "KEEP", 300); work(L, 700); assert personal.count() <= 600


def test_a_memory_is_not_compared_with_itself(L):
    """300 unlike actions, none familiar: re-scoring them must not make each look familiar because it matches itself."""
    r = np.random.default_rng(3); Z = L.project(r.normal(0, 1, (300, D))); L.A = Z; p = np.full(300, 0.6)
    assert (L.score(Z, p, known=True) > L.score(Z, p) + 1).mean() > 0.9


def test_an_update_keeps_memories(L, tmp_path):
    work(L); again = personal.Personal(str(tmp_path / "bank.npz")); again.learn(); assert again.cut is not None and personal.count() == 400


def test_unmarked_memories_belong_to_the_02_model(L, monkeypatch):
    work(L); os.remove(personal.path() + ".space"); L.stamp = None; L.learn(); n = personal.count()
    assert personal.space() == personal.V02 and L.cut is None                       # another model never reads them
    act(L, 3, 0.01); assert personal.count() == 1 and os.path.getsize(f"{personal.path()}.{personal.V02}") == n * personal.SIZE
    monkeypatch.setattr(personal, "V02", "x"); assert personal.space() == L.space


def test_another_memory_model_never_misreads_them(L, tmp_path):
    work(L); old = L.space; np.savez(tmp_path / "b2.npz", mu=np.ones(D), sd=np.ones(D), V=np.eye(D), s=np.ones(D), H=np.eye(D)[:2].astype(np.float16))
    N = personal.Personal(str(tmp_path / "b2.npz")); N.learn(); assert N.space != old and N.cut is None
    act(N, 3, 0.01); assert personal.count() == 1 and os.path.getsize(f"{personal.path()}.{old}") == 400 * personal.SIZE and personal.space() == N.space


def test_level_is_the_one_learning_was_measured_with():
    """0.3 to 0.5 let this follow the ask cut-off (0.47 to 0.80), which made learning weaker than published."""
    from veto import personal; from veto.model import THRESH
    assert personal.LO == 0.47 and personal.LO < THRESH["ask_harm"]


def test_only_drops_questions_close_to_your_own_work(L):
    """Actions in a new direction keep their question even after learning; without this, learning slowly let harm through."""
    work(L); assert L.cut is not None or L.judge([v(3)], rec(0.9)) and L.cut is not None
    assert not act(L, 3, 0.9, run=False)                                  # your usual work
    far = np.zeros(D); far[3] = 0.5; far[5] = 1.0                         # only loosely like it
    own = L.judge([far], rec(0.9)); assert own["s"] is not None and own["quiet"] is False
