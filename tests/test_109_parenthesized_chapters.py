import ast,re
from pathlib import Path
S=(Path(__file__).resolve().parents[1]/'yt_concert_forge/server.py').read_text()
def parse(text):
 t=ast.parse(S);ns={'re':re,'close_brackets':lambda s:s}
 for n in t.body:
  if isinstance(n,ast.FunctionDef) and n.name in ('_chapter_rows_base','chapter_rows'):
   exec(compile(ast.Module(body=[n],type_ignores=[]),'<test>','exec'),ns)
 return ns['chapter_rows'](text,4000)
def test_eleven_numbered_parenthesized():
 stamps=['00:00','5:16','09:01','13:18','19:11','22:53','28:10','33:49','38:19','41:48','47:05']
 text='\n'.join(f'{i:02d}. Track {i:02d} ({stamp})' for i,stamp in enumerate(stamps,1))
 rows=parse(text)
 assert len(rows)==11,rows
 assert [r['start'] for r in rows]==[0,316,541,798,1151,1373,1690,2029,2299,2508,2825],rows
 assert rows[0]['title']=='Track 01' and rows[-1]['title']=='Track 11'
def test_timestamp_first_preserved():
 assert len(parse('00:00 Track A\n05:16 Track B\n09:01 Track C'))==3
def test_title_first_preserved():
 assert len(parse('Track A: 00:00\nTrack B: 05:16\nTrack C: 09:01'))==3
def test_isolated_duration_not_chapter():
 assert parse('A sentence about a track (4:14)')==[]
