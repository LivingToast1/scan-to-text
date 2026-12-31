import unittest
import numpy as np
from scantotext.engine.recovery import restore_words, split_rows, bands
from scantotext.engine.leaders import mark
from scantotext.engine.twocol import trace_rule


def lines(*texts):
    return [((1, 0, i), [[word, 80, 1, 40*i+5, 12, 40*i+26] for word in text.split()])
            for i, text in enumerate(texts)]


class Recovery(unittest.TestCase):
    def test_drift(self):
        ink = np.zeros((600, 200), bool)
        for y in range(60, 540):
            ink[y, 80+y//30:82+y//30] = True
        mask, at = trace_rule(ink, 100, 1)
        self.assertTrue(mask[90:510].all())
        self.assertGreater(at[500]-at[90], 10)
        self.assertFalse(trace_rule(ink[:120], 100, 1)[0].any())

    def test_rows(self):
        self.assertFalse(split_rows(lines('London 1891, 1892, 1893')*4))
        self.assertFalse(split_rows(lines('A .... 1', 'B .... 2') +
            [((2,0,i), row) for i, (_,row) in enumerate(lines('other refer-', 'ences', 'C .... 3'))]))
        table = lines('town 1,000 2 3', 'city 3,000 4 5', 'total 4,000 6 8')
        self.assertEqual([tag for tag,_ in bands([('body',table)])], ['row']*3)

    def test_dots(self):
        ink = np.zeros((180, 300), bool)
        for y in range(22, 160, 40):
            for x in range(60,240,16):
                ink[y:y+4,x:x+4] = True
        data = lines(*(['Town .. 123']*4))
        self.assertEqual(len(split_rows(mark(data,ink,400))),4)
        self.assertFalse(split_rows(mark(data,ink[:100],400)))
        for row in ('County 123','County …'):
            self.assertEqual(len(split_rows(mark(lines(*([row]*4)),ink,400))),4)

    def test_context(self):
        a = [('margin',lines('heading')), ('body',lines('the inating, word'))]
        b = [('body',lines('the disseminating word'))]
        r = {('the','disseminating','word')}
        refs = [r, r | {('one','two','three')}]
        self.assertFalse(restore_words(a,b,[r,r]))
        self.assertEqual(restore_words(a,b,refs), [(2,'inating,','disseminating,')])
        self.assertEqual(a[0][1][0][1][0][0],'heading')
        for old,new in [('men','gentlemen'),('xiv','xivth'),('Smith','Smyth')]:
            r = {('the',new.lower(),'word')}
            self.assertFalse(restore_words([('body',lines('the '+old+' word'))],
                [('body',lines('the '+new+' word'))],[r,r | {('one','two','three')}]))
