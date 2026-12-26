from collections import deque
from types import SimpleNamespace as NS
import unittest

from weishu_app.application.placement_steps import shortest, identity


class MovementTests(unittest.TestCase):
    def test_against_breadth_first_search(self):
        cells = [(1,2),(1,3),(1,4)]
        for duplicate in (True, False):
            units = [NS(charId=i if not duplicate else i//2, bench=i==3, slot=0,
                        row=1,col=i+2,elite=1,equips=["A"] if i==3 else [],dir="left")
                     for i in range(4)]
            p = NS(units=units, ops=[NS(name=str(i)) for i in range(4)], cap=3,
                   allowed=[cells,cells,cells,cells[:2]])
            start = ((0,"left"),(1,"left"),(2,"left"))
            queue = deque([(start,0)])
            seen = {start}
            counts = {}
            while queue:
                board,n = queue.popleft()
                key = tuple((identity(units[i]),d) if i>=0 else None for i,d in board)
                counts.setdefault(key,n)
                state = [(i,*cells[k],d,None) for k,(i,d) in enumerate(board) if i>=0]
                steps, pos = shortest(p,state)
                self.assertEqual(len(steps),counts[key],board)
                self.assertEqual(set(pos.values()),set(range(4)))
                for i in range(4):
                    src = next((k for k,(j,_) in enumerate(board) if i==j),None)
                    for dst in range(-1,3):
                        if dst < 0 and src is None:
                            continue
                        if dst >= 0 and cells[dst] not in p.allowed[i]:
                            continue
                        for face in ("left","right"):
                            nxt = list(board)
                            if src is not None:
                                j = board[dst][0] if dst>=0 else -1
                                if j>=0 and cells[src] not in p.allowed[j]:
                                    continue
                                nxt[src] = board[dst] if dst>=0 else (-1,"")
                            if dst>=0:
                                nxt[dst] = (i,face)
                            if tuple(nxt) not in seen:
                                seen.add(tuple(nxt))
                                queue.append((tuple(nxt),n+1))
