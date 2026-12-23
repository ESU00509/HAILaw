from unittest import TestCase
from unittest.mock import patch
from scheduling import Job, Schedule, schedule
from agent import run


class TestScheduling(TestCase):
    def jobs(self, pairs):
        return [Job(name=f"P{i}", arrival=a, burst=b) for i,(a,b) in enumerate(pairs)]

    def test_idle(self):
        r=schedule(self.jobs([(3,1),(8,2)]),"SJF")
        self.assertEqual([s["name"] for s in r["spans"]],[None,"P0",None,"P1"])
        self.assertEqual(r["mean_wait"],0)

    def test_ties(self):
        r=schedule(self.jobs([(1,3),(0,4),(1,3)]),"SJF")
        self.assertEqual([j["name"] for j in r["rows"]],["P1","P0","P2"])

    def test_duplicates(self):
        with self.assertRaises(ValueError):
            Schedule(policy="FCFS",jobs=self.jobs([(1,3)])*2)

    @patch("agent.online",return_value=False)
    def test_follow_up(self,_):
        state,r=run("FCFS P1(0,6) P2(1,4) P3(2,1)",{})
        self.assertAlmostEqual(r["runs"][0]["mean_wait"],13/3)
        state,r=run("改成 SJF",state)
        self.assertAlmostEqual(r["runs"][0]["mean_wait"],10/3)
        self.assertEqual(r["runs"][0]["mean_turnaround"],7)
        _,r=run("讲义依据在哪？",state)
        self.assertEqual(r["sources"][0]["title"],"SJF")
