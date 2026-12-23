import unittest
from itertools import product
from paging import simulate,first_error,find_counterexample

def reference(refs, n, alg):
    """独立参考实现。为每页记录入场时刻或最近使用时刻，按最小时间淘汰。"""
    stamps={}
    for i,p in enumerate(refs):
        missed=p not in stamps
        removed=None
        if missed and len(stamps)==n:
            removed=min(stamps,key=stamps.get)
            del stamps[removed]
        if missed or alg=='LRU':
            stamps[p]=i
        yield missed,removed,sorted(stamps)

class PagingTest(unittest.TestCase):
    def test_exhaustive(self):
        compared=0
        for length in range(1,7):
            for seq in product((0,1,2),repeat=length):
                for frames in (1,2,3):
                    for alg in ('FIFO','LRU'):
                        r=simulate(seq,frames,alg)
                        self.assertEqual([(x['fault'],x['evicted'],sorted(p for p in x['slots'] if p is not None)) for x in r['trace']],list(reference(seq,frames,alg)))
                        self.assertEqual(r['faults'],sum(x['fault'] for x in r['trace']))
                        compared+=1
        self.assertEqual(compared,6552)
    def test_anomaly(self):
        seq=[1,2,3,4,1,2,5,1,2,3,4,5]
        self.assertEqual([simulate(seq,n,a)['faults'] for a in ('FIFO','LRU') for n in (3,4)],[9,10,10,8])
    def test_short(self):
        self.assertEqual(find_counterexample(),([1,2,1,3],1,2))
    def test_grade(self):
        r=simulate([1,2,1,3],2)
        self.assertEqual(first_error(r,[{'resident':[1]},{'resident':[2,1]}]),dict(checked=2,mismatch=None))
        ans=[{'fault':True},{'fault':True},{'fault':False},{'evicted':2}]
        self.assertEqual(first_error(r,ans),dict(step=4,field='evicted',submitted=2,expected=1,prior_order=[1,2]))
        ans[1]={'fault':False}
        self.assertEqual(first_error(r,ans)['step'],2)
    def test_invalid(self):
        for args in (([],1),([1],0),([1],1,"OPT"),([True],1),([-1],1),([1]*101,3)):
            with self.assertRaises(ValueError):simulate(*args)
        for ans in ([],[{}],[{'fault':1}],[{'resident':[0,0]}],[{'evicted':'3'}]):
            with self.assertRaises(ValueError):first_error(simulate([0],1),ans)
if __name__=='__main__':
    unittest.main()
