from collections import Counter

from jobalerts import pipeline
from jobalerts.models import Job


class FakeStore:
    def __init__(self):
        self.forgotten = []

    def applied_at(self, title_key):
        return None

    def save_decision(self, job, decision):
        pass

    def forget(self, key, fingerprint=None):
        self.forgotten.append(key)


def test_failed_alert_is_retried_next_run(monkeypatch):
    def discord_down(*args, **kwargs):
        raise RuntimeError("Discord said 503")

    monkeypatch.setattr(pipeline.notifier, "send", discord_down)
    monkeypatch.setattr(pipeline, "second_opinion", lambda job, decision, store: decision)
    job = Job(source="greenhouse", company="Acme", job_id="1", title="Software Engineer, New Grad",
              location="Remote US", url="https://example.com/1")
    store, counts = FakeStore(), Counter()
    assert pipeline.process(job, store, counts) is False
    assert store.forgotten == [job.key]
    assert counts["failed"] == 1



def test_missing_greenhouse_description_is_retried_not_alerted(monkeypatch):
    sent = []
    monkeypatch.setattr(pipeline.notifier, "send", lambda *args, **kwargs: sent.append(args))
    job = Job(source="greenhouse", company="Acme", job_id="2", title="Software Engineer",
              location="Remote US", url="https://example.com/2", description="")
    store, counts = FakeStore(), Counter()
    assert pipeline.process(job, store, counts) is False
    assert store.forgotten == [job.key] and not sent


def test_more_than_three_from_one_company_are_grouped(monkeypatch):
    cards = []
    monkeypatch.setattr(pipeline.notifier, "send", lambda job, *args, **kwargs: cards.append(job.title))
    monkeypatch.setattr(pipeline, "second_opinion", lambda job, decision, store: decision)
    sent, overflow, counts = Counter(), [], Counter()
    for n in range(5):
        job = Job(source="lever", company="BigCo", job_id=str(n), title=f"Software Engineer, New Grad {n}",
                  location="Remote US", url=f"https://example.com/{n}", description="Python.")
        pipeline.process(job, FakeStore(), counts, sent, overflow)
    assert len(cards) == 3 and len(overflow) == 2