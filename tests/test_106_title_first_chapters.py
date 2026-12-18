import ast,re
from pathlib import Path
S=(Path(__file__).resolve().parents[1]/'yt_concert_forge/server.py').read_text()
TRACKS='''Track 01: 1:10
Track 02: 6:23
Track 03: 9:38
Track 04: 14:03
Track 05: 17:44
Track 06: 21:23
Track 07: 24:42
Track 08: 28:48
Track 09: 33:29
Track 10: 37:27
Track 11: 42:09
Track 12: 45:50
Track 13: 49:28
Track 14: 54:54
Track 15: 58:16
Track 16: 1:03:01'''
def parse(text):
 tree=ast.parse(S)
 fn=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='chapter_rows')
 ns={'re':re,'close_brackets':lambda s:s}
 base=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_chapter_rows_base')
 exec(compile(ast.Module(body=[base],type_ignores=[]),'<parser>','exec'),ns)
 exec(compile(ast.Module(body=[fn],type_ignores=[]),'<parser>','exec'),ns)
 return ns['chapter_rows'](text,4000)
def test_all_16():
 rows=parse(TRACKS)
 assert len(rows)==16,rows
 assert rows[0]['start']==70
 assert rows[-1]['start']==3781
 assert rows[-1]['title']=='Track 16'
def test_timestamp_first():
 assert len(parse('1:10 Track 01\n6:23 Track 02\n9:38 Track 03'))==3
def test_single_mentions_rejected():
 assert parse('Bass jam @16:38\nHoly bass tone 44:57')==[]
