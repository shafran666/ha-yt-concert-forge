import ast,re
from pathlib import Path
S=(Path(__file__).resolve().parents[1]/'yt_concert_forge/server.py').read_text()
def parse(text):
 fn=next(n for n in ast.parse(S).body if isinstance(n,ast.FunctionDef) and n.name=='chapter_rows')
 ns={'re':re,'close_brackets':lambda s:s}
 base=next(n for n in ast.parse(S).body if isinstance(n,ast.FunctionDef) and n.name=='_chapter_rows_base')
 exec(compile(ast.Module(body=[base],type_ignores=[]),'<parser>','exec'),ns)
 exec(compile(ast.Module(body=[fn],type_ignores=[]),'<parser>','exec'),ns)
 return ns['chapter_rows'](text,5000)
def test_multiple_timestamps_in_one_line():
 rows=parse('39:50 Track A/ 43:37 Track B/ 44:45 Track C/ 45:31 Track D/ 47:04 Track E/ 48:25 Track F')
 assert [r['start'] for r in rows]==[2390,2617,2685,2731,2824,2905],rows
 assert [r['title'] for r in rows]==['Track A','Track B','Track C','Track D','Track E','Track F'],rows
def test_individual_lines():
 assert len(parse('00:00 Track A\n05:45 Track B\n09:55 Track C'))==3
def test_title_first():
 assert len(parse('Track A: 1:10\nTrack B: 6:23\nTrack C: 1:03:01'))==3
def test_single_mentions():
 assert parse('A moment at 16:38\nAnother moment 44:57')==[]
